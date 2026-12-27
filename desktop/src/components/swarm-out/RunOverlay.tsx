/**
 * RunOverlay — one Hive run in a pop-up over the page (design
 * docs/design/2026-12-27-hive-run-popup.md). It answers, in this order: who has the run and
 * is anything mine (./RunStateBar), what came of it (./RunResult), what changed
 * (./RunChanges, a page of its own inside the pop-up), how it went (./RunSide, ./RunRecord),
 * and what can be done (./RunActions).
 *
 * This file is the shell: the header, the layer (focus moves in and back, Tab stays inside,
 * Esc goes to the topmost layer), J / K, when it closes, and what is read. Every place that
 * shows a Hive run opens this one pop-up.
 *
 * Keys: J / K the next / previous run of the order frozen when it opened; the commands' own;
 * Esc one step back (a box, a record, the changes page), then out. While words are half
 * typed or an answer half given, no step away leaves them (J / K, a click outside, a file or
 * a session opened from inside); Esc or Cancel closes the box, and what was typed is there the
 * next time it opens (./runDrafts). An answer half given is left only by the close button.
 *
 * It closes when you leave it: opening a session, a file opened by a click inside it (one an
 * agent opens never closes it), the panel going off screen, or its run disappearing. Reading
 * changes and merging never close it. After accepting or discarding it moves to the next run,
 * or closes (from the history: closes).
 *
 * @exports RunOverlay
 */
import { useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { swarmOutService, type DispatchPlanAttempt, type SwarmOutAsk, type SwarmOutDecision, type SwarmOutHostAnswer, type SwarmOutResult, type SwarmOutReviewState, type SwarmOutRun } from '../../services/swarmOut';
import { useDialogLayer } from '../../hooks/useLayer';
import { AskPersonCard } from './funnel';
import { brainLabel, resultErrorLabel } from './live';
import { PanelHiddenContext, useOpenRun } from './openSession';
import { muted } from './popParts';
import { inScope, RunActions, type PanelMode } from './RunActions';
import { RunChanges, type At } from './RunChanges';
import { RunRecord, recordsOf, type RecordKey } from './RunRecord';
import { RunResult } from './RunResult';
import { RunSide } from './RunSide';
import { OwnerButton, RunStateBar } from './RunStateBar';
import { firstFile, repoChanges } from './changedFiles';
import { useDrafts } from './runDrafts';
import { stripWp } from './runGroups';
import { actionOf, DONE_STAGES, stageOf, typingIn, waitsOf, waitsOnPerson } from './runReview';
import { POP_TONE, runPopState } from './runState';
import { durText, WARN_TEXT } from './runText';
import { SwarmOutWaitCard } from './SwarmOutWaitCard';
import { TONE_VAR } from './tone';
import { useCorrection } from './useCorrection';
import { useRunOwner } from './useRunOwner';
import { useTakeBack } from './useTakeBack';
import { runTime, runWhere } from './where';

/** The position label and the previous / next labels of each walk: "waiting for you"
 *  only where the order is the runs that wait for the person. */
const WALK_KEYS = {
  waiting: { position: 'swarmOut.review.position', previous: 'swarmOut.review.previous', next: 'swarmOut.review.next' },
  runs: { position: 'swarmOut.review.positionRuns', previous: 'swarmOut.review.previousRun', next: 'swarmOut.review.nextRun' },
  records: { position: 'swarmOut.review.positionRecords', previous: 'swarmOut.review.previousRecord', next: 'swarmOut.review.nextRecord' },
} as const;

export function RunOverlay({ runs, asks, answered = [], order, walk = 'waiting', id, onSelect, onSettled, onClose, onFileOpened, onReload, now, places, attempts }: {
  runs: SwarmOutRun[]; asks: SwarmOutAsk[];
  /** a package's run -> its plan's title and its package id (the run board's groups) */
  places?: Map<string, { plan: string; wp: string }>;
  /** a package's run -> every attempt of its package (listed from the second one on) */
  attempts?: Map<string, DispatchPlanAttempt[]>;
  /** the waits answered from here: each stays as its one line */
  answered?: SwarmOutAsk[];
  /** the runs J / K walk, frozen when it opened: the runs waiting for you, a board's runs
   *  as listed (``runs``), or the history's records as listed (``walk``) */
  order: string[];
  walk?: 'waiting' | 'runs' | 'records';
  id: string;
  onSelect: (id: string) => void;
  /** a run was settled from here: drop it from the order */
  onSettled?: (id: string) => void;
  onClose: () => void;
  /** a file or a session was opened from here (it has closed): the host steps aside too, so
   *  what opened is in view (a Brain page's overlay) */
  onFileOpened?: () => void;
  onReload: () => void;
  now: number;
}) {
  const { t } = useTranslation();
  const r = runs.find((x) => x.dispatch_id === id) ?? null;
  const hidden = useContext(PanelHiddenContext);
  const dialogRef = useRef<HTMLDivElement>(null);
  // focus goes back to what opened it when it closes (it closes by unmounting)
  const opener = useRef<HTMLElement | null>(typeof document === 'undefined' ? null : document.activeElement as HTMLElement | null);
  useEffect(() => () => { const el = opener.current; if (el && el.isConnected) el.focus(); }, []);
  // words half typed or an answer half given: the run's own part says so
  const [keeps, setKeeps] = useState(false);
  const keepsRef = useRef(keeps);
  keepsRef.current = keeps;
  /** one step back inside the run's part; false: nothing to step back from */
  const stepBack = useRef<() => boolean>(() => false);
  const [fetchKey, setFetchKey] = useState(0);
  const refetch = useCallback(() => setFetchKey((k) => k + 1), []);

  // it never outlives its place: its run gone, or the panel off screen
  useEffect(() => { if (!r || hidden) onClose(); }, [r, hidden, onClose]);
  // a file opened by a click inside it opens in the Canvas, beneath: the pop-up steps aside.
  // The click is marked in the capture phase and the open-file event it causes is sent in the
  // same task; one an agent sends (detail.by 'agent') is not the person's.
  const clickInside = useRef(false);
  const markClick = () => { clickInside.current = true; queueMicrotask(() => { clickInside.current = false; }); };
  const leave = useCallback(() => { onClose(); onFileOpened?.(); }, [onClose, onFileOpened]);
  useEffect(() => {
    const onOpenFile = (e: Event) => {
      if (!clickInside.current || (e as CustomEvent).detail?.by === 'agent' || keepsRef.current) return;
      leave();
    };
    document.addEventListener('swarm:open-file', onOpenFile);
    return () => document.removeEventListener('swarm:open-file', onOpenFile);
  }, [leave]);

  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const idNow = useRef(id);
  idNow.current = id;
  const refresh = useCallback(async () => {
    // an answer that comes once another run is shown is not that run's
    const here = () => idNow.current === id;
    setRefreshing(true); setRefreshError(null);
    try {
      const got = await swarmOutService.refresh(id);
      if (got?.result_error && here()) setRefreshError(resultErrorLabel(got.result_error));
      onReload(); refetch();
    } catch {
      if (here()) setRefreshError(t('swarmOut.detail.failed'));
    } finally { setRefreshing(false); }
  }, [id, onReload, refetch, t]);
  useEffect(() => { setRefreshError(null); }, [id]);

  const pos = order.indexOf(id);
  // merged from here: it stays in view, and leaves the order once the person moves on
  const merged = useRef(new Set<string>());
  const step = useCallback((d: number) => {
    if (pos < 0 || order.length === 0) return;
    const next = order[(pos + d + order.length) % order.length];
    if (next && next !== id) onSelect(next);
    if (next !== id && walk !== 'records' && merged.current.has(id)) onSettled?.(id);
  }, [id, onSelect, onSettled, order, pos, walk]);
  const onDone = useCallback((closed: boolean) => {
    onReload();
    if (!closed) { refetch(); return; }
    onSettled?.(id);
    // the history's records are not a queue of work: settling one ends the look at it
    if (walk === 'records') { onClose(); return; }
    const rest = order.filter((x) => x !== id);
    const next = rest[pos >= 0 ? Math.min(pos, rest.length - 1) : 0];
    if (next) onSelect(next); else onClose();
  }, [id, onClose, onReload, onSelect, onSettled, order, pos, refetch, walk]);
  const onMerged = useCallback((all: boolean) => { if (all) merged.current.add(id); onReload(); refetch(); }, [id, onReload, refetch]);

  useDialogLayer(true, dialogRef, () => { if (!stepBack.current()) onClose(); });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (keepsRef.current || typingIn(e.target) || !inScope(dialogRef, e.target) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === 'j' || e.key === 'J') { e.preventDefault(); step(1); }
      if (e.key === 'k' || e.key === 'K') { e.preventDefault(); step(-1); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [step]);

  if (!r) return null;
  const place = places?.get(id) ?? null;
  const title = place ? stripWp(r.title, place.wp) : r.title;
  const iconBtn = (name: string, label: string, onClick: () => void, testId: string, off = false, key?: string) => (
    <button type="button" className="icon-btn-lg" onClick={onClick} disabled={off} aria-label={label} data-testid={testId}
      title={key ? t('swarmOut.review.withKey', { label, key }) : label}>
      <span aria-hidden className="material-symbols-outlined icon-md">{name}</span>
    </button>
  );
  // pt-11: the macOS title bar overlays the top 28px of the window (TitleBarStyle::Overlay,
  // src-tauri/src/lib.rs); the card starts 16px below it, and its height is a share of the
  // scrim's own box (100%), not of the viewport height, so the whole card stays in view.
  return createPortal(
    <div className="run-card-scrim fixed inset-0 z-[60] flex items-center justify-center px-4 pb-4 pt-11"
      onMouseDown={(e) => { if (e.target === e.currentTarget && !keeps) onClose(); }} data-testid="swarm-out-review-overlay">
      <div ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label={r.title} onClickCapture={markClick}
        className="run-card flex h-[min(880px,100%)] w-[1120px] max-w-full flex-col overflow-hidden text-body outline-none">
        <div className="flex flex-wrap items-start gap-x-4 gap-y-1 px-6 pb-3.5 pt-[18px]">
          <div className="min-w-0 flex-1 basis-[240px]">
            <h1 className="m-0 line-clamp-2 break-words text-title font-semibold text-[var(--color-text)]" title={r.title} data-testid="swarm-out-review-title">
              {place && <span className="so-wp mr-2 text-small">{place.wp}</span>}{title}
            </h1>
            <Meta r={r} plan={place && place.plan.trim() !== title.trim() ? place.plan : null} now={now} />
          </div>
          <div className={`ml-auto flex items-center gap-0.5 text-small ${muted}`}>
            {pos >= 0 && (walk === 'waiting' || order.length > 1) && <>
              <span className="mr-1 whitespace-nowrap tabular-nums" data-testid="swarm-out-review-position">{place && walk === 'runs'
                ? t('swarmOut.review.positionPlan', { plan: place.plan, wp: place.wp, n: pos + 1, total: order.length })
                : t(WALK_KEYS[walk].position, { n: pos + 1, total: order.length })}</span>
              {order.length > 1 && <>
                {iconBtn('chevron_left', t(WALK_KEYS[walk].previous), () => step(-1), 'swarm-out-review-previous', keeps, 'K')}
                {iconBtn('chevron_right', t(WALK_KEYS[walk].next), () => step(1), 'swarm-out-review-next', keeps, 'J')}
              </>}
            </>}
            {iconBtn('refresh', t('swarmOut.detail.refresh'), () => { void refresh(); }, 'swarm-out-review-refresh', refreshing)}
            {iconBtn('close', t('swarmOut.review.close'), onClose, 'swarm-out-review-close', false, keeps ? undefined : 'Esc')}
          </div>
          {refreshError && <div className="w-full break-words text-small" style={{ color: TONE_VAR.error }} role="alert" data-testid="swarm-out-review-refresh-error">{refreshError}</div>}
        </div>
        {/* its own per run: nothing typed, opened or on its way for one run is another's */}
        <RunBody key={id} r={r} runs={runs} asks={asks} answered={answered} attempts={attempts?.get(id) ?? []} now={now} fetchKey={fetchKey}
          dialogRef={dialogRef} stepBack={stepBack} onKeeps={setKeeps} onRefetch={refetch} onReload={onReload} onDone={onDone} onMerged={onMerged}
          onClose={onClose} onLeave={leave} />
      </div>
    </div>,
    document.body,
  );
}

/** Where it ran, for how long and for how much; the plan and the Swarm Run it belongs to. */
function Meta({ r, plan, now }: { r: SwarmOutRun; plan: string | null; now: number }) {
  const { t } = useTranslation();
  const where = runWhere(r, null);
  const time = runTime(r, now);
  // a run that waits for an answer is still running, with nothing to count but when it was sent
  const going = time.phase === 'running' ? time.min
    : stageOf(r) === 'needs_answer' && r.result?.active_s == null ? Math.max(0, (now - Date.parse(r.sent_at)) / 60000) : null;
  const took = going != null ? t('swarmOut.pop.runningFor', { dur: durText(t, going * 60) })
    : r.result?.active_s ? t(r.result.active_partial ? 'swarmOut.pop.tookAtLeast' : 'swarmOut.pop.took', { dur: durText(t, r.result.active_s) }) : null;
  const cost = r.result?.cost_usd;
  const parts = [brainLabel(r), where.name, took, cost != null ? `${r.result?.cost_partial ? '≥ ' : ''}$${cost.toFixed(1)}` : null].filter(Boolean).join(' · ');
  return (
    <div className={`mt-0.5 break-words text-small ${muted}`} data-testid="swarm-out-review-meta">
      {plan && <><span data-testid="swarm-out-review-plan">{plan}</span> · </>}
      <span title={where.raw}>{parts}</span>
      {/* waiting on the person, the state itself says it */}
      {r.cleanup_soon && !waitsOnPerson(r) && <span style={{ color: WARN_TEXT }} data-testid="swarm-out-review-cleanup-soon"> · {t('swarmOut.review.cleanupSoon')}</span>}
      {r.parent_run && (
        <span className="block" data-testid="swarm-out-child-of"><ParentRun runId={r.parent_run} /> · {t('swarmOut.review.swarmRun.takenByLead')}</span>
      )}
    </div>
  );
}

/** "part of Swarm Run “<its title>”": the lead run's title once read, its id until then
 *  (or when it cannot be read). */
function ParentRun({ runId }: { runId: string }) {
  const { t } = useTranslation();
  const [title, setTitle] = useState<string | null>(null);
  useEffect(() => {
    let gone = false;
    swarmOutService.swarmRun(runId).then((v) => { if (!gone && v?.title) setTitle(v.title); }).catch(() => {});
    return () => { gone = true; };
  }, [runId]);
  return <span data-testid="swarm-out-child-of-run">{t('swarmOut.review.swarmRun.childOf', { run: title ?? runId })}</span>;
}

/** What had the focus when a view opened: itself, and its test id for when it is drawn anew. */
interface Opened { el: HTMLElement; id: string | undefined }
function openedBy(dialog: HTMLElement | null): Opened | undefined {
  const el = document.activeElement as HTMLElement | null;
  return el && dialog?.contains(el) && el !== dialog ? { el, id: el.dataset.testid } : undefined;
}
function again(dialog: HTMLElement, x: Opened): HTMLElement | null {
  const el = x.el.isConnected ? x.el : x.id ? dialog.querySelector<HTMLElement>(`[data-testid="${x.id}"]`) : null;
  return el && !el.closest('.hidden') ? el : null;
}

/** What the pop-up shows of one run: what was read of it, and what the person has open. */
function RunBody({ r, runs, asks, answered, attempts, now, fetchKey, dialogRef, stepBack, onKeeps, onRefetch, onReload, onDone, onMerged, onClose, onLeave }: {
  r: SwarmOutRun; runs: SwarmOutRun[]; asks: SwarmOutAsk[]; answered: SwarmOutAsk[]; attempts: DispatchPlanAttempt[]; now: number; fetchKey: number;
  dialogRef: React.RefObject<HTMLDivElement | null>; stepBack: React.RefObject<() => boolean>;
  onKeeps: (keeps: boolean) => void; onRefetch: () => void; onReload: () => void;
  onDone: (closed: boolean) => void; onMerged: (all: boolean) => void; onClose: () => void; onLeave: () => void;
}) {
  const { t } = useTranslation();
  const id = r.dispatch_id;
  const stage = stageOf(r);
  const [full, setFull] = useState<SwarmOutResult | null>(null);
  const [read, setRead] = useState<'no' | 'yes' | 'failed'>('no');
  const [hostAnswers, setHostAnswers] = useState<SwarmOutHostAnswer[]>([]);
  const [decisions, setDecisions] = useState<SwarmOutDecision[] | null>(null);
  const [reviews, setReviews] = useState<SwarmOutReviewState[]>([]);
  const endedAt = r.result?.ended_at ?? null;
  const readFor = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    let alive = true;
    // a second read keeps what is shown until it answers; when it cannot be read, what is
    // shown stays only while it is still the run's result, never as a later one
    setRead((s) => (s === 'failed' ? 'no' : s));
    swarmOutService.result(id).then((rec) => {
      if (!alive) return;
      setFull(rec.record?.result ?? null); setHostAnswers(rec.host_answers ?? []);
      setDecisions(Array.isArray(rec.decisions) ? rec.decisions : null);
      setReviews(Array.isArray(rec.reviews) ? rec.reviews : []); setRead('yes');
      readFor.current = endedAt;
    }).catch(() => {
      if (!alive) return;
      const same = readFor.current === endedAt;
      if (!same) setFull(null);
      setRead((s) => (s === 'yes' && same ? s : 'failed'));
    });
    return () => { alive = false; };
  }, [id, endedAt, fetchKey]);
  const owner = useRunOwner(id, !DONE_STAGES.includes(stage));
  const openRun = useOpenRun(r);

  // ── what the person has open ──
  const [mode, setMode] = useState<PanelMode>('list');
  const drafts = useDrafts(id);
  const [record, setRecord] = useState<RecordKey | null>(null);
  const [review, setReview] = useState(false);
  const [at, setAt] = useState<At | null>(null);
  // an answer half given in a wait card: kept like a half-written correction. One stable
  // callback per card, each saying whether it holds a pick
  const [askDirty, setAskDirty] = useState(false);
  const dirtyFor = useMemo(() => {
    const held = new Set<string>();
    const made = new Map<string, (d: boolean) => void>();
    return (key: string) => {
      let f = made.get(key);
      if (!f) {
        f = (d: boolean) => { if (d) held.add(key); else held.delete(key); setAskDirty(held.size > 0); };
        made.set(key, f);
      }
      return f;
    };
  }, []);
  const keeps = mode !== 'list' || askDirty;
  useEffect(() => { onKeeps(keeps); }, [keeps, onKeeps]);
  useEffect(() => () => onKeeps(false), [onKeeps]);
  stepBack.current = () => {
    if (mode !== 'list') setMode('list');
    else if (review) setReview(false);
    else if (record) setRecord(null);
    else if (!askDirty) return false;
    return true;
  };
  // focus follows the view: to the file or the record that opened, and back to what opened
  // it (or its like: the footer draws its buttons anew); a box takes it itself
  const from = useRef<{ box?: Opened; page?: Opened }>({});
  const mark = (level: 'box' | 'page') => { from.current[level] = openedBy(dialogRef.current); };
  const pick = (m: PanelMode) => { if (m !== 'list') mark('box'); setMode(m); };
  const was = useRef({ mode, page: '' });
  const page = review ? 'review' : record ?? '';
  useEffect(() => {
    const before = was.current;
    was.current = { mode, page };
    const dialog = dialogRef.current;
    if (!dialog || mode !== 'list' || (before.mode === mode && before.page === page)) return;
    const back = before.mode !== 'list' ? from.current.box : before.page && !page ? from.current.page : undefined;
    const to = back ? again(dialog, back)
      : review ? dialog.querySelector<HTMLElement>('[data-testid=swarm-out-review-page] [aria-current]')
        : page ? dialog.querySelector<HTMLElement>('[data-testid=swarm-out-review-record] [role=tab][aria-selected=true]') : null;
    if (to) to.focus();
    else if (!dialog.contains(document.activeElement) || document.activeElement?.closest('.hidden')) dialog.focus();
  }, [mode, page, review, dialogRef]);

  // a record opens at the top of the main column, wherever its link was
  const bodyRef = useRef<HTMLDivElement>(null);
  const mainRef = useRef<HTMLDivElement>(null);
  useEffect(() => { for (const el of [bodyRef.current, mainRef.current]) if (el) el.scrollTop = 0; }, [record]);

  const yours = waitsOnPerson(r);
  const waits = waitsOf(r, asks, answered);
  const open = waits.filter((w) => (w.phase ?? (w.refused ? 'refused' : 'waiting')) === 'waiting');
  const correction = useCorrection(r, t('swarmOut.live.submitFailed'));
  const accept = actionOf(r, 'accept');
  const canLand = accept?.variant === 'land';
  const back = useTakeBack({ id, repos: full?.work.repos ?? [], reviews, canLand, fallback: t('swarmOut.live.submitFailed'),
    onLanded: onMerged });
  const repos = useMemo(() => repoChanges(full, reviews, back.taken), [full, reviews, back.taken]);
  // the row's cost is the usage ledger's (backend core/swarm_out_results.spend_of), the
  // record's what the Hive last reported: one figure wherever the cost shows
  const row = r.result;
  const res = full && row?.cost_usd != null ? { ...full, cost_usd: row.cost_usd, cost_partial: row.cost_partial } : full ?? row ?? null;
  const records = recordsOf(t, r, res, decisions ? decisions.length : null);
  const shownRecord = record && records.some((x) => x.key === record) ? record : null;
  const state = runPopState(t, { r, owner, waits, asks, now });

  const waitsRef = useRef<HTMLDivElement>(null);
  const focusCard = () => {
    const go = () => {
      const target = waitsRef.current?.querySelector<HTMLElement>('button:not([disabled])');
      target?.scrollIntoView?.({ block: 'nearest' });
      target?.focus();
    };
    if (shownRecord) { setRecord(null); requestAnimationFrame(go); } else go();
  };
  // the file shown: the one picked while the result still has it, else the first to read
  const shownAt = at && repos.some((x) => x.url === at.url && [...x.care, ...x.code, ...x.tests].some((f) => f.path === at.path)) ? at : firstFile(repos);
  const openReview = (to?: At) => {
    mark('page');
    if (to) setAt(to);
    setRecord(null);
    setReview(true);
  };
  // "merged by hand" counts for the whole run: offered where nothing else is left to merge
  const byHand = (dir: string) => (back.left.every((x) => (x.dir ?? x.url) === dir) ? () => { setReview(false); setMode('manual'); } : undefined);
  const openRecord = (k: RecordKey) => { if (!record) mark('page'); setRecord(k); };
  const ownerId = owner === null ? null : owner?.session_id ?? r.owner_session ?? null;
  const zone = 'flex min-w-0 flex-col gap-[26px]';
  return (
    <>
      <RunStateBar state={state} stage={stage} correction={correction} kept={!!drafts.rerun?.trim()}>
        {state.opensOwner && <OwnerButton key={`${ownerId}:${owner?.hub ?? false}`} owner={owner} sessionId={ownerId} onLeave={onLeave} held={keeps} />}
      </RunStateBar>
      {review && <RunChanges repos={repos} back={back} at={shownAt} onPick={setAt} canLand={canLand} onByHand={byHand} read={read} onRetry={onRefetch} />}
      <div ref={bodyRef} className={review ? 'hidden' : 'mt-1 min-h-0 flex-1 overflow-auto min-[860px]:grid min-[860px]:grid-cols-[minmax(0,1fr)_256px] min-[860px]:grid-rows-[minmax(0,1fr)] min-[860px]:overflow-hidden'}
        data-testid="swarm-out-review-body">
        <div ref={mainRef} className="min-h-0 min-w-0 px-6 pb-7 pt-5 min-[860px]:overflow-auto" data-testid="swarm-out-review-main">
          {shownRecord && <RunRecord r={r} res={res} keys={records.map((x) => x.key)} value={shownRecord} onChange={setRecord} onBack={() => setRecord(null)}
            answers={hostAnswers} decisions={decisions} now={now} />}
          {/* kept while a record is open: an answer half given stays */}
          <div className={shownRecord ? 'hidden' : zone} data-testid="swarm-out-review-deliverable">
            {waits.length > 0 && (
              <div ref={waitsRef} className="-my-2 flex flex-col gap-2" data-testid="swarm-out-review-waits">
                {waits.map((w) => (
                  <SwarmOutWaitCard key={`${w.hive_id}/${w.request_id}`} wait={w} onAnswered={onReload} quiet={!yours || w !== open[0]} mine={yours} held={keeps}
                    onDirty={dirtyFor(`${w.hive_id}/${w.request_id}`)} onOpenSession={openRun ? () => { onClose(); openRun(); } : undefined} />
                ))}
              </div>
            )}
            {r.funnel?.ask?.state === 'open' && <AskPersonCard ask={r.funnel.ask} />}
            <RunResult r={r} full={full} fullRead={read === 'yes'} fullFailed={read === 'failed'} decisions={decisions} repos={repos} held={keeps}
              onRetry={onRefetch} onReview={openReview} />
          </div>
        </div>
        <div className={`${zone} border-t border-[var(--color-border)] px-6 pb-6 pt-5 min-[860px]:overflow-auto min-[860px]:border-l min-[860px]:border-t-0 min-[860px]:pl-5`} data-testid="swarm-out-review-side">
          <RunSide r={r} res={res} runs={runs} color={POP_TONE[state.tone]} owner={owner} decisions={decisions} attempts={attempts}
            records={records} open={shownRecord} onOpen={openRecord} asks={asks} now={now} />
        </div>
      </div>
      <RunActions r={r} yours={yours} cardAsks={yours && open.length > 0} hasCard={waits.length > 0} held={askDirty} owner={owner} correction={correction} back={back} canLand={canLand} endedAt={full?.ended_at ?? null}
        review={review} mode={mode} setMode={pick} drafts={drafts} onReview={() => openReview()} onBack={() => setReview(false)}
        onFocusCard={focusCard} onDone={onDone} onMerged={() => onMerged(true)} onLeave={onClose} scope={dialogRef} />
    </>
  );
}
