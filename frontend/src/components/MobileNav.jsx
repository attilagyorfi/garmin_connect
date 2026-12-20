import { useState } from "react";
import { Ellipsis, LockKeyhole, Settings2, X } from "lucide-react";
import { AvatarView } from "./Avatar.jsx";
import { BrandLogo } from "./Brand.jsx";
import { LOCK_HINT, NAV_LABELS, nav } from "./Sidebar.jsx";

// Phone layout: the four pages used every day sit in the bottom bar, the rest open from "Több".
export const MOBILE_MAIN_PAGES = ["Ma", "Áttekintés", "Naptár", "Napló"];
const SETTINGS = ["Beállítások", Settings2];

function NavButton({ label, Icon, active, locked, lockReason, onPick }) {
  const name = NAV_LABELS[label] || label;
  const hint = LOCK_HINT[lockReason] || LOCK_HINT.sync;
  const lockLabel = lockReason === "error" || lockReason === "checking" ? `${name}, zárolva. ${hint}` : `${name}, zárolva`;
  return <button type="button" aria-label={locked ? lockLabel : name} aria-current={active === label ? "page" : undefined} className={[active === label ? "active" : "", locked ? "locked" : ""].join(" ").trim()} disabled={locked} aria-disabled={locked} title={locked ? hint : undefined} onClick={() => onPick(label)} data-tour={label === "Beállítások" ? "settings" : label}>
    <Icon size={22} aria-hidden="true"/><span>{name}</span>{locked && <LockKeyhole className="nav-lock" aria-hidden="true"/>}
  </button>;
}

/** Top brand bar and bottom navigation for phones. Rendered only below the phone breakpoint. */
export function MobileNav({ active, onActive, profile, locked = [], lockReason = "sync", garminStatus }) {
  const [open, setOpen] = useState(false);
  const items = [...nav, SETTINGS];
  const main = MOBILE_MAIN_PAGES.map(page => items.find(([label]) => label === page));
  const more = items.filter(([label]) => !MOBILE_MAIN_PAGES.includes(label));
  const moreActive = more.some(([label]) => label === active);
  const pick = label => { setOpen(false); onActive(label); };
  const props = label => ({ active, locked: locked.includes(label), lockReason, onPick: pick });
  return <>
    <header className="mobile-topbar"><BrandLogo/></header>
    <nav className="mobile-nav" aria-label="Alsó navigáció" data-tour="nav">
      {main.map(([label, Icon]) => <NavButton key={label} label={label} Icon={Icon} {...props(label)}/>)}
      <button type="button" className={moreActive ? "active" : undefined} aria-current={moreActive ? "page" : undefined} aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(true)}><Ellipsis size={22} aria-hidden="true"/><span>Több</span></button>
    </nav>
    {open && <div className="modal-backdrop mobile-more-backdrop" onClick={event => { if (event.target === event.currentTarget) setOpen(false); }}>
      <section className="modal mobile-more">
        <div className="mobile-more-head"><h2>További oldalak</h2><button type="button" className="close" aria-label="Bezárás" onClick={() => setOpen(false)}><X size={22} aria-hidden="true"/></button></div>
        <div className="mobile-more-list">{more.map(([label, Icon]) => <NavButton key={label} label={label} Icon={Icon} {...props(label)}/>)}</div>
        <div className="profile mobile-more-profile"><AvatarView profile={profile} size="small"/><div><b>{profile?.name || "Sportoló"}</b><small>{garminStatus?.status === "connected" ? "Garmin csatlakoztatva" : "Nincs Garmin-kapcsolat"}</small></div></div>
      </section>
    </div>}
  </>;
}
