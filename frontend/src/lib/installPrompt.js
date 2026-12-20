// Telepítés a telefonra: a böngésző „telepíthető” jelzését (beforeinstallprompt) korán elkapjuk,
// mert a Beállítások oldal megnyitása előtt is megérkezhet. A pwa.js már induláskor betölti ezt a modult.
export const INSTALL_CHANGE_EVENT = "hybrid-install-change";
export const INSTALL_GUIDE_HIDDEN_KEY = "hybrid-install-guide-hidden";

let deferredPrompt = null;

const notify = win => { try { win.dispatchEvent(new win.Event(INSTALL_CHANGE_EVENT)); } catch {} };

export function listenForInstallPrompt(win = globalThis.window) {
  if (!win?.addEventListener) return false;
  win.addEventListener("beforeinstallprompt", event => {
    event.preventDefault(); // a saját „Telepítés” gombunk kéri, nem a böngésző sávja
    deferredPrompt = event;
    notify(win);
  });
  win.addEventListener("appinstalled", () => { deferredPrompt = null; notify(win); });
  return true;
}

export const canPromptInstall = () => Boolean(deferredPrompt);

/** Megnyitja a böngésző telepítési ablakát. Igaz, ha a felhasználó elfogadta. */
export async function promptInstall(win = globalThis.window) {
  const event = deferredPrompt;
  if (!event) return false;
  deferredPrompt = null; // a prompt() eseményenként csak egyszer hívható
  notify(win);
  try {
    await event.prompt();
    const choice = await event.userChoice;
    return choice?.outcome === "accepted";
  } catch { return false; }
}

/** Telepített (kezdőképernyőről indított) módban fut-e az app. */
export function isStandalone(win = globalThis.window) {
  if (!win) return false;
  if (win.navigator?.standalone === true) return true; // iPhone Safari
  try { return typeof win.matchMedia === "function" && win.matchMedia("(display-mode: standalone)").matches; } catch { return false; }
}

export function readGuideHidden() { try { return localStorage.getItem(INSTALL_GUIDE_HIDDEN_KEY) === "1"; } catch { return false; } }
export function saveGuideHidden() { try { localStorage.setItem(INSTALL_GUIDE_HIDDEN_KEY, "1"); } catch {} }

// Csak tesztekhez.
export function resetInstallPromptForTests() { deferredPrompt = null; }
