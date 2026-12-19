import { useEffect, useRef, useState } from "react";
import { errorMessage, NETWORK_ERROR_MESSAGE } from "../lib/api.js";
import { fetchBillingStatus, formatHuf, proReturnNotice, startBilling } from "../lib/pro.js";

const PLANS=[{key:"monthly",label:"Havi",unit:"hó"},{key:"yearly",label:"Éves",unit:"év"}];

// Pricing and payment for the Pro package. Renders nothing while PRO_ENABLED is off on the server.
// Without Stripe keys the prices still show, but there is no payment button.
export function ProPlanCard(){
  const [status,setStatus]=useState(null),[plan,setPlan]=useState("monthly"),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice]=useState(()=>proReturnNotice(window.location.search)),ref=useRef(null);
  useEffect(()=>{let alive=true;fetchBillingStatus().then(value=>{if(alive)setStatus(value)}).catch(()=>{if(alive)setStatus(null)});return()=>{alive=false}},[]);
  useEffect(()=>{if(!notice)return;try{const url=new URL(window.location.href);url.searchParams.delete("pro");window.history.replaceState(null,"",url.pathname+url.search+url.hash)}catch{}},[notice]);
  useEffect(()=>{if(notice&&status?.enabled)ref.current?.scrollIntoView?.({block:"start"})},[notice,status]);
  if(!status?.enabled)return null;
  const go=async(action)=>{setBusy(true);setError("");try{window.location.assign(await startBilling(action,plan))}catch(reason){setError(errorMessage(reason,NETWORK_ERROR_MESSAGE));setBusy(false)}};
  const prices=status.prices||{monthly:2990,yearly:29900};
  return <section ref={ref} className="card account-card pro-plan-card" id="settings-pro" aria-labelledby="pro-plan-title">
    <span className="eyebrow">PRO CSOMAG</span>
    <h2 id="pro-plan-title">Pro előfizetés</h2>
    {notice&&<p className="pro-plan-notice" role="status">{notice}</p>}
    <p>14 napig kártya nélkül kipróbálhatod. Utána a Pro funkciók lezárulnak, de az adataid megmaradnak.</p>
    <div className="pro-plan-features">
      <div><b>Ingyenes marad</b><ul><li>Garmin-szinkron</li><li>Áttekintés és trendek</li><li>Napi edzésjavaslat</li><li>Alap tippek</li></ul></div>
      <div><b>Pro</b><ul><li>Edzőtárs</li><li>Felkészülési terv versenyre, túrára</li><li>Összevetés a korosztályoddal</li><li>Letölthető heti jelentés</li></ul></div>
    </div>
    {status.subscribed?<p>{status.paymentIssue?"A legutóbbi fizetés nem sikerült. Az Előfizetés kezelése gombbal rendezheted.":"Van érvényes előfizetésed."}</p>:<div className="pro-plan-options" role="group" aria-label="Csomag választása">{PLANS.map(item=><button key={item.key} type="button" className={plan===item.key?"selected":""} aria-pressed={plan===item.key} onClick={()=>setPlan(item.key)}><b>{item.label}</b><span>{formatHuf(prices[item.key])} / {item.unit}</span></button>)}</div>}
    <p className="pro-plan-meta">Az árak bruttók, az áfát is tartalmazzák.{status.available?"":" Az online fizetés hamarosan indul."}</p>
    {error&&<p className="pro-plan-error" role="alert">{error}</p>}
    {status.available&&<div className="pro-plan-actions">
      {!status.subscribed&&<button type="button" className="primary" disabled={busy} onClick={()=>go("checkout")}>Előfizetés indítása</button>}
      {status.canManage&&<button type="button" className="secondary-button" disabled={busy} onClick={()=>go("portal")}>Előfizetés kezelése</button>}
    </div>}
  </section>;
}
