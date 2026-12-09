import { useEffect, useRef, useState } from "react";
import { goalAdviceState, goalKey } from "../lib/goalAdvice.js";

// Server-side advice for the current goal (goal_advice in /api/dashboard). Advice written for an earlier goal is never
// shown as current: the card asks for a fresh answer once per goal. If that answer still belongs to another goal
// (e.g. the save failed), it stops waiting and says so instead of promising a new advice.
export function GoalAdviceCard({ advice, profile, onReload }) {
  const key = goalKey(profile), requested = useRef(null), [settledKey, setSettledKey] = useState(null);
  const matched = goalAdviceState(advice, profile), state = matched === "pending" && settledKey === key ? "outdated" : matched;
  useEffect(() => { if (matched === "pending" && requested.current !== key) { requested.current = key; Promise.resolve(onReload?.()).finally(() => setSettledKey(key)); } }, [matched, key]);
  if (state === "hidden") return null;
  const cautious = state === "cautious" || state === "outdated", waiting = state === "pending" || state === "outdated";
  return <section className={`card goal-advice${cautious ? " cautious" : ""}`} aria-labelledby="goal-advice-title">
    <div className="section-head"><span className="eyebrow">CÉLHOZ IGAZÍTOTT TANÁCS</span><small>{state === "pending" ? "FRISSÜL" : state === "outdated" ? "KORÁBBI CÉL" : cautious ? "RÉGI VAGY KEVÉS ADAT" : "AZ ELMÚLT 4 HÉT ADATAIBÓL"}</small></div>
    <h2 id="goal-advice-title">{state === "pending" ? "Átírjuk a tanácsot az új célodra" : state === "outdated" ? "Ez még a korábbi célodhoz szól" : cautious ? "Ehhez még kevés a friss adat" : "Ezt tedd most a célodért"}</h2>
    {waiting
      ? <p role="status">{state === "pending" ? "Pár másodperc, és itt lesz az új célodhoz illő tanács." : "Ezt a tanácsot még a korábbi célodra írtuk. Mentsd újra a célt, vagy töltsd újra az oldalt."}</p>
      : <ul>{advice.points.map(point => <li key={point.text}>{point.figure && <strong>{point.figure}</strong>}<span>{point.text}</span></li>)}</ul>}
  </section>;
}
