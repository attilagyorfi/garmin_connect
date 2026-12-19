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

import { formatHuf, proReturnNotice } from "../src/lib/pro.js";

test("prices are shown in Hungarian format", () => {
  assert.equal(formatHuf(2990), "2\u00a0990 Ft");
  assert.equal(formatHuf(29900), "29\u00a0900 Ft");
});

test("the return from Stripe gets a short notice", () => {
  assert.match(proReturnNotice("?pro=success"), /Köszönjük/);
  assert.match(proReturnNotice("?pro=cancel"), /megszakadt/);
  assert.equal(proReturnNotice("?pro=other"), "");
  assert.equal(proReturnNotice(""), "");
});
