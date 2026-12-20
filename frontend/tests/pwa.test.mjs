import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { registerServiceWorker } from "../src/pwa.js";

const root = new URL("../", import.meta.url);
const read = path => readFileSync(new URL(path, root), "utf8");
const pngSize = path => {
  const bytes = readFileSync(new URL(path, root));
  assert.equal(bytes.subarray(1, 4).toString("ascii"), "PNG", `${path} nem PNG`);
  return [bytes.readUInt32BE(16), bytes.readUInt32BE(20)];
};

test("the manifest makes the app installable as Hybrid Athlete", () => {
  const manifest = JSON.parse(read("public/manifest.webmanifest"));
  assert.equal(manifest.name, "Hybrid Athlete");
  assert.ok(manifest.short_name && manifest.short_name.length <= 15);
  assert.equal(manifest.display, "standalone");
  assert.equal(manifest.start_url, "/");
  assert.equal(manifest.scope, "/");
  assert.equal(manifest.lang, "hu");
  assert.match(manifest.theme_color, /^#[0-9a-f]{6}$/i);
  assert.match(manifest.background_color, /^#[0-9a-f]{6}$/i);
  const icon = (size, purpose) => manifest.icons.find(item => item.sizes === size && item.purpose === purpose);
  for (const [size, purpose] of [["192x192", "any"], ["512x512", "any"], ["512x512", "maskable"]]) {
    const item = icon(size, purpose);
    assert.ok(item, `hiányzik a ${size} ${purpose} ikon`);
    assert.equal(item.type, "image/png");
    assert.deepEqual(pngSize(`public${item.src}`), size.split("x").map(Number));
  }
});

test("index.html links the manifest, the iPhone icon and the service worker script", () => {
  const html = read("index.html");
  assert.match(html, /<link rel="manifest" href="\/manifest\.webmanifest"/);
  assert.match(html, /<link rel="apple-touch-icon" href="\/icons\/apple-touch-icon\.png"/);
  assert.match(html, /<meta name="theme-color" content="#0f0f0f"/);
  assert.match(html, /<script type="module" src="\/src\/pwa\.js"><\/script>/);
  assert.deepEqual(pngSize("public/icons/apple-touch-icon.png"), [180, 180]);
});

test("the service worker keeps only the shell and never answers API calls from cache", () => {
  const sw = read("public/sw.js");
  assert.match(sw, /url\.pathname\.startsWith\("\/api\/"\)\) return;/);
  assert.match(sw, /request\.method !== "GET"\) return;/);
  assert.match(sw, /caches\.match\("\/offline\.html"\)/);
  const shell = JSON.parse(sw.match(/const SHELL = (\[[^\]]*\])/)[1]);
  for (const path of shell) assert.ok(existsSync(new URL(`public${path}`, root)), `${path} nincs a public mappában`);
  assert.ok(!shell.includes("/") && !shell.includes("/index.html"), "az index.html nem kerülhet a gyorsítótárba");
});

test("the offline page tells the user what to do", () => {
  const html = read("public/offline.html");
  assert.match(html, /<html lang="hu">/);
  assert.match(html, /Nincs internet/);
  assert.match(html, /Ha visszajön, frissítsd az oldalt\./);
});

test("sw.js and the manifest are never cached for long on Vercel", () => {
  const config = JSON.parse(read("../vercel.json"));
  for (const source of ["/sw.js", "/manifest.webmanifest"]) {
    const rule = config.headers.find(item => item.source === source);
    assert.ok(rule, `${source} fejléc hiányzik`);
    assert.match(rule.headers.find(item => item.key === "Cache-Control").value, /no-cache/);
  }
});

test("registration is skipped without service worker support and waits for page load", () => {
  assert.equal(registerServiceWorker({}, {}), false);
  assert.equal(registerServiceWorker(undefined, {}), false);
  const calls = [];
  const listeners = {};
  const nav = { serviceWorker: { register: (url, options) => { calls.push([url, options]); return Promise.resolve(); } } };
  const win = { document: { readyState: "loading" }, addEventListener: (name, fn) => { listeners[name] = fn; } };
  assert.equal(registerServiceWorker(nav, win), true);
  assert.equal(calls.length, 0);
  listeners.load();
  assert.deepEqual(calls, [["/sw.js", { scope: "/" }]]);
  registerServiceWorker(nav, { document: { readyState: "complete" } });
  assert.equal(calls.length, 2);
});

test("a failed registration does not throw", async () => {
  const nav = { serviceWorker: { register: () => Promise.reject(new Error("nem engedélyezett")) } };
  assert.equal(registerServiceWorker(nav, { document: { readyState: "complete" } }), true);
  await new Promise(resolve => setTimeout(resolve, 0));
});
