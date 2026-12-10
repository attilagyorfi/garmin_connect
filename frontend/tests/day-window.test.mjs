import test from "node:test";
import assert from "node:assert/strict";
import { buildGoalReadiness } from "../src/lib/planning.js";
import { isInDays, lastDays } from "../src/lib/dates.js";

const ZONES = ["UTC", "Europe/Budapest", "America/Los_Angeles", "Pacific/Kiritimati"];
const profile = { goal: "Hibrid teljesítmény", weeklyHours: 8, strengthRatio: 30, trainingDays: ["H", "K", "Sze", "Cs", "P", "Szo"], restDay: "V" };
const run = (date, id) => ({ id, date, type: "Futás", name: "Futás", durationMin: 40, load: 40 });
const withZone = (zone, check) => { const previous = process.env.TZ; process.env.TZ = zone; try { check(); } finally { if (previous === undefined) delete process.env.TZ; else process.env.TZ = previous; } };

test("the goal page's 28-day window counts the first day's date-only sessions and ends today, in every time zone", () => {
  for (const zone of ZONES) withZone(zone, () => {
    for (const [today, first, before] of [["2026-12-10", "2026-11-13", "2026-11-12"], ["2026-04-05", "2026-03-09", "2026-03-08"], ["2026-11-15", "2026-10-19", "2026-10-18"]]) {
      const data = { today, readiness: 70, sessions: [run(before, "out"), run(first, "first"), run(today, "today")] };
      assert.equal(buildGoalReadiness(data, profile, today).recentCount, 2, `${zone} ${today}: the first day and today count, the day before does not`);
    }
  });
});

test("a day window is exactly the given number of calendar days, today included, in every time zone", () => {
  for (const zone of ZONES) withZone(zone, () => {
    assert.deepEqual(lastDays("2026-12-10", 28), { from: "2026-11-13", to: "2026-12-10" }, zone);
    assert.deepEqual(lastDays("2026-04-05", 28), { from: "2026-03-09", to: "2026-04-05" }, `${zone}: across the spring clock change`);
    assert.deepEqual(lastDays("2026-12-10", 30), { from: "2026-11-11", to: "2026-12-10" }, `${zone}: the trends page's 30 days`);
    const range = lastDays("2026-12-10", 28);
    assert.equal(isInDays("2026-11-13", range), true, zone);
    assert.equal(isInDays("2026-11-13T23:30:00", range), true, `${zone}: a session with a time of day stays on its own day`);
    assert.equal(isInDays("2026-11-12", range), false, zone);
    assert.equal(isInDays("2026-12-11", range), false, `${zone}: no future day`);
    assert.equal(isInDays(undefined, range), false, zone);
  });
});
