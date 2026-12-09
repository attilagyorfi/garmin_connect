import test, { after, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { React, budapestDay, button, click, close, dashboard, load, mockFetch, mount, ok, session, testProfile } from "./helpers/ui.mjs";

after(close);
beforeEach(() => localStorage.clear());
const h = React.createElement;
const { dataAgeDays, isDataOlderThan, isoDate, shiftIsoDate } = await load("/src/lib/dates.js");
const { buildGoalReadiness } = await load("/src/lib/planning.js");
const { GoalPage } = await load("/src/pages/GoalPage.jsx");
const { TodayLive } = await load("/src/pages/TodayLive.jsx");
const LABELS = /jó úton|épülő forma|figyelmet kér/i, NOW = /mostani regenerációdból/, RECOVERY_GAP = /regenerációd most korlátozza/;
const today = isoDate(new Date());
// A dashboard whose last data day is `age` days ago, with sessions in the 28 days before it.
const dataFrom = (age, extra = {}) => { const day = shiftIsoDate(today, -age); return dashboard([session("run-1", shiftIsoDate(day, -2)), { ...session("run-2", shiftIsoDate(day, -5)), type: "Erő", durationMin: 60 }], { today: day, readiness: 40, ...extra }); };
const dayLabel = value => new Date(`${value}T12:00:00`).toLocaleDateString("hu-HU", { month: "long", day: "numeric" });
const goalPage = async data => { mockFetch({ "/api/dashboard": () => ok(data), "/api/model": () => ok({}) }); return mount(h(GoalPage, { profile: testProfile, cloudState: { plans: [], feedback: {}, checkins: {} }, onCloudPatch() {}, onNavigate() {}, onEdit() {} })); };
const readinessBlock = host => [".goal-hero", ".goal-components", ".goal-gaps"].map(selector => host.querySelector(selector)?.textContent || "").join(" ");

test("data age is counted in whole local days, and only more than the limit is old", () => {
  assert.equal(dataAgeDays("2026-11-28", "2026-12-06"), 8);
  assert.equal(dataAgeDays("2026-03-25", "2026-04-01"), 7, "a nyári időszámítás váltása nem tolja el");
  assert.equal(dataAgeDays("2026-12-09", "2026-12-09"), 0);
  assert.equal(dataAgeDays(undefined, "2026-12-09"), null);
  assert.equal(dataAgeDays("nem dátum", "2026-12-09"), null);
  assert.equal(isDataOlderThan("2026-11-29", 7, "2026-12-06"), false);
  assert.equal(isDataOlderThan("2026-11-28", 7, "2026-12-06"), true);
  assert.equal(isDataOlderThan(undefined, 7, "2026-12-06"), false);
});

test("goal readiness: data at most 7 days old gives the same result as before", () => {
  for (const age of [0, 7]) {
    const data = dataFrom(age), result = buildGoalReadiness(data, testProfile, today);
    assert.deepEqual(result, buildGoalReadiness(data, testProfile, data.today), `${age} napos adat`);
    assert.ok(!("staleSince" in result));
    assert.ok(result.gaps.some(gap => RECOVERY_GAP.test(gap)));
    assert.equal(result.components.find(item => item.name === "Regeneráció").score, 40);
  }
});

test("goal readiness: 8-day-old data is marked and claims nothing about recovery right now", () => {
  const data = dataFrom(8), result = buildGoalReadiness(data, testProfile, today), fresh = buildGoalReadiness(data, testProfile, data.today);
  assert.equal(result.staleSince, data.today);
  assert.equal(result.score, fresh.score);
  assert.ok(!result.gaps.some(gap => RECOVERY_GAP.test(gap)));
});

test("Cél page: old data shows no rating and asks for fresh Garmin data", async () => {
  const data = dataFrom(8), page = await goalPage(data), block = readinessBlock(page.host);
  assert.doesNotMatch(block, LABELS);
  assert.doesNotMatch(block, NOW);
  assert.doesNotMatch(block, RECOVERY_GAP);
  assert.match(page.host.querySelector(".goal-hero").textContent, new RegExp(`Ez az értékelés a legutóbbi adataidból készült \\(${dayLabel(data.today)}\\)\\. Frissítsd a Garmin-adataidat\\.`));
  const ring = page.host.querySelector(".goal-score");
  assert.ok(ring.classList.contains("stale"), "a pontszám nincs halványítva");
  assert.match(ring.getAttribute("aria-label"), /legutóbbi adataid szerint/);
  assert.ok(page.host.querySelector(".goal-components").classList.contains("stale"));
  await page.unmount();
});

test("Cél page: 7-day-old data keeps the rating and the text as before", async () => {
  const data = dataFrom(7), page = await goalPage(data), hero = page.host.querySelector(".goal-hero"), score = buildGoalReadiness(data, testProfile).score;
  assert.equal(hero.querySelector(".eyebrow").textContent, (score >= 80 ? "jó úton" : score >= 60 ? "épülő forma" : "figyelmet kér").toUpperCase());
  assert.match(hero.textContent, /Az értékelés az elmúlt 28 nap 2 edzéséből, a heti keretedből és a mostani regenerációdból készült\./);
  assert.doesNotMatch(hero.textContent, /Frissítsd a Garmin-adataidat/);
  assert.equal(page.host.querySelector(".goal-score").getAttribute("aria-label"), `Felkészültség: ${score} pont a 100-ból`);
  assert.ok(!page.host.querySelector(".stale"));
  assert.match(page.host.querySelector(".goal-gaps").textContent, RECOVERY_GAP);
  await page.unmount();
});

test("Ma page: the reload button has the shared secondary style and reloads", async () => {
  localStorage.setItem(`hybrid-checkin-${budapestDay()}`, JSON.stringify({ soreness: 2, fatigue: 2, motivation: 4, stress: 2, pain: false, illness: false, note: "", savedAt: new Date().toISOString() }));
  let calls = 0;
  mockFetch({ "/api/dashboard": () => { calls += 1; return ok(dashboard([session()], { today: budapestDay(-3) })); }, "/api/sync": () => ok(null) });
  const page = await mount(h(TodayLive, { profile: testProfile, cloudState: { checkins: {} }, onCloudPatch() {} }));
  const reload = button(page.host, "Adatok újratöltése");
  assert.ok(reload, "nincs újratöltés gomb");
  assert.ok(reload.className.trim(), "a gombnak nincs osztálya");
  assert.ok(reload.classList.contains("secondary-button"));
  const rule = readFileSync(new URL("../src/sync-gate.css", import.meta.url), "utf8").match(/[^}]*\.secondary-button[^{]*\{([^}]*)\}/);
  assert.ok(rule, "nincs stílus a secondary-button osztályhoz");
  assert.match(rule[1], /min-height:42px/);
  assert.match(rule[1], /color:#e7ebe9/);
  assert.match(readFileSync(new URL("../src/styles.css", import.meta.url), "utf8"), /(^|[\s}]):focus-visible\{outline:2px solid/m, "nincs látható billentyűzetes fókusz");
  await click(reload);
  assert.equal(calls, 2);
  await page.unmount();
});
