/**
 * The one poll of /api/swarm-out/runs (and of /api/swarm-out/fleet) that every reader
 * of the dispatched runs shares (design "the runs this session dispatched, visible in
 * the dispatching tab" r2 §3): the Swarm Out panel (live.useRuns / useFleet: RunBoard,
 * the Brain page's HowItRuns), the nav's key
 * (useSwarmOutActivity), the dispatch and Swarm Run cards in a chat (DispatchCard),
 * each chat tab's runs mark and the Canvas's Runs tab. A new reader adds no request.
 *
 * One more kind of store, one per plan id (``usePlanView``): a plan card in a chat reads
 * its plan by id (GET /swarm-out/plans?plan=), every PLANS_POLL_MS while one of its
 * packages is out and not ended, once otherwise (design
 * docs/design/2026-11-30-plan-dag-in-chat.md §4.2); a plan not read yet is tried again
 * at that pace up to FIRST_READ_TRIES reads in all, failed or unanswered by the next
 * tick (a daemon without ``?plan=``, a deleted plan, a daemon that hangs). A card that mounts when no card of that plan is mounted
 * starts FIRST_READ_TRIES reads again; one that mounts next to another reads once, when
 * the last read is older than FRESH_MS.
 *
 * Each store polls while anything subscribes, every POLL_MS (a plan's PLANS_POLL_MS):
 *  - the first subscriber starts it with a load; a later one loads again only when the
 *    last load is older than FRESH_MS and none is in flight (a panel opened late is
 *    fresh, two readers mounted together make one request);
 *  - every tick asks again, unless an earlier request is still under way and not older than
 *    UNDER_WAY_MS (one that never answers must not stop the poll for every reader, and slow
 *    answers must not each be too late for the next); the newest answer wins;
 *  - ``reload`` asks again now (after a command): its answer wins over an older one
 *    still in flight;
 *  - a failed poll keeps the last answer (an unreachable daemon is not "nothing") and
 *    says so (``failed``);
 *  - when the last subscriber leaves, the poll stops; its last answer stays, so a reader
 *    that comes back (the Swarm Out tab opened again) shows it at once instead of an
 *    empty header and a list that jumps, while its first subscribe asks again.
 *
 * No i18n and nothing about how a run is worded: a chat message (DispatchCard) and a
 * tab label load this module without the panel's locale-bound modules.
 *
 * Exports: useSharedRuns, useRunsSelector, subscribeRuns, readRuns, useSharedFleet, usePlanView, reloadPlan, sharedPoll,
 * planStillMoving, reloadRuns, reloadFleet, answersFor, sessionScope, POLL_MS,
 * PLANS_POLL_MS, FRESH_MS, _resetSharedPolls.
 */
import { useSyncExternalStore } from 'react';
import { BACKGROUND_TIMEOUT_MS, WAIT_MAX_MS } from '../../services/reads';
import { swarmOutService, type DispatchPlanView, type SwarmOutFleet, type SwarmOutRun, type SwarmOutRuns } from '../../services/swarmOut';

export const POLL_MS = 30_000;
/** how often a plan with a package out is read again (a plan changes when one of its runs does) */
export const PLANS_POLL_MS = 15_000;
/** A subscriber arriving later than this after the last load asks again. */
export const FRESH_MS = 5_000;
/** reads of a store that never answered, before it waits for the next subscriber */
export const FIRST_READ_TRIES = 3;

export interface Shared<T> {
  data: T | null;
  /** the last poll failed (``data`` is the answer before it) */
  failed: boolean;
  /** when ``data`` was asked for (local time): it says nothing of what began later */
  askedAt?: number;
}

export interface Store<T> {
  subscribe: (l: () => void) => () => void;
  get: () => Shared<T>;
  reload: () => void;
  reset: () => void;
  /** nothing subscribes */
  idle: () => boolean;
}

/** A background read waits this long at most, then is answered or given up (services/reads). */
const UNDER_WAY_MS = WAIT_MAX_MS + BACKGROUND_TIMEOUT_MS;

const EMPTY: Shared<never> = { data: null, failed: false };

/** One shared store (see the header): *fetch* every *intervalMs* while anything
 *  subscribes and *keepPolling* (given the last answer) holds. A store whose
 *  *keepPolling* is false without an answer (a plan's) also polls until a first answer
 *  comes, FIRST_READ_TRIES reads in all, a read failed or still unanswered at the next
 *  tick (counted again from a first subscriber); the
 *  runs and fleet stores always poll. When it does not poll, a later subscriber reads
 *  once when the last read is older than FRESH_MS. */
export function sharedPoll<T>(fetch: () => Promise<T>, intervalMs: number = POLL_MS,
  keepPolling: (d: T | null) => boolean = () => true): Store<T> {
  let state: Shared<T> = EMPTY;
  let timer: number | null = null;
  let inflight = false;
  let lastAt = 0;
  let seq = 0;
  let misses = 0;           // failed reads since the last answer
  const listeners = new Set<() => void>();
  const emit = () => listeners.forEach((l) => l());
  const stop = () => { if (timer != null) window.clearInterval(timer); timer = null; };
  // a tick: a read still unanswered with no answer ever is a miss too (a daemon that
  // hangs counts like one that fails)
  const tick = () => {
    if (inflight && state.data === null) {
      misses += 1;
      pace();
      if (timer == null) return;
    }
    // one still under way is given its time (services/reads ends it): asked again each tick,
    // answers that take longer than a tick would each come too late for the next
    if (inflight && keepPolling(state.data) && Date.now() - lastAt < UNDER_WAY_MS) return;
    load(true);
  };
  const pace = () => {
    if (listeners.size > 0 && ((state.data === null && misses < FIRST_READ_TRIES) || keepPolling(state.data))) {
      if (timer == null) timer = window.setInterval(tick, intervalMs);
    } else {
      stop();
    }
  };

  const load = (force: boolean) => {
    if (inflight && !force) return;
    const mine = ++seq;   // an older answer arriving late never overwrites a newer one
    inflight = true;
    lastAt = Date.now();
    const askedAt = lastAt;
    fetch().then((d) => {
      if (mine !== seq) return;
      state = { data: d, failed: false, askedAt };
      misses = 0;
      pace();
      emit();
    }, () => {
      if (mine !== seq) return;
      misses += 1;
      pace();
      if (!state.failed) { state = { ...state, failed: true }; emit(); }
    }).finally(() => { if (mine === seq) inflight = false; });
  };

  return {
    subscribe(l) {
      listeners.add(l);
      if (listeners.size === 1) {
        misses = 0;
        load(true);
        pace();
      } else if (!inflight && Date.now() - lastAt > FRESH_MS) {
        load(false);
      }
      return () => {
        listeners.delete(l);
        if (listeners.size === 0) {
          stop();
          seq += 1;          // an answer still in flight is for nobody
          inflight = false;
        }
      };
    },
    get: () => state,
    reload: () => { if (listeners.size > 0) load(true); },
    reset: () => { seq += 1; inflight = false; lastAt = 0; misses = 0; state = EMPTY; },
    idle: () => listeners.size === 0,
  };
}

const runsStore = sharedPoll<SwarmOutRuns>(() => swarmOutService.runs());
const fleetStore = sharedPoll<SwarmOutFleet>(() => swarmOutService.fleet());

const noSubscribe = () => () => {};

/** The shared runs answer. ``enabled`` false: read whatever is there without keeping
 *  the poll going (a hidden panel). */
export function useSharedRuns(enabled = true): Shared<SwarmOutRuns> {
  return useSyncExternalStore(enabled ? runsStore.subscribe : noSubscribe, runsStore.get);
}

/** One value read from the shared runs answer, re-rendering only when it changes:
 *  ``select`` returns a primitive (a count, a joined key), so a poll that brings the
 *  same answer re-renders nothing (a tab label, the Canvas header). */
export function useRunsSelector<T extends string | number | boolean | null>(
  select: (d: SwarmOutRuns | null) => T, enabled = true,
): T {
  return useSyncExternalStore(enabled ? runsStore.subscribe : noSubscribe, () => select(runsStore.get().data));
}

/** The shared fleet answer (the Swarm Out panel's pills, a run's "where" tag). */
export function useSharedFleet(enabled = true): Shared<SwarmOutFleet> {
  return useSyncExternalStore(enabled ? fleetStore.subscribe : noSubscribe, fleetStore.get);
}

/** The shared runs poll for a reader that subscribes to several stores at once
 *  (pages/chat/useTaskStates). */
export const subscribeRuns = runsStore.subscribe;
export const readRuns = runsStore.get;

/** Ask the shared runs poll again now (after a command on a run). */
export function reloadRuns(): void {
  runsStore.reload();
}

export function reloadFleet(): void {
  fleetStore.reload();
}

/** Whether a plan still moves: one of its packages is out and not ended (``sent``). A
 *  plan with a closed package is never done, so "not done" would poll it for ever; one
 *  that moves again (the agent dispatches more) draws a new card, whose mount reads the
 *  plan again for every card of it. */
export function planStillMoving(v: DispatchPlanView | null): boolean {
  return !!v && v.packages.some((p) => p.state === 'sent');
}

const planStores = new Map<string, Store<DispatchPlanView | null>>();
/** plan stores kept: past this, the ones nothing subscribes to are let go */
const PLAN_STORES_MAX = 64;

function planStore(planId: string): Store<DispatchPlanView | null> {
  let s = planStores.get(planId);
  if (!s) {
    if (planStores.size >= PLAN_STORES_MAX) {
      for (const [id, st] of planStores) if (st.idle()) planStores.delete(id);
    }
    s = sharedPoll<DispatchPlanView | null>(
      // no such plan reads as a failure: the card says it cannot draw it, never a blank
      () => swarmOutService.plans({ plan: planId }).then((ps) => {
        const v = ps.find((p) => p.plan === planId);
        if (!v) throw new Error('no such plan');
        return v;
      }),
      PLANS_POLL_MS, planStillMoving);
    planStores.set(planId, s);
  }
  return s;
}

/** One plan by its id (a plan card): every card of the same plan, in any tab, shares one
 *  request. ``data`` null with ``failed``: it cannot be read (no such plan, an older
 *  daemon without ``?plan=``, an error); null without: not read yet. */
export function usePlanView(planId: string | null): Shared<DispatchPlanView | null> {
  const store = planId ? planStore(planId) : null;
  return useSyncExternalStore(store ? store.subscribe : noSubscribe, store ? store.get : getEmpty);
}

const getEmpty = (): Shared<never> => EMPTY;

/** Read a plan again now (a card whose own call sent a package the last answer does not
 *  show as sent): its answer wins over an older one still in flight. */
export function reloadPlan(planId: string): void {
  planStores.get(planId)?.reload();
}

/** Test hook: forget every answer (a subscriber still there polls on). */
export function _resetSharedPolls(): void {
  runsStore.reset();
  fleetStore.reset();
  planStores.forEach((s) => s.reset());
  planStores.clear();
}

/** Whether the chat session *sessionId* answers for *r* now: its ``owner_session`` (the
 *  backend's owner_of, which follows an adoption or a hand-over), or on an older backend
 *  that sends no such field, its ``dispatched_from``. Both are app session ids, which
 *  self-healing never changes. An empty session id answers for nothing. */
export function answersFor(r: SwarmOutRun, sessionId: string | null | undefined): boolean {
  if (!sessionId) return false;
  return (r.owner_session === undefined ? r.dispatched_from : r.owner_session) === sessionId;
}

/** The part of the runs answer one chat session answers for now: its runs
 *  (``answersFor``), the asks and answered asks of those runs' Hive sessions; no error
 *  lines and no asks of any other session. An empty session id has none. */
export function sessionScope(d: SwarmOutRuns | null, sessionId: string | null | undefined): SwarmOutRuns | null {
  if (!d) return null;
  if (!sessionId) return { ...d, runs: [], asks: [], answered: [], errors: [] };
  const runs = d.runs.filter((r) => answersFor(r, sessionId));
  const own = new Set(runs.filter((r) => r.session_id).map((r) => `${r.hive_id}/${r.session_id}`));
  const mine = (a: { hive_id: string; session_id: string | null }) => own.has(`${a.hive_id}/${a.session_id}`);
  return { ...d, runs, asks: d.asks.filter(mine), answered: (d.answered ?? []).filter(mine), errors: [] };
}
