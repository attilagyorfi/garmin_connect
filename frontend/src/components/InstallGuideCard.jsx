import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { INSTALL_CHANGE_EVENT, canPromptInstall, isStandalone, promptInstall, readGuideHidden, saveGuideHidden } from "../lib/installPrompt.js";

// Rövid útmutató a telepítéshez. Telepített módban elrejthető, böngészőben mindig látszik.
export function InstallGuideCard(){
  const [standalone]=useState(()=>isStandalone()),[hidden,setHidden]=useState(()=>readGuideHidden()),[canInstall,setCanInstall]=useState(()=>canPromptInstall()),[busy,setBusy]=useState(false);
  useEffect(()=>{const update=()=>setCanInstall(canPromptInstall());window.addEventListener(INSTALL_CHANGE_EVENT,update);return()=>window.removeEventListener(INSTALL_CHANGE_EVENT,update)},[]);
  if(standalone&&hidden)return null;
  const install=async()=>{setBusy(true);try{await promptInstall()}finally{setBusy(false);setCanInstall(canPromptInstall())}};
  const hide=()=>{saveGuideHidden();setHidden(true)};
  return <section className="card accent-card install-guide-card" aria-labelledby="install-guide-title">
    <span className="eyebrow">TELEFON</span>
    <h2 id="install-guide-title">{standalone?"Már a telefonodon van":"Tedd fel a telefonodra"}</h2>
    <p>{standalone?"A kezdőképernyőről nyitod meg, mint egy alkalmazást. Ezt a leírást elrejtheted.":"Így a kezdőképernyőről nyílik, saját ikonnal, mint egy alkalmazás. Nem kell hozzá alkalmazásbolt."}</p>
    <ol className="install-steps">
      <li><b>iPhone</b><span>Nyisd meg az oldalt Safariban. Koppints a Megosztás gombra, aztán a Főképernyőhöz adás pontra.</span></li>
      <li><b>Android</b><span>Nyisd meg az oldalt Chrome-ban. A jobb felső menüben válaszd a Telepítés vagy az Alkalmazás telepítése pontot.</span></li>
    </ol>
    {(canInstall||standalone)&&<div className="accent-actions">
      {canInstall&&!standalone&&<button type="button" className="primary" disabled={busy} onClick={install}><Download size={17} aria-hidden="true"/> Telepítés</button>}
      {standalone&&<button type="button" onClick={hide}>Elrejtés</button>}
    </div>}
  </section>}
