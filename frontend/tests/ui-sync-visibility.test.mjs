import test, { after, afterEach } from "node:test";
import assert from "node:assert/strict";
import { React, act, alerts, click, close, dashboard, deferred, load, mockFetch, mount, ok, settle, testProfile } from "./helpers/ui.mjs";

after(close);
const h = React.createElement;
const CONNECTED = { status: "connected", email_hint: "a•••@example.test" };
const { App } = await load("/src/App.jsx");
const { resetGarminSync, syncFollowTiming } = await load("/src/lib/useGarminSync.js");
const DEFAULT_TIMING = { ...syncFollowTiming };
const ago = hours => new Date(Date.now() - hours * 3600000).toISOString();

// Whatever a test leaves behind (a mounted app with its listeners, a refresh listener, a follow loop) is cleared here, even after a failure.
let page = null, refresh = null;
afterEach(async () => {
  resetGarminSync(); Object.assign(syncFollowTiming, DEFAULT_TIMING);
  refresh?.stop(); refresh = null;
  if (page) { const open = page; page = null; await open.unmount(); }
});

const app = async ({ user, garmin = CONNECTED, status, post = () => ok({ status: "completed", progress: 100 }) }) => {
  localStorage.setItem("hybrid-onboarding-version", "2"); sessionStorage.setItem("hybrid-splash-shown", "1");
  const calls = { posts: [], gets: 0, dashboards: 0 };
  mockFetch({
    "/api/auth": () => ok({ user: { id: user, email: `${user}@example.test`, name: "A" } }),
    "/api/state": () => ok({ profile: testProfile, accent: "teal", checkins: {}, feedback: {}, plans: [], tour: { status: "done", version: 1 } }),
    "/api/garmin": () => ok(garmin),
    "/api/dashboard": () => { calls.dashboards += 1; return ok(dashboard()); },
    "/api/model": () => ok({}), "/api/sessions": () => ok({ sessions: [] }),
    "/api/sync": options => { if (options.method !== "POST") { calls.gets += 1; return status(); } const body = JSON.parse(options.body); calls.posts.push(body); return post(body); },
  });
  page = { ...(await mount(h(App))), calls };
  await waitFor(() => calls.gets >= 1 && calls.dashboards >= 1 && page.host.querySelector(".content .header-actions"));
  await settle(40);
  return page;
};
const waitFor = async (check, limit = 5000) => { const end = Date.now() + limit; while (!check()) { if (Date.now() > end) throw new Error("A várt állapot nem állt be időben."); await settle(20); } };
const listenRefresh = () => { const seen = { count: 0 }, handler = () => { seen.count += 1; }; window.addEventListener("hybrid-dashboard-refresh", handler); seen.stop = () => window.removeEventListener("hybrid-dashboard-refresh", handler); refresh = seen; return seen; };
const seen = () => act(async () => { document.dispatchEvent(new window.Event("visibilitychange")); window.dispatchEvent(new window.Event("focus")); });
const progress = host => host.querySelector(".content .sync-progress")?.textContent || "";
const header = host => host.querySelector(".content .header-actions").textContent;
const syncButton = host => host.querySelector(".content .header-actions button");

const DONE = { status: "completed", run_id: "done-1", phase: "completed", progress: 100, message: "Elkészült a teljes Garmin-előzményed szinkronja.", completed_at: ago(1), last_completed_at: ago(1), updated_at: ago(1) };

test("Sync on sight: a run started elsewhere is followed with its progress, without a step of its own, and refreshes once at the end", async () => {
  Object.assign(syncFollowTiming, { pollMs: 20, stallMs: 60000, maxMs: 60000, recheckMs: 0 });
  let job = DONE;
  const { host, calls } = await app({ user: "seen-running", status: () => ok(job) });
  const seenRefresh = listenRefresh(), gets = calls.gets, dashboards = calls.dashboards;
  job = { status: "running", run_id: "other-1", phase: "activities", progress: 30, message: "Letöltjük az összes edzésedet…", updated_at: "t1", last_completed_at: DONE.last_completed_at };
  await seen();
  await waitFor(() => /30%/.test(progress(host)));
  assert.ok(calls.gets > gets, "the status is read again");
  job = { ...job, progress: 70, message: "Letöltjük a napi adataidat…", updated_at: "t2" };
  await waitFor(() => /70%/.test(progress(host)));
  assert.deepEqual(calls.posts, [], "the other device's run is not stepped");
  const done = new Date().toISOString();
  job = { ...DONE, run_id: "other-1", completed_at: done, last_completed_at: done, updated_at: done };
  await waitFor(() => seenRefresh.count >= 1 && calls.dashboards > dashboards);
  await settle(60);
  assert.equal(seenRefresh.count, 1, "the same refresh as after an own run");
  assert.deepEqual(calls.posts, []);
  assert.equal(host.querySelector(".content .sync-progress"), null);
  assert.deepEqual(alerts(host), []);
  const after = calls.gets;
  await settle(80);
  assert.equal(calls.gets, after, "following stops at the end, no background polling");
});

test("Sync on sight: a sync finished elsewhere refreshes the data exactly once, an unchanged status reloads nothing", async () => {
  Object.assign(syncFollowTiming, { recheckMs: 0 });
  let job = DONE;
  const { calls } = await app({ user: "seen-finished", status: () => ok(job) });
  const seenRefresh = listenRefresh(), dashboards = calls.dashboards;
  let gets = calls.gets;
  await seen(); await waitFor(() => calls.gets > gets); await settle(60);
  assert.equal(seenRefresh.count, 0, "nothing changed, nothing reloads");
  assert.equal(calls.dashboards, dashboards);
  const done = new Date().toISOString();
  job = { ...DONE, run_id: "elsewhere-2", completed_at: done, last_completed_at: done, updated_at: done };
  gets = calls.gets;
  await seen(); await waitFor(() => seenRefresh.count >= 1); await settle(60);
  assert.equal(calls.gets, gets + 1, "one fresh status read");
  assert.equal(seenRefresh.count, 1);
  assert.ok(calls.dashboards > dashboards, "the data is loaded again");
  const reloaded = calls.dashboards;
  gets = calls.gets;
  await seen(); await waitFor(() => calls.gets > gets); await settle(60);
  assert.equal(seenRefresh.count, 1, "the same finished sync does not refresh twice");
  assert.equal(calls.dashboards, reloaded);
  assert.deepEqual(calls.posts, [], "never starts a sync");
});

test("Sync on sight: visibility and focus together, or again within the gap, read the status only once", async () => {
  Object.assign(syncFollowTiming, { recheckMs: 0 });
  const status = deferred();
  let first = true;
  const { calls } = await app({ user: "seen-throttle", status: () => first ? ok(DONE) : status.promise });
  first = false;
  const gets = calls.gets;
  await seen(); await seen(); await settle(40);
  assert.equal(calls.gets, gets + 1, "two events while one read is open make one request");
  status.resolve(ok(DONE)); await settle(40);
  Object.assign(syncFollowTiming, { recheckMs: 60000 });
  await seen(); await seen(); await settle(40);
  assert.equal(calls.gets, gets + 1, "no second read within the gap");
  assert.deepEqual(calls.posts, []);
});

test("Sync on sight: no extra status read while this tab runs a sync", async () => {
  Object.assign(syncFollowTiming, { recheckMs: 0 });
  const step = deferred();
  const { host, calls } = await app({ user: "seen-own-run", status: () => ok(DONE), post: () => step.promise });
  await click(syncButton(host));
  assert.deepEqual(calls.posts, [{ force: true }]);
  const gets = calls.gets;
  await seen(); await settle(60);
  assert.equal(calls.gets, gets, "the own run is not interrupted by a status read");
  step.resolve(ok({ ...DONE, run_id: "own-1" })); await settle(60);
});

test("Sync on sight: a network error stays quiet, and an answer for a previous account is dropped", async () => {
  Object.assign(syncFollowTiming, { pollMs: 20, stallMs: 60000, maxMs: 60000, recheckMs: 0 });
  let answer = () => ok(DONE);
  const { host, calls } = await app({ user: "seen-errors", status: () => answer() });
  const seenRefresh = listenRefresh();
  answer = () => { throw new TypeError("Failed to fetch"); };
  let gets = calls.gets;
  await seen(); await waitFor(() => calls.gets > gets); await settle(60);
  assert.deepEqual(alerts(host), []);
  assert.doesNotMatch(header(host), /Nem sikerült|Failed to fetch/);
  answer = () => ok({ ...DONE, status: "failed", progress: 0 });
  gets = calls.gets;
  await seen(); await waitFor(() => calls.gets > gets); await settle(60);
  assert.deepEqual(alerts(host), [], "a status that is not ok shows no error either");
  const late = deferred();
  answer = () => late.promise;
  gets = calls.gets;
  await seen(); await waitFor(() => calls.gets > gets);
  resetGarminSync("someone-else");
  late.resolve(ok({ status: "running", run_id: "old-account", phase: "activities", progress: 40, updated_at: "t1" }));
  await settle(120);
  assert.equal(calls.gets, gets + 1, "the previous account's run is not followed");
  assert.equal(host.querySelector(".content .sync-progress"), null);
  assert.equal(seenRefresh.count, 0);
  assert.deepEqual(calls.posts, []);
});

test("Sync on sight: nothing is read for a Garmin that is not connected", async () => {
  Object.assign(syncFollowTiming, { recheckMs: 0 });
  const { calls } = await app({ user: "seen-disconnected", garmin: { status: "disconnected" }, status: () => ok({ ...DONE, completed_at: ago(9), last_completed_at: ago(9) }) });
  const gets = calls.gets;
  await seen(); await settle(60);
  assert.equal(calls.gets, gets);
  assert.deepEqual(calls.posts, []);
});

test("Sync on sight: half-answered daily questions stay after the refresh", async () => {
  Object.assign(syncFollowTiming, { recheckMs: 0 });
  let job = DONE;
  const { host } = await app({ user: "seen-checkin", status: () => ok(job) });
  const seenRefresh = listenRefresh(), pick = label => host.querySelector(`button[aria-label="${label}"]`);
  await click(pick("Izomláz: 3 az 5-ből"));
  await click(pick("Fáradtság: 4 az 5-ből"));
  assert.match(host.querySelector(".checkin").textContent, /2 \/ 4 KITÖLTVE/);
  const done = new Date().toISOString();
  job = { ...DONE, run_id: "elsewhere-3", completed_at: done, last_completed_at: done, updated_at: done };
  await seen(); await waitFor(() => seenRefresh.count >= 1); await settle(80);
  assert.equal(pick("Izomláz: 3 az 5-ből").getAttribute("aria-pressed"), "true");
  assert.equal(pick("Fáradtság: 4 az 5-ből").getAttribute("aria-pressed"), "true");
  assert.match(host.querySelector(".checkin").textContent, /2 \/ 4 KITÖLTVE/);
});

test("Sync start: a new run shows a neutral start, never the previous run's 100% or failure", async () => {
  for (const [user, before] of [["start-after-done", DONE], ["start-after-failure", { status: "failed", run_id: "f-1", phase: "wellness", progress: 60, message: "Megszakadt a szinkron.", resumable: false, updated_at: ago(1), last_completed_at: ago(2) }]]) {
    const step = deferred();
    const { host, calls } = await app({ user, status: () => ok(before), post: () => step.promise });
    const stamp = header(host).split("Szinkron")[0];
    await click(syncButton(host));
    assert.deepEqual(calls.posts, [{ force: true }], user);
    assert.match(progress(host), /Indul a szinkron…/, user);
    assert.match(progress(host), /0%/, user);
    assert.doesNotMatch(progress(host), /100%|60%|Elkészült|Megszakadt/, user);
    assert.match(header(host), /^0%|0%$/, `${user}: the button shows the start`);
    assert.ok(header(host).startsWith(stamp), `${user}: the header keeps its time`);
    step.resolve(ok({ status: "running", run_id: "n-1", phase: "activities", progress: 12, message: "Letöltjük az összes edzésedet…" }));
    await waitFor(() => /12%/.test(progress(host)));
    resetGarminSync();
    const open = page; page = null; await open.unmount();
  }
});

test("Sync start: an automatic run starts at 0%, not at the previous 100%", async () => {
  const step = deferred();
  const { host, calls } = await app({ user: "start-auto", status: () => ok({ ...DONE, completed_at: ago(9), last_completed_at: ago(9) }), post: () => step.promise });
  await waitFor(() => calls.posts.length === 1);
  const pill = host.querySelector(".auto-sync-status")?.textContent || "";
  assert.match(pill, /0%/);
  assert.doesNotMatch(pill, /100%/);
  step.resolve(ok({ ...DONE, run_id: "auto-2", completed_at: new Date().toISOString(), last_completed_at: new Date().toISOString() }));
  await waitFor(() => !host.querySelector(".auto-sync-status"));
});

test("Sync start: an automatic start without an answer shows the failed run again, so it can still be continued", async () => {
  const FAILED = { status: "failed", run_id: "f-3", phase: "wellness", progress: 60, message: "A Garmin most nem válaszol.", resumable: true, updated_at: ago(9), last_completed_at: ago(30) };
  const { host, calls } = await app({ user: "start-auto-no-answer", status: () => ok(FAILED), post: () => { throw new TypeError("Failed to fetch"); } });
  await waitFor(() => calls.posts.length === 1 && !syncButton(host).disabled);
  assert.deepEqual(calls.posts, [{}]);
  assert.match(syncButton(host).textContent, /Szinkron folytatása/);
  assert.deepEqual(alerts(host), []);
});

test("Sync start: a continued run keeps its progress", async () => {
  const FAILED = { status: "failed", run_id: "f-2", phase: "wellness", progress: 60, message: "A Garmin most nem válaszol.", resumable: true, updated_at: ago(1), last_completed_at: ago(2) };
  const step = deferred();
  const { host, calls } = await app({ user: "start-resume", status: () => ok(FAILED), post: () => step.promise });
  assert.match(syncButton(host).textContent, /Szinkron folytatása/);
  await click(syncButton(host));
  assert.deepEqual(calls.posts, [{ run_id: "f-2" }]);
  assert.match(progress(host), /60%/);
  assert.doesNotMatch(progress(host), /Indul a szinkron/);
  step.resolve({ ok: false, status: 500, headers: { get: () => null }, text: async () => "nem json" });
  await waitFor(() => !syncButton(host).disabled);
  assert.match(syncButton(host).textContent, /Szinkron folytatása/, "the failed run can still be continued");
});
