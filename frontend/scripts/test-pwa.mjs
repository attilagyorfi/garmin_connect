// Böngészős ellenőrzés a telepíthető webapphoz: a lefordított appot (dist/client) kiszolgálja,
// majd Chromiumban megnézi a manifestet, a telepíthetőséget (ugyanaz, mint a Lighthouse/DevTools
// telepíthetőségi ellenőrzése), a service worker regisztrációját és az internet nélküli üzenetet.
// Futtatás: npm run build && npm run test:pwa  (Playwright és Chromium kell hozzá).
import { createRequire } from "node:module";
import { preview } from "vite";

const require = createRequire(import.meta.url);
let playwright;
try { playwright = require("playwright"); } catch { playwright = await import("playwright"); }

const server = await preview({ preview: { port: 4179, strictPort: true, host: "127.0.0.1" }, logLevel: "error" });
const base = "http://127.0.0.1:4179";
const browser = await playwright.chromium.launch();
const fail = message => { throw new Error(message); };
try {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const page = await context.newPage();
  await page.route("**/api/**", route => route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ error: "Nincs belépve." }) }));
  await page.goto(base + "/", { waitUntil: "load" });

  const manifestHref = await page.getAttribute('link[rel="manifest"]', "href");
  if (manifestHref !== "/manifest.webmanifest") fail(`hibás manifest-link: ${manifestHref}`);
  const manifestResponse = await page.request.get(base + manifestHref);
  if (!manifestResponse.ok()) fail("a manifest nem tölthető le");
  const manifest = await manifestResponse.json();
  if (manifest.display !== "standalone" || manifest.name !== "Hybrid Athlete") fail("hibás manifest");
  for (const icon of manifest.icons) {
    const response = await page.request.get(base + icon.src);
    if (!response.ok() || response.headers()["content-type"] !== "image/png") fail(`az ikon nem érhető el: ${icon.src}`);
  }

  const registration = await page.evaluate(async () => {
    const reg = await navigator.serviceWorker.ready;
    return { scope: reg.scope, script: reg.active?.scriptURL };
  });
  if (registration.scope !== base + "/" || registration.script !== base + "/sw.js") fail(`hibás service worker: ${JSON.stringify(registration)}`);
  await page.reload({ waitUntil: "load" });
  if (!(await page.evaluate(() => Boolean(navigator.serviceWorker.controller)))) fail("a service worker nem vette át az oldalt");

  const cdp = await context.newCDPSession(page);
  const { installabilityErrors } = await cdp.send("Page.getInstallabilityErrors");
  if (installabilityErrors.length) fail(`nem telepíthető: ${installabilityErrors.map(item => item.errorId).join(", ")}`);
  const { errors: manifestErrors } = await cdp.send("Page.getAppManifest");
  if (manifestErrors?.length) fail(`manifest-hiba: ${manifestErrors.map(item => item.message).join("; ")}`);

  await context.setOffline(true);
  await page.goto(base + "/beallitasok", { waitUntil: "load" });
  const text = await page.textContent("body");
  if (!text.includes("Nincs internet") || !text.includes("Ha visszajön, frissítsd az oldalt.")) fail("internet nélkül nem jelenik meg az üzenet");
  await page.screenshot({ path: process.env.PWA_SCREENSHOT || "dist/pwa-offline.png" });
  await context.setOffline(false);
  console.log("PWA rendben: manifest, ikonok, telepíthetőség, service worker és internet nélküli üzenet.");
} finally {
  await browser.close();
  await new Promise(resolve => server.httpServer.close(resolve));
}
