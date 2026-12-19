// Pro features locked for this user (the "pro" block of /api/dashboard). Without that block, or with PRO_ENABLED off
// on the server, nothing is locked, so the app works as before.
export function isProLocked(data, feature) {
  return Array.isArray(data?.pro?.locked) && data.pro.locked.includes(feature);
}

// Pricing card (Pro 2/5). The server answers {enabled:false} while PRO_ENABLED is off.
export async function fetchBillingStatus(){const response=await fetch("/api/billing",{cache:"no-store"});if(!response.ok)throw new Error("billing-status-unavailable");return response.json()}
// Returns the Stripe page to open: "checkout" starts a subscription, "portal" manages an existing one.
export async function startBilling(action,plan){const response=await fetch("/api/billing",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action,plan})}),body=await response.json().catch(()=>({}));if(!response.ok||typeof body.url!=="string"||!body.url.startsWith("https://"))throw new Error(body.error||"Nem sikerült elindítani a fizetést. Próbáld újra pár perc múlva.");return body.url}
// Hungarian style always groups thousands ("2 990 Ft"); Intl leaves four-digit numbers ungrouped.
export const formatHuf=value=>`${String(Math.round(Number(value)||0)).replace(/\B(?=(\d{3})+(?!\d))/g,"\u00a0")} Ft`;
// Stripe sends people back with ?pro=success or ?pro=cancel.
export function proReturnNotice(search){const value=new URLSearchParams(search||"").get("pro");if(value==="success")return "Köszönjük! Az előfizetésed pár percen belül elindul.";if(value==="cancel")return "A fizetés megszakadt, nem vontunk le semmit. Bármikor újrakezdheted.";return ""}
