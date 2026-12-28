/**
 * RunBody — one Hive run, whatever frame it is shown in: the pop-up (../RunOverlay) or its page
 * (./RunPage). It reads the run's result and holds what the person has open: a command taking
 * words, an answer half given, a record, the changes. First one card: who has the run, what it
 * asks of the person and every command that applies (../RunStateBar, ../RunActions). Then what
 * came of it (../RunResult) and every try (./RunTries); at the side how it went (../RunSide). A
 * record (../RunRecord) takes the place of the result, the changes (../RunChanges) that of all
 * but the card. A running run says what it was asked before its steps, an ended one at the side.
 *
 * What was typed and not sent is there the next time the run is shown (../runDrafts).
 *
 * The frames differ in this only: a pop-up covers what opens beneath it, so while words or an
 * answer are half given nothing in it opens a file or a session; the page is beside them, so
 * there everything opens at any time.
 *
 * @exports RunBody
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService, type DispatchPlanAttempt, type SwarmOutAsk, type SwarmOutDecision, type SwarmOutHostAnswer, type SwarmOutOpenRun, type SwarmOutResult, type SwarmOutReviewState, type SwarmOutRun } from '../../../services/swarmOut';
import { firstFile, repoChanges } from '../changedFiles';
import { AskPersonCard } from '../funnel';
import { useOpenRun } from '../openSession';
import { RunActions, type PanelMode } from '../RunActions';
import { RunChanges, type At } from '../RunChanges';
import { useDrafts } from '../runDrafts';
import { RunRecord, recordsOf, type RecordKey } from '../RunRecord';
import { RunResult, RunTask } from '../RunResult';
import { actionOf, DONE_STAGES, stageOf, waitsOf, waitsOnPerson } from '../runReview';
import { RunSide } from '../RunSide';
import { runPopState } from '../runState';
import { canOpenOwner, OwnerButton, RunStateBar, turnHue } from '../RunStateBar';
import { SwarmOutWaitCard } from '../SwarmOutWaitCard';
import { useCorrection } from '../useCorrection';
import { useRunOwner } from '../useRunOwner';
import { useTakeBack } from '../useTakeBack';
import { RunTries } from './RunTries';
import type { RunFrame } from './useRunFrame';
import { isWholeAsk, isWholeResult } from './useWholeRun';

/** What had the focus when a view opened: itself, and its test id for when it is drawn anew. */
interface Opened { el: HTMLElement; id: string | undefined }
function openedBy(root: HTMLElement | null): Opened | undefined {
  const el = document.activeElement as HTMLElement | null;
  return el && root?.contains(el) && el !== root ? { el, id: el.dataset.testid } : undefined;
}
function again(root: HTMLElement, x: Opened): HTMLElement | null {
  const el = x.el.isConnected ? x.el : x.id ? root.querySelector<HTMLElement>(`[data-testid="${x.id}"]`) : null;
  // one that is off for now (the command it gave is on its way) cannot take the focus
  return el && !el.closest('.hidden') && !(el as HTMLButtonElement).disabled ? el : null;
}

export function RunBody({ page = false, frame, rootRef, r, runs, asks, answered, attempts, now, watch = true, onReload, onClose, onLeave, onUnsent, onReview }: {
  /** drawn as its page */
  page?: boolean;
  frame: RunFrame;
  /** the frame's own element: focus stays in it, keys pressed in it are the run's */
  rootRef: React.RefObject<HTMLDivElement | null>;
  r: SwarmOutOpenRun; runs: SwarmOutRun[]; asks: SwarmOutAsk[]; answered: SwarmOutAsk[]; attempts: DispatchPlanAttempt[]; now: number;
  /** it is on screen: who answers for the run is read again and again */
  watch?: boolean;
  onReload: () => void;
  /** the pop-up steps aside for a session opened from it */
  onClose: () => void;
  /** ... and its host too */
  onLeave: () => void;
  /** whether it holds words not sent or an answer half given */
  onUnsent?: (unsent: boolean) => void;
  /** the changes take the place of the rest, or give it back */
  onReview?: (on: boolean) => void;
}) {
  const { t } = useTranslation();
  const { setKeeps: onKeeps, stepBack, fetchKey, refetch: onRefetch, onMerged } = frame;
  // what settled the run was sent with its words: nothing is left behind by moving on
  const onDone = (closed: boolean) => { if (closed) onUnsent?.(false); frame.onDone(closed); };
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
  const owner = useRunOwner(id, watch && !DONE_STAGES.includes(stage));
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
  const unsent = askDirty || (mode !== 'list' && !!drafts[mode]?.trim());
  useEffect(() => { onUnsent?.(unsent); }, [unsent, onUnsent]);
  useEffect(() => () => onUnsent?.(false), [onUnsent]);
  // in the same commit: the frame keeps its scroll before the shorter page moves it
  useLayoutEffect(() => { onReview?.(review); }, [review, onReview]);
  useLayoutEffect(() => () => onReview?.(false), [onReview]);
  /** nothing opens over what is half given: the page is beside it, so there all of it does */
  const locked = !page && keeps;
  stepBack.current = () => {
    if (mode !== 'list') setMode('list');
    else if (review) setReview(false);
    else if (record) setRecord(null);
    // a pop-up says nothing to Escape over a half given answer; leaving the page asks
    else if (page || !askDirty) return false;
    return true;
  };
  // focus follows the view: to the file or the record that opened, and back to what opened
  // it (or its like: the commands are drawn anew); a box takes it itself
  const from = useRef<{ box?: Opened; page?: Opened }>({});
  const mark = (level: 'box' | 'page') => { from.current[level] = openedBy(rootRef.current); };
  // a box opens in the card, wherever the run was read: cancelled, that place comes back; its
  // words sent, the card stays in view: it says what became of them
  const mainRef = useRef<HTMLDivElement>(null);
  const place = useRef<{ el: Element; top: number } | null>(null);
  const pick = (m: PanelMode, sent = false) => {
    const el = mainRef.current?.closest('.rp-scroll');
    if (m !== 'list') { mark('box'); place.current = el ? { el, top: el.scrollTop } : null; } else if (sent) place.current = null;
    setMode(m);
  };
  const view = review ? 'review' : record ?? '';
  const was = useRef({ mode, view: '' });
  useEffect(() => {
    const before = was.current;
    was.current = { mode, view };
    const root = rootRef.current;
    if (!root || mode !== 'list' || (before.mode === mode && before.view === view)) return;
    const back = before.mode !== 'list' ? from.current.box : before.view && !view ? from.current.page : undefined;
    const to = back ? again(root, back)
      : review ? root.querySelector<HTMLElement>('[data-testid=swarm-out-review-page] [aria-current]')
        : view ? root.querySelector<HTMLElement>('[data-testid=swarm-out-review-record] [role=tab][aria-selected=true]') : null;
    if (to) to.focus({ preventScroll: before.mode !== 'list' });
    else if (!root.contains(document.activeElement) || document.activeElement?.closest('.hidden')) root.focus({ preventScroll: true });
    if (before.mode !== 'list' && place.current) place.current.el.scrollTop = place.current.top;
  }, [mode, view, review, rootRef]);

  // a record opens at the top of the main column, wherever its link was
  useEffect(() => { if (record) mainRef.current?.scrollIntoView?.({ block: 'start' }); }, [record]);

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
  const res = full && row?.cost_usd != null ? { ...full, cost_usd: row.cost_usd, cost_partial: row.cost_partial === true }
    : full ?? (isWholeResult(row) ? row : null);
  const records = recordsOf(t, r, res, decisions ? decisions.length : null);
  const shownRecord = record && records.some((x) => x.key === record) ? record : null;
  const state = runPopState(t, { r, owner, waits, asks, now });

  const waitsRef = useRef<HTMLDivElement>(null);
  const focusCard = () => {
    const target = waitsRef.current?.querySelector<HTMLElement>('[data-first-focus]:not([disabled])') ?? waitsRef.current?.querySelector<HTMLElement>('button:not([disabled])');
    target?.scrollIntoView?.({ block: 'nearest' });
    target?.focus();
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
  // what it asks is in the whole run, not in the list's row
  const ask = r.funnel?.ask?.state === 'open' && isWholeAsk(r.funnel.ask) ? r.funnel.ask : null;
  const askUnread = r.funnel?.ask?.state === 'open' && !ask;
  const asked = waits.length > 0 || !!ask || askUnread;
  const going = stage === 'running' || stage === 'needs_answer';
  return (
    <>
      <RunStateBar state={state} stage={stage} correction={correction} kept={!!drafts.rerun?.trim()} foot={(
        <RunActions r={r} page={page} yours={yours} cardAsks={yours && open.length > 0} hasCard={waits.length > 0} held={!page && askDirty} owner={owner} correction={correction} back={back} canLand={canLand} endedAt={full?.ended_at ?? null}
          review={review} mode={mode} setMode={pick} drafts={drafts} onReview={() => openReview()} onBack={() => setReview(false)}
          lead={state.opensOwner && canOpenOwner(owner, ownerId) && <OwnerButton key={`${ownerId}:${owner?.hub ?? false}`} owner={owner} sessionId={ownerId} onLeave={onLeave} held={locked} />}
          onFocusCard={focusCard} onDone={onDone} onMerged={() => onMerged(true)} onLeave={onClose} scope={rootRef} />
      )}>
        {/* kept while the changes are shown: an answer half given stays */}
        {asked && (
          <div className={review ? 'hidden' : 'rp-asked'}>
            {waits.length > 0 && (
              <div ref={waitsRef} data-testid="swarm-out-review-waits">
                {waits.map((w) => (
                  <SwarmOutWaitCard key={`${w.hive_id}/${w.request_id}`} wait={w} onAnswered={onReload} quiet={!yours || w !== open[0]} mine={yours} held={locked}
                    onDirty={dirtyFor(`${w.hive_id}/${w.request_id}`)} onOpenSession={openRun ? () => { onClose(); openRun(); } : undefined} />
                ))}
              </div>
            )}
            {ask && <AskPersonCard ask={ask} />}
            {askUnread && <p className="text-body text-[var(--color-text-muted)]" role="status" data-testid="swarm-out-ask-unread">{t('swarmOut.funnel.ask.unread')}</p>}
          </div>
        )}
      </RunStateBar>
      {review && <RunChanges repos={repos} back={back} at={shownAt} onPick={setAt} canLand={canLand} onByHand={byHand} read={read} onRetry={onRefetch} />}
      <div className={review ? 'hidden' : 'rp-body'} data-testid="swarm-out-review-body">
        <div ref={mainRef} className="rp-main" data-testid="swarm-out-review-main">
          {shownRecord && <RunRecord r={r} res={res} keys={records.map((x) => x.key)} value={shownRecord} onChange={setRecord} onBack={() => setRecord(null)}
            answers={hostAnswers} decisions={decisions} now={now} />}
          <div className={shownRecord ? 'hidden' : 'rp-zone'} data-testid="swarm-out-review-deliverable">
            {going && <RunTask r={r} card />}
            <RunResult r={r} full={full} fullRead={read === 'yes'} fullFailed={read === 'failed'} decisions={decisions} repos={repos} held={locked}
              onRetry={onRefetch} onReview={openReview} />
            <RunTries r={r} attempts={attempts} decisions={decisions} runs={runs} now={now} />
          </div>
        </div>
        <div className="rp-zone rp-side" data-testid="swarm-out-review-side">
          <RunSide r={r} res={res} hue={turnHue(state, stage)} owner={owner} decisions={decisions} task={!going && <RunTask r={r} />}
            records={records} open={shownRecord} onOpen={openRecord} asks={asks} now={now} />
        </div>
      </div>
    </>
  );
}
