import test, { after, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { React, assertAccessible, click, close, dashboard, deferred, load, mockFetch, mount, ok, refresh, session, settle, testProfile, type } from "./helpers/ui.mjs";

after(close);
beforeEach(() => localStorage.clear());
const h = React.createElement;
const { goalKey, goalAdviceState } = await load("/src/lib/goalAdvice.js");
const { GoalPage } = await load("/src/pages/GoalPage.jsx");
const { App } = await load("/src/App.jsx");

const marathon = { ...testProfile, goal: "Futóteljesítmény", eventType: "marathon", eventName: "Budapest Maraton", eventDate: "2027-02-17" };
const advice = (profile, extra = {}) => ({
  goalKey: goalKey(profile), kind: profile.eventType ? "event" : "general", confidence: "normal", dataStatus: "fresh",
  points: profile.eventType
    ? [{ text: "70 nap, vagyis 10 hét van hátra a maratonig.", figure: "70 nap" }, { text: "Az elmúlt 4 hétben a leghosszabb állóképességi edzésed 95 perc volt.", figure: "95 perc" }]
    : [{ text: "Az elmúlt 4 hétben átlag heti 6,5 órát edzettél, a kereted 8 óra. Ez illik a keretedhez, így tartsd.", figure: "6,5 óra/hét" }, { text: "Az edzésidőd 28%-a volt erőedzés, a célod 30%. Jó az arány, maradhat így.", figure: "28% erő" }],
  ...extra,
});
const withAdvice = value => dashboard([session()], { goal_advice: value });
const page = (profile, handler) => { mockFetch({ "/api/dashboard": handler, "/api/model": () => ok({}) }); return mount(h(GoalPage, { profile, cloudState: { plans: [], feedback: {}, checkins: {} }, onCloudPatch() {}, onNavigate() {}, onEdit() {} })); };
const card = host => host.querySelector(".goal-advice");

test("goal key matches the backend format and ignores number formatting", () => {
  assert.equal(goalKey(marathon), "Futóteljesítmény|marathon|2027-02-17|||8|30");
  assert.equal(goalKey({ ...testProfile, eventType: "hike", hikeKm: "18", hikeGainM: 1200.0 }), "Hibrid teljesítmény|hike||18|1200|8|30");
  assert.equal(goalAdviceState(null, testProfile), "hidden");
  assert.equal(goalAdviceState(advice(testProfile), marathon), "pending");
});

test("Cél page: the advice card shows 2–4 points with their numbers", async () => {
  const view = await page(marathon, () => ok(withAdvice(advice(marathon))));
  const node = card(view.host);
  assert.ok(node, "nincs tanácskártya");
  const items = [...node.querySelectorAll("li")];
  assert.ok(items.length >= 2 && items.length <= 4);
  assert.equal(items[0].querySelector("strong").textContent, "70 nap");
  assert.match(node.textContent, /leghosszabb állóképességi edzésed 95 perc volt/);
  assert.match(node.querySelector("h2").textContent, /Ezt tedd most a célodért/);
  assert.doesNotMatch(node.textContent, /\?/);
  assert.equal(node.querySelector(".help-icon, [class*='question']"), null);
  await assertAccessible(node);
  await view.unmount();
});

test("Cél page: a goal change reloads the advice and never shows the old one as current", async () => {
  let calls = 0;
  const next = deferred();
  const view = await page(marathon, () => { calls += 1; return calls === 1 ? ok(withAdvice(advice(marathon))) : next.promise; });
  assert.match(card(view.host).textContent, /70 nap/);
  await view.render(h(GoalPage, { profile: testProfile, cloudState: { plans: [], feedback: {}, checkins: {} }, onCloudPatch() {}, onNavigate() {}, onEdit() {} }));
  await settle();
  assert.equal(calls, 2, "célváltás után nem kérte újra a tanácsot");
  assert.doesNotMatch(card(view.host).textContent, /70 nap|95 perc/);
  assert.match(card(view.host).querySelector('[role="status"]').textContent, /új célodhoz/);
  next.resolve(ok(withAdvice(advice(testProfile))));
  await settle();
  assert.match(card(view.host).textContent, /átlag heti 6,5 órát edzettél/);
  assert.equal(card(view.host).querySelector('[role="status"]'), null);
  assert.equal(calls, 2);
  await view.unmount();
});

test("Cél page: the refresh event sent after a profile save reloads the dashboard", async () => {
  let calls = 0;
  const view = await page(testProfile, () => { calls += 1; return ok(withAdvice(advice(testProfile))); });
  await refresh();
  assert.equal(calls, 2);
  await view.unmount();
});

test("Cél page: old or thin data gives a cautious card", async () => {
  const cautious = advice(testProfile, { confidence: "cautious", dataStatus: "stale", points: [{ text: "A legfrissebb adatod 12 napos (november 27.). Frissítsd a Garmin-adataidat, addig nem adunk biztos tanácsot.", figure: "12 nap" }, { text: "Az elmúlt 4 hétben átlag heti 6,5 órát edzettél, a kereted 8 óra.", figure: "6,5 óra/hét" }] });
  const view = await page(testProfile, () => ok(withAdvice(cautious)));
  const node = card(view.host);
  assert.ok(node.classList.contains("cautious"));
  assert.match(node.querySelector("h2").textContent, /Ehhez még kevés a friss adat/);
  assert.match(node.textContent, /RÉGI VAGY KEVÉS ADAT/);
  assert.match(node.textContent, /addig nem adunk biztos tanácsot/);
  assert.doesNotMatch(node.textContent, /Ezt tedd most/);
  await view.unmount();
});

test("Cél page: no advice in the answer shows no card", async () => {
  const view = await page(testProfile, () => ok(withAdvice(null)));
  assert.equal(card(view.host), null);
  await view.unmount();
});

test("Cél page: if the reload still brings advice for another goal, the card stops waiting and shows no old advice", async () => {
  let calls = 0;
  const view = await page(marathon, () => { calls += 1; return ok(withAdvice(advice(testProfile))); });
  await settle();
  const node = card(view.host);
  assert.equal(calls, 2, "egyszer kérte újra");
  assert.doesNotMatch(node.textContent, /FRISSÜL|Pár másodperc/);
  assert.match(node.textContent, /KORÁBBI CÉL/);
  assert.equal(node.querySelector('[role="status"]').textContent, "Ezt a tanácsot még a korábbi célodra írtuk. Mentsd újra a célt, vagy töltsd újra az oldalt.");
  assert.doesNotMatch(node.textContent, /6,5 óra|28% erő|Ezt tedd most/);
  assert.ok(node.classList.contains("cautious"));
  await assertAccessible(node);
  await view.unmount();
});

test("App: after a profile save the server's normalized profile is used, so the advice is ready", async () => {
  localStorage.setItem("hybrid-onboarding-version", "2"); sessionStorage.setItem("hybrid-splash-shown", "1");
  let serverProfile = testProfile;
  const state = () => ({ profile: serverProfile, accent: "teal", checkins: {}, feedback: {}, plans: [], tour: { status: "done", version: 1 } });
  const now = new Date().toISOString();
  mockFetch({
    "/api/auth": () => ok({ user: { id: "goal-advice-save", email: "goal-advice-save@example.test", name: "A" } }),
    "/api/state": options => {
      // The server keeps whole weekly hours (user_state.validate_profile).
      if (options.method === "PATCH") { const patch = JSON.parse(options.body); if (patch.profile) serverProfile = { ...patch.profile, weeklyHours: Math.trunc(patch.profile.weeklyHours) }; }
      return ok(state());
    },
    "/api/garmin": () => ok({ status: "connected", email_hint: "a•••@example.test" }),
    "/api/dashboard": () => ok(withAdvice(advice(serverProfile))),
    "/api/model": () => ok({}), "/api/sessions": () => ok({ sessions: [] }),
    "/api/sync": () => ok({ status: "completed", progress: 100, completed_at: now, last_completed_at: now }),
  });
  const view = await mount(h(App));
  await settle(60);
  const nav = label => click([...view.host.querySelectorAll(".sidebar button")].find(node => node.textContent.trim() === label));
  await nav("Profil");
  await type(view.host.querySelector('input[aria-label="Heti edzésidő"]'), "7.5");
  await click([...view.host.querySelectorAll("button")].find(node => node.textContent.trim() === "Profil mentése"));
  await settle(60);
  assert.equal(serverProfile.weeklyHours, 7);
  assert.equal(JSON.parse(localStorage.getItem("hybrid-profile")).weeklyHours, 7, "a helyi profil nem a szerver normalizált értéke");
  assert.notEqual(goalKey({ ...serverProfile, weeklyHours: 7.5 }), goalKey(serverProfile));
  await nav("Cél");
  await settle(60);
  const node = card(view.host);
  assert.ok(node, "nincs tanácskártya");
  assert.match(node.querySelector("h2").textContent, /Ezt tedd most a célodért/);
  assert.doesNotMatch(node.textContent, /FRISSÜL|KORÁBBI CÉL/);
  assert.equal(node.querySelectorAll("li").length, 2);
  await view.unmount();
});
