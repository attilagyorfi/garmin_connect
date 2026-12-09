// The goal an advice was written for. Must match goal_key() in goal_advice.py: the dashboard answer carries it,
// and the Cél page shows the advice only while it still belongs to the profile on screen.
const keyNumber = value => { if (value === null || value === undefined || value === "") return ""; const number = Number(value); return Number.isFinite(number) ? String(number) : ""; };
export const goalKey = profile => [profile?.goal || "", profile?.eventType || "", profile?.eventDate || "", ...["hikeKm", "hikeGainM", "weeklyHours", "strengthRatio"].map(key => keyNumber(profile?.[key]))].join("|");

// "hidden" (nothing to show) | "pending" (written for an earlier goal, a fresh one is on its way) | "cautious" | "ready"
export function goalAdviceState(advice, profile) {
  if (!advice || !Array.isArray(advice.points) || !advice.points.length) return "hidden";
  if (advice.goalKey !== goalKey(profile)) return "pending";
  return advice.confidence === "normal" ? "ready" : "cautious";
}
