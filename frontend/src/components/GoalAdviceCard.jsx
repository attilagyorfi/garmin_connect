import { useEffect, useRef } from "react";
import { goalAdviceState, goalKey } from "../lib/goalAdvice.js";

// Server-side advice for the current goal (goal_advice in /api/dashboard). Advice written for an earlier goal is never
// shown as current: the card asks for a fresh answer once per goal and waits for it.
export function GoalAdviceCard({ advice, profile, onReload }) {
  const state = goalAdviceState(advice, profile), key = goalKey(profile), requested = useRef(null);
  useEffect(() => { if (state === "pending" && requested.current !== key) { requested.current = key; onReload?.(); } }, [state, key]);
  if (state === "hidden") return null;
  const cautious = state === "cautious";
  return <section className={`card goal-advice${cautious ? " cautious" : ""}`} aria-labelledby="goal-advice-title">
    <div className="section-head"><span className="eyebrow">CÉLHOZ IGAZÍTOTT TANÁCS</span><small>{state === "pending" ? "FRISSÜL" : cautious ? "RÉGI VAGY KEVÉS ADAT" : "AZ ELMÚLT 4 HÉT ADATAIBÓL"}</small></div>
    <h2 id="goal-advice-title">{state === "pending" ? "Átírjuk a tanácsot az új célodra" : cautious ? "Ehhez még kevés a friss adat" : "Ezt tedd most a célodért"}</h2>
    {state === "pending"
      ? <p role="status">Pár másodperc, és itt lesz az új célodhoz illő tanács.</p>
      : <ul>{advice.points.map(point => <li key={point.text}>{point.figure && <strong>{point.figure}</strong>}<span>{point.text}</span></li>)}</ul>}
  </section>;
}
