import { Lock } from "lucide-react";

// Shown in place of a Pro feature when the server says it is locked. The saved data stays; only the feature waits.
export function ProLockedCard({ title }) {
  return <section className="card pro-locked" aria-labelledby="pro-locked-title">
    <span className="eyebrow"><Lock size={15} aria-hidden="true"/> PRO</span>
    <h2 id="pro-locked-title">{title}</h2>
    <p>Ez a Pro csomag része. Előfizetéssel eléred. Az adataid közben is megmaradnak.</p>
  </section>;
}
