import test, { after } from "node:test";
import assert from "node:assert/strict";
import { React, alerts, assertAccessible, click, close, dashboard, deferred, fail, load, mockFetch, mount, ok, settle, statuses, testProfile } from "./helpers/ui.mjs";

after(close);
const h = React.createElement;
const CONNECTED = { status: "connected", email_hint: "a•••@example.test" };
const PILL = "Frissítjük a Garmin-adataidat…";
const ago = hours => new Date(Date.now() - hours * 3600000).toISOString();
const accepted = body => ({ ...ok(body), status: 202 });
const { App } = await load("/src/App.jsx");

// Every test signs in with its own account: the shared sync state starts over for another account.
const app = async ({ user, garmin = CONNECTED, sync, post = () => ok({ status: "completed", progress: 100, completed_at: ago(0) }) }) => {
  localStorage.setItem("hybrid-onboarding-version", "2"); sessionStorage.setItem("hybrid-splash-shown", "1");
  const posts = [];
  mockFetch({
    "/api/auth": () => ok({ user: { id: user, email: `${user}@example.test`, name: "A" } }),
    "/api/state": () => ok({ profile: testProfile, accent: "teal", checkins: {}, feedback: {}, plans: [], tour: { status: "done", version: 1 } }),
    "/api/garmin": () => ok(garmin),
    "/api/dashboard": () => ok(dashboard()),
    "/api/model": () => ok({}), "/api/sessions": () => ok({ sessions: [] }),
    "/api/sync": options => { if (options.method !== "POST") return ok(sync); const body = JSON.parse(options.body); posts.push(body); return post(body); },
  });
  const page = await mount(h(App));
  await settle(60);
  return { ...page, posts };
};
const newRuns = posts => posts.filter(body => !body.run_id);
const syncButton = host => host.querySelector(".content .header-actions button");
const nav = (host, label) => click([...host.querySelectorAll(".sidebar button")].find(node => node.textContent.trim() === label));

test("Auto sync: an old sync starts exactly one run on opening, and the sync buttons share it", async () => {
  for (const [user, sync] of [["auto-old", { status: "completed", completed_at: ago(7), last_completed_at: ago(7) }], ["auto-never", { status: "idle", progress: 0 }], ["auto-failed-long-ago", { status: "failed", run_id: "f0", updated_at: ago(9), last_completed_at: ago(30) }]]) {
    let refreshes = 0; const onRefresh = () => { refreshes += 1; };
    window.addEventListener("hybrid-dashboard-refresh", onRefresh);
    const step = deferred();
    const page = await app({ user, sync, post: body => body.run_id ? step.promise : accepted({ run_id: "auto-1", status: "running", progress: 40, message: "Letöltjük az összes edzésedet…" }) });
    assert.deepEqual(newRuns(page.posts), [{}], `${user}: one run, without force`);
    await settle(400);
    assert.ok(statuses(page.host).some(text => text.includes(PILL)), `${user}: the small status shows`);
    await assertAccessible(page.host.querySelector(".auto-sync-status"));
    assert.equal(page.host.querySelector(".content .sync-progress"), null, "the big progress panel stays hidden for an automatic run");
    assert.equal(syncButton(page.host).disabled, true);
    await click(syncButton(page.host));
    await page.render(h(App)); await settle();
    await nav(page.host, "Áttekintés");
    assert.equal(syncButton(page.host).disabled, true);
    await click(syncButton(page.host));
    assert.equal(newRuns(page.posts).length, 1, `${user}: the buttons never start a second run`);
    step.resolve(ok({ run_id: "auto-1", status: "completed", progress: 100, completed_at: ago(0), last_completed_at: ago(0) })); await settle(60);
    assert.ok(refreshes >= 1, `${user}: the data is refreshed at the end`);
    assert.ok(!statuses(page.host).some(text => text.includes(PILL)));
    await page.render(h(App)); await nav(page.host, "Ma"); await settle(60);
    assert.equal(newRuns(page.posts).length, 1, `${user}: no second automatic run in the same opening`);
    assert.deepEqual(alerts(page.host), []);
    window.removeEventListener("hybrid-dashboard-refresh", onRefresh);
    await page.unmount();
  }
});

test("Auto sync: no run for a fresh sync, a recent failure, a running job or a Garmin that is not connected", async () => {
  const old = { status: "completed", completed_at: ago(8) };
  const cases = [
    ["fresh", { sync: { status: "completed", completed_at: ago(1), last_completed_at: ago(1) } }],
    ["fresh-carried", { sync: { status: "failed", run_id: "f1", updated_at: ago(7), last_completed_at: ago(2) } }],
    ["failed-recently", { sync: { status: "failed", run_id: "f2", resumable: true, updated_at: ago(1), last_completed_at: ago(30) } }],
    ["reauth", { garmin: { status: "reauth_required", email_hint: "a•••@example.test" }, sync: old }],
    ["disconnected", { garmin: { status: "disconnected" }, sync: old }],
    ["running", { sync: { status: "running", run_id: "r-run", progress: 20 } }],
  ];
  for (const [user, options] of cases) {
    const page = await app({ user, ...options });
    assert.equal(newRuns(page.posts).length, 0, user);
    if (user === "running") assert.deepEqual(page.posts, [{ run_id: "r-run" }], "the running job is only continued");
    await page.unmount();
  }
});

test("Auto sync: a failed automatic run stays quiet, and the button still works and shows its own error", async () => {
  const page = await app({ user: "auto-409", sync: { status: "completed", completed_at: ago(12) }, post: body => body.force ? fail(503, { error: "A Garmin most nem válaszol. Próbáld újra pár perc múlva." }) : fail(409, { error: "Már fut egy szinkron. Várj egy kicsit, aztán próbáld újra." }) });
  assert.deepEqual(page.posts, [{}]);
  assert.deepEqual(alerts(page.host), []);
  assert.doesNotMatch(page.host.textContent, /Már fut egy szinkron/);
  assert.equal(document.querySelector(".modal-backdrop"), null);
  assert.equal(syncButton(page.host).disabled, false);
  await click(syncButton(page.host)); await settle(60);
  assert.deepEqual(page.posts, [{}, { force: true }]);
  assert.match(page.host.querySelector(".content .header-actions").textContent, /A Garmin most nem válaszol/);
  await page.unmount();
});
