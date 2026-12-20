import { useEffect, useRef, useState } from "react";
import brandMarkUrl from "./assets/hybrid-athlete-mark-on-dark.svg";
import { AssistantPanel } from "./components/AssistantPanel.jsx";
import { AnimatedBrandMark, BrandSplash, forceSplashPreview, splashWasShown } from "./components/Brand.jsx";
import { DashboardNotice } from "./components/DashboardNotice.jsx";
import { ExplainabilityLayer, MetricHeaderLayer } from "./components/Explainability.jsx";
import { Sidebar } from "./components/Sidebar.jsx";
import { MobileNav } from "./components/MobileNav.jsx";
import { PHONE_QUERY, useMediaQuery } from "./lib/useMediaQuery.js";
import { DATA_PAGES, SyncGate } from "./components/SyncGate.jsx";
import { accentOptions } from "./lib/accents.js";
import { fetchCloudState, mergeCloudState, patchCloudState } from "./lib/api.js";
import { useModalAccessibility } from "./lib/modalA11y.js";
import { autoStartGarminSync, claimGarminSync, loadGarminSync, resetGarminSync, useGarminSyncState, watchGarminSync } from "./lib/useGarminSync.js";
import { defaultProfile, readProfile } from "./lib/profile.js";
import { AuthScreen } from "./pages/AuthScreen.jsx";
import { AuthLinkNotice, pendingAuthLink } from "./components/AuthLinkNotice.jsx";
import { GuidedTour } from "./components/GuidedTour.jsx";
import { TOUR_VERSION } from "./lib/tourSteps.js";
import { BenchmarksPage } from "./pages/BenchmarksPage.jsx";
import { GoalPage } from "./pages/GoalPage.jsx";
import { InsightsPage } from "./pages/InsightsPage.jsx";
import { LiveJournalPage } from "./pages/LiveJournalPage.jsx";
import { LiveTrendsPage } from "./pages/LiveTrendsPage.jsx";
import { PersistentCalendarPage } from "./pages/PersistentCalendarPage.jsx";
import { PersonalOnboarding } from "./pages/PersonalOnboarding.jsx";
import { Placeholder } from "./pages/Placeholder.jsx";
import { ProfilePage } from "./pages/ProfilePage.jsx";
import { OverviewPage } from "./pages/OverviewPage.jsx";
import { SettingsPage } from "./pages/SettingsPage.jsx";
import { TodayLive } from "./pages/TodayLive.jsx";

export function App(){
  useModalAccessibility();
  const phone=useMediaQuery(PHONE_QUERY);
  const [authLink,setAuthLink]=useState(pendingAuthLink),[tourOpen,setTourOpen]=useState(false);
  const [collapsed,setCollapsed]=useState(false),[active,setActive]=useState(()=>new URLSearchParams(window.location.search).has("pro")?"Beállítások":"Ma"),[accent,setAccent]=useState(()=>localStorage.getItem("hybrid-accent")||"teal"),[profile,setProfile]=useState(readProfile),[onboarded,setOnboarded]=useState(()=>localStorage.getItem("hybrid-onboarding-version")==="2"),[cloudState,setCloudState]=useState(null),[showSplash,setShowSplash]=useState(()=>forceSplashPreview()||!splashWasShown()),[user,setUser]=useState(null),[authReady,setAuthReady]=useState(false),[dataReady,setDataReady]=useState(null),[garminStatus,setGarminStatus]=useState(null),[authNotice,setAuthNotice]=useState(""),[pageContext,setPageContext]=useState({});
  const applyAccent=value=>{const option=accentOptions.find(x=>x.id===value)||accentOptions[0],root=document.documentElement;setAccent(option.id);localStorage.setItem("hybrid-accent",option.id);root.style.setProperty("--accent",option.color);root.style.setProperty("--accent-soft",option.soft);root.style.setProperty("--accent-deep",option.deep);root.style.setProperty("--accent-text",option.text)};
  const saveProfile=value=>{setProfile(value);localStorage.setItem("hybrid-profile",JSON.stringify(value))};
  // After a profile save the server's normalized profile (e.g. whole weekly hours) replaces the local one, so the goal advice key matches.
  const saveCloudPatch=patch=>{setCloudState(current=>mergeCloudState(current,patch));patchCloudState(patch).then(next=>{setCloudState(next);if(patch.profile&&next?.profile){saveProfile(next.profile);window.dispatchEvent(new Event("hybrid-dashboard-refresh"))}}).catch(()=>{})};
  const saveProfileCloud=value=>{saveProfile(value);saveCloudPatch({profile:value})},applyAccentCloud=value=>{applyAccent(value);saveCloudPatch({accent:value})};
  useEffect(()=>applyAccent(accent),[]);
  useEffect(()=>{let activeRequest=true;fetch("/api/auth").then(response=>response.ok?response.json():{user:null}).then(body=>{if(activeRequest)setUser(body.user||null)}).catch(()=>{}).finally(()=>activeRequest&&setAuthReady(true));return()=>{activeRequest=false}},[]);
  useEffect(()=>{if(!user)return;let activeRequest=true;setCloudState(null);fetchCloudState().then(remote=>{if(!activeRequest)return;setCloudState(remote);if(remote.tour?.status!=="done")setTourOpen(true);if(remote.profile){saveProfile(remote.profile);localStorage.setItem("hybrid-onboarding-version","2");setOnboarded(true)}else{setProfile({...defaultProfile,name:user.name||"Sportoló"});setOnboarded(false)}if(remote.accent)applyAccent(remote.accent)}).catch(()=>{});return()=>{activeRequest=false}},[user?.id]);
  // Data-derived pages stay locked until the account has a synced (or seeded) dashboard snapshot.
  // Only the known 404 means "no data yet": any other failure keeps the opened pages, or asks for a retry if nothing was
  // opened. An answer to an older check, or to a previous account's one, is dropped.
  const dataCheck=useRef(0);
  const checkData=async()=>{const check=++dataCheck.current;let next="error";try{const response=await fetch("/api/dashboard");if(response.ok)next=true;else if(response.status===404&&(await response.json().catch(()=>null))?.code==="no_dashboard_data")next=false}catch{}if(check===dataCheck.current)setDataReady(current=>next==="error"&&current===true?true:next)};
  const retryData=()=>{setDataReady(null);checkData()};
  // The shared sync state belongs to the signed-in account; an old or missing sync starts once per opening.
  const garminSync=useGarminSyncState();
  useEffect(()=>{if(!user)return;claimGarminSync(user.id);loadGarminSync()},[user?.id]);
  useEffect(()=>{if(user)autoStartGarminSync(garminStatus)},[user?.id,garminStatus?.status]);
  // A sync started or finished in another tab or device shows up when this tab is seen again.
  useEffect(()=>{if(user&&garminStatus?.status==="connected")return watchGarminSync()},[user?.id,garminStatus?.status]);
  useEffect(()=>{if(!user)return;let activeRequest=true;setDataReady(null);checkData();fetch("/api/garmin").then(response=>response.ok?response.json():null).then(value=>{if(activeRequest)setGarminStatus(value)}).catch(()=>{});return()=>{activeRequest=false;dataCheck.current+=1}},[user?.id]);
  const signedOut=(notice="")=>{resetGarminSync();setAuthNotice(notice);setUser(null);setCloudState(null);setDataReady(null);setGarminStatus(null);setActive("Ma")},logout=async()=>{await fetch("/api/auth",{method:"DELETE"}).catch(()=>{});signedOut()};
  const navigate=(page,context={})=>{setPageContext(context);setActive(page)},openPage=page=>navigate(page);const pages={"Áttekintés":<OverviewPage profile={profile} onDataChanged={checkData}/>,"Ma":<TodayLive profile={profile} cloudState={cloudState} onCloudPatch={saveCloudPatch} onDataChanged={checkData}/>,"Naptár":<PersistentCalendarPage key={pageContext.calendarDate||"today"} profile={profile} cloudState={cloudState} onCloudPatch={saveCloudPatch} initialDate={pageContext.calendarDate} onNavigate={navigate}/>,"Trendek":<LiveTrendsPage profile={profile}/>,"Cél":<GoalPage key={pageContext.openAdaptive?"adaptive":"goal"} profile={profile} onEdit={()=>navigate("Profil")} cloudState={cloudState} onCloudPatch={saveCloudPatch} onNavigate={navigate} initialAdaptiveOpen={Boolean(pageContext.openAdaptive)}/>,"Insights":<InsightsPage profile={profile}/>,"Hol tartasz?":<BenchmarksPage/>,"Napló":<LiveJournalPage profile={profile} cloudState={cloudState} onCloudPatch={saveCloudPatch} initialActivityId={pageContext.journalActivityId} onNavigate={navigate}/>,"Profil":<ProfilePage profile={profile} onSave={saveProfileCloud}/>,"Beállítások":<SettingsPage accent={accent} onAccent={applyAccentCloud} profile={profile} onProfileSave={saveProfileCloud} user={user} onLogout={logout} garminStatus={garminStatus} onGarminStatus={setGarminStatus} onPasswordChanged={signedOut} onAccountDeleted={notice=>{setOnboarded(false);signedOut(notice)}} onStartTour={()=>setTourOpen(true)}/>};
  const gated=dataReady!==true&&DATA_PAGES.includes(active),gate=dataReady===null?<p className="sync-gate-loading" role="status">Megnézzük az adataidat…</p>:dataReady==="error"?<DashboardNotice status="error" onRetry={retryData}/>:<SyncGate garminStatus={garminStatus} onGarminStatus={setGarminStatus} onDataChanged={checkData}/>;
  const tourState=status=>({tour:{status,version:TOUR_VERSION,updatedAt:new Date().toISOString()}});
  const finishTour=()=>{setTourOpen(false);saveCloudPatch(tourState("done"))};
  const finishSplash=()=>{globalThis.sessionStorage?.setItem("hybrid-splash-shown","1");setShowSplash(false)};
  if(!authReady)return <div className="auth-loading"><img src={brandMarkUrl} alt=""/><span>Ellenőrizzük a belépésedet…</span></div>;
  if(user&&authLink)return <AuthLinkNotice kind={authLink} user={user} onSignOut={async()=>{setAuthLink(null);await logout()}} onStay={()=>{window.history.replaceState(null,"",window.location.pathname);setAuthLink(null)}}/>;
  if(!user)return <AuthScreen key={authNotice} notice={authNotice} onAuthenticated={value=>{setAuthNotice("");setUser(value)}}/>;
  const navLocked=dataReady===true?[]:DATA_PAGES.filter(page=>page!=="Ma"),navLockReason=dataReady===null?"checking":dataReady==="error"?"error":"sync";
  return <div className={phone?"app phone":"app"}>{phone?<MobileNav active={active} onActive={openPage} profile={profile} locked={navLocked} lockReason={navLockReason} garminStatus={garminStatus}/>:<Sidebar collapsed={collapsed} onToggle={()=>setCollapsed(!collapsed)} active={active} onActive={openPage} profile={profile} locked={navLocked} lockReason={navLockReason} garminStatus={garminStatus}/>}<main className="content" id="fo-tartalom">{gated?gate:pages[active]||<Placeholder page={active}/>}</main>{garminSync.syncing&&garminSync.auto&&!gated&&<p className="auto-sync-status" role="status"><AnimatedBrandMark className="sync-brand-mark"/><span>Frissítjük a Garmin-adataidat…</span><strong aria-hidden="true">{Math.round(garminSync.job?.progress||0)}%</strong></p>}{dataReady===true&&<AssistantPanel onPlansChanged={()=>fetchCloudState().then(setCloudState).catch(()=>{})}/>}<ExplainabilityLayer page={gated?`${active}:gate`:active}/><MetricHeaderLayer page={gated?`${active}:gate`:active}/>{showSplash&&onboarded&&<BrandSplash onDone={finishSplash}/>} {!onboarded&&<PersonalOnboarding profile={{...profile,name:user.name||profile.name}} accent={accent} onAccent={applyAccentCloud} onSave={saveProfileCloud} onDone={()=>{localStorage.setItem("hybrid-onboarding-version","2");setOnboarded(true);saveCloudPatch(tourState("pending"));setTourOpen(true)}}/>}{tourOpen&&onboarded&&!showSplash&&<GuidedTour onFinish={finishTour}/>}</div>
}
