import { useEffect, useRef, useSyncExternalStore } from "react";
import { errorMessage } from "./api.js";

const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const AUTO_SYNC_AFTER_MS = 6 * 60 * 60 * 1000;

// One sync state for the whole app: the automatic run on opening and every sync button see the same job,
// so two runs never start side by side. The /api/sync status is read (and a running job resumed) once.
let state = { syncing: false, job: null, error: "", auto: false }, owner = null, loading = null, autoTried = false, generation = 0;
// The last run_id and good sync this tab has seen. They outlive the shown job, which a new run replaces with a neutral start.
let known = { runId: null, lastCompletedAt: null }, lastRead = -Infinity, rechecking = false;
const listeners = new Set(), completedHandlers = new Set();
const setState = patch => { state = { ...state, ...patch }; listeners.forEach(listener => listener()); };
const subscribe = listener => { listeners.add(listener); return () => listeners.delete(listener); };
const snapshot = () => state;

// A sign-out or another account drops the previous account's state; an older run's answers are ignored.
export function resetGarminSync(userId = null) { generation += 1; owner = userId; loading = null; autoTried = false; known = { runId: null, lastCompletedAt: null }; lastRead = -Infinity; rechecking = false; setState({ syncing: false, job: null, error: "", auto: false }); }
export function claimGarminSync(userId) { if (owner === null) owner = userId; else if (owner !== userId) resetGarminSync(userId); }

// While another tab drives the run, the server answers "sync_busy". This tab then follows the run from its status
// and only steps it itself once the status stops moving for stallMs (that tab was closed). maxMs caps the following.
// recheckMs: a tab that is seen again reads the status at most this often.
export const syncFollowTiming = { pollMs: 3000, stallMs: 90000, maxMs: 30 * 60 * 1000, recheckMs: 30000 };
const SYNC_BUSY = "sync_busy";
const STARTING = { status: "starting", phase: "starting", progress: 0, message: "Indul a szinkron…" };

const time = value => { const parsed = Date.parse(value || ""); return Number.isFinite(parsed) ? parsed : null; };
const lastGood = value => value?.last_completed_at || (value?.status === "completed" ? value.completed_at : null) || null;
// True when the status shows a good sync this tab has not seen yet.
const isNewer = value => { const next = lastGood(value), seen = known.lastCompletedAt; if (!next || next === seen) return false; return !seen || time(next) === null || time(seen) === null || time(next) > time(seen); };
const remember = value => { if (!value) return; if (value.run_id) known.runId = value.run_id; if (isNewer(value)) known.lastCompletedAt = lastGood(value); };
const showJob = value => { remember(value); setState({ job: value }); };
const readStatus = () => fetch("/api/sync").then(r => r.ok ? r.json() : null).catch(() => null);
const refreshData = async () => { window.dispatchEvent(new Event("hybrid-dashboard-refresh")); await Promise.all([...completedHandlers].map(handler => handler())); };

// hideRunId: the finished run known before a new start. It is not shown again while the other tab saves its new run.
async function follow(current, since, hideRunId = null) {
  let mark = null, movedAt = Date.now(), seenRunning = false;
  while (Date.now() - since < syncFollowTiming.maxMs) {
    await wait(syncFollowTiming.pollMs);
    if (current !== generation) return null;
    const value = await readStatus();
    if (current !== generation) return null;
    if (!value) continue;
    if (value.status === "running" || !hideRunId || value.run_id !== hideRunId) showJob(value);
    if (value.status !== "running") return { value, seenRunning };
    seenRunning = true;
    const next = [value.run_id, value.updated_at, value.phase, value.progress, value.retry_after_seconds].join("|");
    if (next !== mark) { mark = next; movedAt = Date.now(); }
    else if (Date.now() - movedAt >= syncFollowTiming.stallMs) return { value, seenRunning };
  }
  throw new Error("A szinkron a vártnál tovább tart. Töltsd újra az oldalt pár perc múlva.");
}

// Drives the resumable /api/sync job step by step. The server schedules back-off on Garmin rate limits
// (retry_after_seconds); a run that still failed keeps its progress and can be continued with its run_id.
// A manual run sends force, so the server's minimum interval never blocks the button. An automatic run never shows errors.
// observed: a run another tab or device drives. It is only followed from its status, without a step of its own.
async function run(initialRunId, auto, observed = null) {
  if (state.syncing) return;
  const current = generation, knownRunId = known.runId, fresh = !initialRunId && !observed, previous = state.job;
  // A new run shows a neutral start until its first answer, never the previous run's 100% or failure. A continued run keeps its progress.
  const starting = fresh ? { ...STARTING, last_completed_at: known.lastCompletedAt } : null;
  if (observed) remember(observed);
  setState({ syncing: true, error: "", auto, ...(starting ? { job: starting } : observed ? { job: observed } : {}) });
  let runId = initialRunId, followSince = null, busy = Boolean(observed);
  try {
    for (let step = 0; step < 20000; step += 1) {
      let body = null;
      if (!busy) {
        const r = await fetch("/api/sync", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(runId ? { run_id: runId } : auto ? {} : { force: true }) }), text = await r.text();
        if (current !== generation) return;
        try { body = JSON.parse(text); } catch { if (r.status === 404 || /page could not be found|doctype/i.test(text)) throw new Error("Ezen az előnézeten még nem működik a Garmin-szinkron."); throw new Error("A szinkron hibás választ kapott. Próbáld újra pár perc múlva."); }
        busy = r.status === 409 && body?.code === SYNC_BUSY;
        if (!busy) {
          if (body?.run_id) { showJob(body); runId = body.run_id; }
          if (!r.ok && r.status !== 202) throw new Error(body?.error || body?.message || `Nem sikerült a szinkron (${r.status}). Próbáld újra pár perc múlva.`);
        }
      }
      if (busy) {
        busy = false;
        followSince ??= Date.now();
        const followed = await follow(current, followSince, fresh ? knownRunId : null);
        if (!followed) return;
        body = followed.value;
        // A stalled run is taken over with its run_id.
        if (body.status === "running") { runId = body.run_id; continue; }
        // The other tab has the lock but has not saved its new run yet: the status still shows the job known before.
        // Its run_id is over, so the original request is repeated instead.
        if (fresh && !followed.seenRunning && (body.run_id || null) === knownRunId) continue;
        if (body.status !== "completed" && body.status !== "failed") break;
      }
      if (body.status === "completed") {
        // A skipped run ("recent") changed nothing, so there is nothing to reload.
        if (!body.skipped) await refreshData();
        break;
      }
      if (body.status === "failed") throw new Error(body.message || "Megszakadt a szinkron. Próbáld újra.");
      await wait(Math.max(350, Number(body.retry_after_seconds || 0) * 1000));
      if (current !== generation) return;
    }
  } catch (e) {
    if (current === generation && !auto) setState({ error: errorMessage(e, "Nem sikerült a szinkron. Próbáld újra pár perc múlva.") });
  } finally {
    // A start that got no answer shows the previous job again, so a failed run can still be continued.
    if (current === generation) setState({ syncing: false, auto: false, ...(starting && state.job === starting ? { job: previous } : {}) });
  }
}

export function loadGarminSync() {
  if (!loading) {
    const current = generation;
    lastRead = Date.now();
    loading = readStatus().then(value => {
      if (current !== generation) return null;
      if (value) { showJob(value); if (value.status === "running") run(value.run_id, false); }
      return value;
    });
  }
  return loading;
}

// When the tab is seen again: one fresh status read (never the cached first one), at most every recheckMs.
// A run started elsewhere is followed, a sync finished elsewhere refreshes the data once. It never starts a sync
// and stays quiet on errors. While this tab runs or follows a sync it does nothing.
export async function recheckGarminSync() {
  if (state.syncing || rechecking || !loading || Date.now() - lastRead < syncFollowTiming.recheckMs) return;
  const current = generation;
  rechecking = true; lastRead = Date.now();
  try {
    await loading;
    if (current !== generation || state.syncing) return;
    const value = await readStatus();
    if (current !== generation || !value || state.syncing) return;
    if (value.status === "running") { run(null, false, value); return; }
    const changed = isNewer(value), job = state.job;
    if (value.run_id !== job?.run_id || value.status !== job?.status || value.updated_at !== job?.updated_at) showJob(value);
    if (changed) await refreshData();
  } finally {
    if (current === generation) rechecking = false;
  }
}

// Bound to a signed-in account with a connected Garmin. The returned function removes the listeners.
export function watchGarminSync() {
  const current = generation, check = () => { if (current === generation && document.visibilityState !== "hidden") recheckGarminSync(); };
  document.addEventListener("visibilitychange", check); window.addEventListener("focus", check);
  return () => { document.removeEventListener("visibilitychange", check); window.removeEventListener("focus", check); };
}

const isRecent = (time, now) => { const value = Date.parse(time || ""); return Number.isFinite(value) && now - value < AUTO_SYNC_AFTER_MS; };

// Once per opening: a connected account whose last good sync is missing or older than 6 hours is refreshed.
// A running job is only resumed, and a run that failed within 6 hours is not retried on its own.
export async function autoStartGarminSync(garminStatus) {
  if (garminStatus?.status !== "connected" || autoTried) return;
  autoTried = true;
  const current = generation, value = await loadGarminSync(), now = Date.now();
  if (current !== generation || !value || state.syncing || value.status === "running") return;
  if (value.status === "failed" && isRecent(value.updated_at, now)) return;
  if (isRecent(value.last_completed_at || value.completed_at, now)) return;
  run(null, true);
}

export const useGarminSyncState = () => useSyncExternalStore(subscribe, snapshot, snapshot);

export function useGarminSync({ onCompleted } = {}) {
  const { syncing, job, error, auto } = useGarminSyncState(), completed = useRef(onCompleted);
  completed.current = onCompleted;
  useEffect(() => { const handler = () => completed.current?.(); completedHandlers.add(handler); loadGarminSync(); return () => { completedHandlers.delete(handler); }; }, []);
  const resumeRunId = job?.status === "failed" && job?.resumable ? job.run_id : null;
  return { syncing, job, error, auto, setError: value => setState({ error: value }), start: (runId = null) => run(runId, false), resumeRunId };
}
