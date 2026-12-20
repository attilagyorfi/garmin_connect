import test, { after, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { React, assertAccessible, button, click, close, load, mount, settle, act } from "./helpers/ui.mjs";

after(close);
const h = React.createElement;
const setStandalone = value => { window.matchMedia = query => ({ matches: value && query === "(display-mode: standalone)", addEventListener() {}, removeEventListener() {} }); };
const lib = () => load("/src/lib/installPrompt.js");
const card = async () => { const { InstallGuideCard } = await load("/src/components/InstallGuideCard.jsx"); return mount(h(InstallGuideCard)); };
const fakePrompt = outcome => { const calls = []; const event = new window.Event("beforeinstallprompt", { cancelable: true }); event.prompt = async () => { calls.push("prompt"); }; event.userChoice = Promise.resolve({ outcome }); return { event, calls }; };

let listening = false;
beforeEach(async () => {
  localStorage.clear(); setStandalone(false); delete window.navigator.standalone;
  const mod = await lib(); mod.resetInstallPromptForTests();
  if (!listening) { mod.listenForInstallPrompt(window); listening = true; }
});

test("Telepítés: in the browser the card shows the iPhone and Android steps, without an install button", async () => {
  const page = await card(), node = page.host.querySelector(".install-guide-card");
  assert.equal(node.querySelector("h2").textContent, "Tedd fel a telefonodra");
  const steps = [...node.querySelectorAll(".install-steps li")].map(item => item.textContent);
  assert.match(steps[0], /^iPhone.*Safari.*Megosztás.*Főképernyőhöz adás/);
  assert.match(steps[1], /^Android.*Chrome.*Telepítés/);
  assert.equal(button(page.host, "Telepítés"), undefined);
  assert.equal(button(page.host, "Elrejtés"), undefined);
  await assertAccessible(page.host);
  await page.unmount();
});

test("Telepítés: when the browser offers it, the Telepítés button opens the browser's own install dialog", async () => {
  const page = await card(), { event, calls } = fakePrompt("accepted");
  await act(async () => window.dispatchEvent(event)); await settle();
  assert.equal(event.defaultPrevented, true);
  const install = button(page.host, "Telepítés");
  assert.ok(install);
  await click(install);
  assert.deepEqual(calls, ["prompt"]);
  assert.equal(button(page.host, "Telepítés"), undefined, "a prompt csak egyszer hívható");
  await page.unmount();
});

test("Telepítés: after the app is installed the button disappears", async () => {
  const page = await card(), { event } = fakePrompt("dismissed");
  await act(async () => window.dispatchEvent(event)); await settle();
  assert.ok(button(page.host, "Telepítés"));
  await act(async () => window.dispatchEvent(new window.Event("appinstalled"))); await settle();
  assert.equal(button(page.host, "Telepítés"), undefined);
  await page.unmount();
});

test("Telepítés: in installed mode the guide can be hidden, and it stays hidden", async () => {
  setStandalone(true);
  const { event } = fakePrompt("accepted");
  await act(async () => window.dispatchEvent(event));
  let page = await card();
  assert.equal(page.host.querySelector("h2").textContent, "Már a telefonodon van");
  assert.equal(button(page.host, "Telepítés"), undefined);
  await assertAccessible(page.host);
  await click(button(page.host, "Elrejtés"));
  assert.equal(page.host.querySelector(".install-guide-card"), null);
  await page.unmount();
  page = await card();
  assert.equal(page.host.querySelector(".install-guide-card"), null);
  await page.unmount();
  // böngészőben a korábbi elrejtés ellenére is látszik
  setStandalone(false);
  page = await card();
  assert.ok(page.host.querySelector(".install-guide-card"));
  await page.unmount();
});

test("Telepítés: iPhone home screen mode counts as installed", async () => {
  const { isStandalone } = await lib();
  window.navigator.standalone = true;
  assert.equal(isStandalone(window), true);
  delete window.navigator.standalone;
  assert.equal(isStandalone(window), false);
  assert.equal(isStandalone(undefined), false);
});

test("Telepítés: the guide is on the Settings page", async () => {
  const { readFileSync } = await import("node:fs");
  const source = readFileSync(new URL("../src/pages/SettingsPage.jsx", import.meta.url), "utf8");
  assert.match(source, /<InstallGuideCard\/>/);
});
