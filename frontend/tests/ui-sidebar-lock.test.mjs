import test, { after } from "node:test";
import assert from "node:assert/strict";
import { React, assertAccessible, close, dashboard, deferred, fail, load, mockFetch, mount, noData, ok, settle, testProfile } from "./helpers/ui.mjs";

after(close);
const h = React.createElement;
const SYNC = "Az első Garmin-szinkron után nyílik meg";
const CHECKING = "Pár másodperc, ellenőrizzük az adataidat.";
const ERROR = "Most nem érjük el a szervert. Próbáld újra pár perc múlva.";
const EXPECTED = {
  sync: { title: SYNC, label: name => `${name}, zárolva` },
  checking: { title: CHECKING, label: name => `${name}, zárolva. ${CHECKING}` },
  error: { title: ERROR, label: name => `${name}, zárolva. ${ERROR}` },
};
const { Sidebar } = await load("/src/components/Sidebar.jsx");
const sidebar = props => mount(h(Sidebar, { collapsed: false, onToggle() {}, onActive() {}, active: "Ma", profile: testProfile, locked: ["Trendek", "Insights"], garminStatus: null, ...props }));
const item = (host, tour) => host.querySelector(`.sidebar nav button[data-tour="${tour}"]`);
const lockTexts = host => [...host.querySelectorAll(".sidebar nav button.locked")].map(node => [node.getAttribute("title"), node.getAttribute("aria-label")]);

test("Zárolt menüpont: every lock reason has its own title and name, also when collapsed", async () => {
  for (const [lockReason, expected] of Object.entries(EXPECTED)) {
    for (const collapsed of [false, true]) {
      const page = await sidebar({ collapsed, lockReason });
      assert.deepEqual(lockTexts(page.host), [[expected.title, expected.label("Trendek")], [expected.title, expected.label("Összefüggések")]], `${lockReason}, collapsed=${collapsed}`);
      for (const node of [item(page.host, "Trendek"), item(page.host, "Insights")]) { assert.equal(node.disabled, true); assert.equal(node.getAttribute("aria-disabled"), "true"); }
      const open = item(page.host, "Ma");
      assert.equal(open.getAttribute("title"), null); assert.equal(open.getAttribute("aria-label"), "Ma"); assert.equal(open.disabled, false);
      await assertAccessible(page.host.querySelector("aside.sidebar"));
      await page.unmount();
    }
  }
});
test("Zárolt menüpont: while the data is being checked it never mentions the first sync", async () => {
  for (const collapsed of [false, true]) {
    const page = await sidebar({ collapsed, lockReason: "checking" });
    for (const node of page.host.querySelectorAll(".sidebar nav button.locked")) {
      assert.doesNotMatch(node.getAttribute("title"), /szinkron/i);
      assert.doesNotMatch(node.getAttribute("aria-label"), /szinkron/i);
    }
    assert.doesNotMatch(page.host.innerHTML, /Az első Garmin-szinkron után nyílik meg/);
    await page.unmount();
  }
});
test("Zárolt menüpont: without a reason the first-sync text stays the default", async () => {
  const page = await sidebar({ lockReason: undefined });
  assert.deepEqual(lockTexts(page.host), [[SYNC, "Trendek, zárolva"], [SYNC, "Összefüggések, zárolva"]]);
  await page.unmount();
});

const app = async next => {
  localStorage.setItem("hybrid-onboarding-version", "2"); sessionStorage.setItem("hybrid-splash-shown", "1");
  mockFetch({
    "/api/auth": () => ok({ user: { id: "a", email: "a@example.test", name: "A" } }),
    "/api/state": () => ok({ profile: testProfile, accent: "teal", checkins: {}, feedback: {}, plans: [], tour: { status: "done", version: 1 } }),
    "/api/garmin": () => ok({ status: "connected", email_hint: "a•••@example.test" }),
    "/api/dashboard": () => typeof next === "function" ? next() : next,
    "/api/model": () => ok({}), "/api/sessions": () => ok({ sessions: [] }),
  });
  const { App } = await load("/src/App.jsx");
  return mount(h(App));
};
const appLockTitles = host => [...new Set([...host.querySelectorAll(".sidebar nav button.locked")].map(node => node.getAttribute("title")))];
test("App: the lock text follows the data check (checking, error, no data yet)", async () => {
  const pending = deferred();
  let page = await app(() => pending.promise);
  assert.deepEqual(appLockTitles(page.host), [CHECKING]);
  assert.equal(item(page.host, "Trendek").getAttribute("aria-label"), `Trendek, zárolva. ${CHECKING}`);
  assert.doesNotMatch(page.host.querySelector(".sidebar").innerHTML, /Az első Garmin-szinkron után nyílik meg/);
  await assertAccessible(page.host.querySelector("aside.sidebar"));
  pending.resolve(noData()); await settle();
  assert.deepEqual(appLockTitles(page.host), [SYNC]);
  assert.equal(item(page.host, "Trendek").getAttribute("aria-label"), "Trendek, zárolva");
  await page.unmount();
  page = await app(fail(500));
  assert.deepEqual(appLockTitles(page.host), [ERROR]);
  assert.equal(item(page.host, "Trendek").getAttribute("aria-label"), `Trendek, zárolva. ${ERROR}`);
  await page.unmount();
  page = await app(ok(dashboard()));
  assert.deepEqual(appLockTitles(page.host), []);
  await page.unmount();
});
