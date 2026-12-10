import test, { after, afterEach } from "node:test";
import assert from "node:assert/strict";
import { React, alerts, close, dashboard, fail, load, mockFetch, mount, ok, settle, testProfile } from "./helpers/ui.mjs";

after(close);
const h = React.createElement;
const CONNECTED = { status: "connected", email_hint: "a•••@example.test" };
const BUSY = { error: "Már fut egy szinkron. Várj egy kicsit, aztán próbáld újra.", code: "sync_busy" };
const { App } = await load("/src/App.jsx");
const { resetGarminSync, syncFollowTiming } = await load("/src/lib/useGarminSync.js");
const DEFAULT_TIMING = { ...syncFollowTiming };
afterEach(() => { resetGarminSync(); Object.assign(syncFollowTiming, DEFAULT_TIMING); });

// The other tab is only visible through the server: GET /api/sync shows its run, and a POST meets its lock.
const app = async ({ user, status, post }) => {
  localStorage.setItem("hybrid-onboarding-version", "2"); sessionStorage.setItem("hybrid-splash-shown", "1");
  const calls = { posts: [], gets: 0, dashboards: 0 };
  mockFetch({
    "/api/auth": () => ok({ user: { id: user, email: `${user}@example.test`, name: "A" } }),
    "/api/state": () => ok({ profile: testProfile, accent: "teal", checkins: {}, feedback: {}, plans: [], tour: { status: "done", version: 1 } }),
    "/api/garmin": () => ok(CONNECTED),
    "/api/dashboard": () => { calls.dashboards += 1; return ok(dashboard()); },
    "/api/model": () => ok({}), "/api/sessions": () => ok({ sessions: [] }),
    "/api/sync": options => { if (options.method !== "POST") { calls.gets += 1; return ok(status()); } const body = JSON.parse(options.body); calls.posts.push(body); return post(body); },
  });
  const page = await mount(h(App));
  return { ...page, calls };
};
const header = host => host.querySelector(".content .header-actions").textContent;
const progress = host => host.querySelector(".content .sync-progress")?.textContent || "";
// Waits for a condition instead of a fixed time, so a busy test machine does not make the timing tests flaky.
const waitFor = async (check, limit = 5000) => { const end = Date.now() + limit; while (!check()) { if (Date.now() > end) throw new Error("A várt állapot nem állt be időben."); await settle(20); } };
const listenRefresh =() => { const seen = { count: 0 }, handler = () => { seen.count += 1; }; window.addEventListener("hybrid-dashboard-refresh", handler); seen.stop = () => window.removeEventListener("hybrid-dashboard-refresh", handler); return seen; };

test("Sync follow: a run driven by another tab shows no error, shows its progress and refreshes the data at the end", async () => {
  Object.assign(syncFollowTiming, { pollMs: 25, stallMs: 60000, maxMs: 60000 });
  let job = { status: "running", run_id: "r1", phase: "activities", progress: 20, message: "Letöltjük az összes edzésedet…", updated_at: "t1" };
  const refresh = listenRefresh();
  const page = await app({ user: "follow-done", status: () => job, post: () => fail(409, BUSY) });
  await waitFor(() => page.calls.gets >= 2);
  assert.deepEqual(page.calls.posts, [{ run_id: "r1" }], "one try, then only following");
  assert.deepEqual(alerts(page.host), []);
  assert.doesNotMatch(page.host.textContent, /Már fut egy szinkron/);
  assert.match(progress(page.host), /20%/);
  job = { ...job, phase: "wellness", progress: 70, message: "Letöltjük a napi adataidat…", updated_at: "t2" };
  await waitFor(() => /70%/.test(progress(page.host)));
  assert.match(progress(page.host), /napi adataidat/);
  assert.equal(page.calls.posts.length, 1, "no step is sent while the other tab moves the run");
  const before = page.calls.dashboards;
  job = { status: "completed", run_id: "r1", phase: "completed", progress: 100, completed_at: "t3", last_completed_at: "t3", updated_at: "t3" };
  await waitFor(() => refresh.count >= 1 && page.calls.dashboards > before);
  await settle(40);
  assert.equal(refresh.count, 1, "the same refresh as after an own run");
  assert.ok(page.calls.dashboards > before, "the dashboard is loaded again");
  assert.equal(page.host.querySelector(".content .sync-progress"), null);
  assert.deepEqual(alerts(page.host), []);
  assert.doesNotMatch(header(page.host), /Már fut|Nem sikerült|tovább tart/);
  const gets = page.calls.gets;
  await settle(80);
  assert.equal(page.calls.gets, gets, "following stops at the end");
  refresh.stop();
  await page.unmount();
});

test("Sync follow: a run that stops moving (the other tab was closed) is taken over with its run_id and finished", async () => {
  Object.assign(syncFollowTiming, { pollMs: 20, stallMs: 150, maxMs: 60000 });
  const job = { status: "running", run_id: "r2", phase: "hr_zones", progress: 35, message: "Pulzuszónák…", updated_at: "t1" };
  const refresh = listenRefresh();
  let tries = 0, moving = true, beat = 0;
  const page = await app({ user: "follow-stalled", status: () => moving ? { ...job, updated_at: `t${(beat += 1)}` } : job, post: () => (tries += 1) === 1 ? fail(409, BUSY) : ok({ ...job, status: "completed", phase: "completed", progress: 100, completed_at: "t9", last_completed_at: "t9" }) });
  await waitFor(() => page.calls.gets >= 4);
  await settle(200);
  assert.deepEqual(page.calls.posts, [{ run_id: "r2" }], "no second step while the other tab still moves the run");
  assert.match(progress(page.host), /35%/);
  moving = false;
  await waitFor(() => page.calls.posts.length >= 2 && refresh.count >= 1);
  assert.deepEqual(page.calls.posts, [{ run_id: "r2" }, { run_id: "r2" }], "the same run is continued, not a new one");
  assert.equal(refresh.count, 1);
  assert.deepEqual(alerts(page.host), []);
  assert.doesNotMatch(header(page.host), /Már fut|Nem sikerült|tovább tart/);
  refresh.stop();
  await page.unmount();
});

test("Sync follow: following has an upper limit and then says so plainly", async () => {
  Object.assign(syncFollowTiming, { pollMs: 20, stallMs: 60000, maxMs: 200 });
  let step = 0;
  const page = await app({ user: "follow-limit", status: () => ({ status: "running", run_id: "r3", phase: "wellness", progress: Math.min(99, (step += 1)), updated_at: `t${step}` }), post: () => fail(409, BUSY) });
  await waitFor(() => /tovább tart/.test(header(page.host)));
  assert.match(header(page.host), /A szinkron a vártnál tovább tart\. Töltsd újra az oldalt pár perc múlva\./);
  assert.deepEqual(page.calls.posts, [{ run_id: "r3" }]);
  const gets = page.calls.gets;
  await settle(80);
  assert.equal(page.calls.gets, gets, "no more polling after the limit");
  await page.unmount();
});

test("Sync follow: other 409 answers still show their error and are not followed", async () => {
  Object.assign(syncFollowTiming, { pollMs: 20, stallMs: 60000, maxMs: 60000 });
  const running = { status: "running", run_id: "r4", phase: "activities", progress: 10, updated_at: "t1" };
  for (const [user, answer, text] of [
    ["follow-invalid", fail(409, { error: "Ez a szinkron már nem érvényes. Indíts újat." }), /Ez a szinkron már nem érvényes/],
    ["follow-failed", fail(409, { run_id: "r4", status: "failed", phase: "activities", progress: 10, resumable: true, message: "Nincs érvényes Garmin-belépőkulcsod. Kösd össze újra a Garmint a Beállításokban." }), /Nincs érvényes Garmin-belépőkulcsod/],
    ["follow-busy-text-only", fail(409, { error: BUSY.error }), /Már fut egy szinkron/],
  ]) {
    const page = await app({ user, status: () => running, post: () => answer });
    await waitFor(() => text.test(header(page.host)));
    await settle(120);
    assert.match(header(page.host), text, user);
    assert.equal(page.calls.gets, 1, `${user}: the status is not polled`);
    assert.equal(page.calls.posts.length, 1, user);
    await page.unmount();
  }
});

test("Sync follow: switching accounts stops following", async () => {
  Object.assign(syncFollowTiming, { pollMs: 20, stallMs: 60000, maxMs: 60000 });
  let step = 0;
  const page = await app({ user: "follow-switch", status: () => ({ status: "running", run_id: "r5", phase: "wellness", progress: 40, updated_at: `t${(step += 1)}` }), post: () => fail(409, BUSY) });
  await waitFor(() => page.calls.gets > 1);
  resetGarminSync("someone-else");
  await settle(40);
  const gets = page.calls.gets;
  await settle(100);
  assert.equal(page.calls.gets, gets, "no polling for the previous account");
  assert.deepEqual(page.calls.posts, [{ run_id: "r5" }]);
  await page.unmount();
});

// Two tabs opened together: the other tab holds the lock, but its first step has not saved the new run yet.
const OLD = { status: "completed", run_id: "old", phase: "completed", progress: 100, completed_at: "2020-01-01T08:00:00Z", last_completed_at: "2020-01-01T08:00:00Z", updated_at: "2020-01-01T08:00:00Z" };

test("Sync follow: while only the previous finished run is visible, the original request is repeated, never with the old run_id", async () => {
  Object.assign(syncFollowTiming, { pollMs: 20, stallMs: 60000, maxMs: 60000 });
  const refresh = listenRefresh();
  let tries = 0;
  const page = await app({ user: "follow-old-run", status: () => OLD, post: body => {
    if (body.run_id === "old") return fail(409, { error: "Ez a szinkron már nem érvényes. Indíts újat." });
    tries += 1;
    if (tries <= 2) return fail(409, BUSY);
    return ok({ status: body.run_id ? "completed" : "running", run_id: "new", phase: "activities", progress: 50, updated_at: `t${tries}` });
  } });
  await waitFor(() => refresh.count >= 1);
  assert.deepEqual(page.calls.posts, [{}, {}, {}, { run_id: "new" }]);
  assert.equal(refresh.count, 1);
  assert.deepEqual(alerts(page.host), []);
  refresh.stop();
  await page.unmount();
});

test("Sync follow: a new run that finished between two status reads refreshes the data without another sync", async () => {
  Object.assign(syncFollowTiming, { pollMs: 20, stallMs: 60000, maxMs: 60000 });
  const refresh = listenRefresh(), done = new Date().toISOString();
  let gets = 0;
  const page = await app({ user: "follow-missed-run", status: () => (gets += 1) === 1 ? OLD : { ...OLD, run_id: "new", completed_at: done, last_completed_at: done, updated_at: done }, post: () => fail(409, BUSY) });
  await waitFor(() => refresh.count >= 1);
  await settle(80);
  assert.deepEqual(page.calls.posts, [{}], "the finished run is not started again");
  assert.equal(refresh.count, 1);
  assert.deepEqual(alerts(page.host), []);
  refresh.stop();
  await page.unmount();
});

test("Sync follow: at the very first sync there is no earlier run; the original request is repeated and the data refreshes", async () => {
  Object.assign(syncFollowTiming, { pollMs: 20, stallMs: 60000, maxMs: 60000 });
  const refresh = listenRefresh();
  let tries = 0;
  const page = await app({ user: "follow-first-run", status: () => ({ status: "idle", progress: 0 }), post: body => {
    tries += 1;
    if (tries <= 2) return fail(409, BUSY);
    return ok({ status: body.run_id ? "completed" : "running", run_id: "first", phase: "activities", progress: 50, updated_at: `t${tries}` });
  } });
  await waitFor(() => refresh.count >= 1);
  assert.deepEqual(page.calls.posts, [{}, {}, {}, { run_id: "first" }]);
  assert.equal(refresh.count, 1);
  assert.deepEqual(alerts(page.host), []);
  refresh.stop();
  await page.unmount();
});
