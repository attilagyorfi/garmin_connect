import { listenForInstallPrompt } from "./lib/installPrompt.js";

// A service worker csak az éles buildben indul, fejlesztés közben nem zavarja a Vite frissítését.
export function registerServiceWorker(nav = globalThis.navigator, win = globalThis.window) {
  if (!nav || !("serviceWorker" in nav) || !win) return false;
  const register = () => nav.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
  if (win.document?.readyState === "complete") register();
  else win.addEventListener("load", register, { once: true });
  return true;
}

if (import.meta.env?.PROD) { registerServiceWorker(); listenForInstallPrompt(); }
