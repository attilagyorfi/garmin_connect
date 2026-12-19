import test from "node:test";
import assert from "node:assert/strict";
import { isProLocked } from "../src/lib/pro.js";

test("nothing is locked without a pro block (PRO_ENABLED off or older answer)", () => {
  assert.equal(isProLocked(null, "benchmarks"), false);
  assert.equal(isProLocked({}, "benchmarks"), false);
  assert.equal(isProLocked({ pro: { enabled: false, active: true, locked: [] } }, "benchmarks"), false);
});

test("only the listed features are locked", () => {
  const data = { pro: { enabled: true, active: false, locked: ["assistant", "event_plans", "benchmarks", "weekly_report"] } };
  assert.equal(isProLocked(data, "benchmarks"), true);
  assert.equal(isProLocked(data, "event_plans"), true);
  assert.equal(isProLocked(data, "dashboard"), false);
});
