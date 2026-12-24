/**
 * What an internal id in a reply stands for (backend core/ref_names, POST
 * /swarm-out/names): the title of a dispatch, a plan, a pipeline run or a commit.
 *
 * `lookupRefName` is one id's read: the ids asked for within BATCH_MS go out as one
 * request, at most MAX_IDS each (the route's limit). Null: the backend does not know the
 * id. A failed request rejects every id in it, and no other. The requests of a long reply go
 * one after another, so a reply never holds more than one of the daemon's file threads (a
 * commit pointed at has its own turn: it does not wait behind them). Caching is the caller's
 * (react-query, keyed by id).
 *
 * @exports lookupRefName, lookupCommit, RefNameInfo, MAX_IDS, BATCH_MS
 */
import api from './api';

export const MAX_IDS = 50;
export const BATCH_MS = 40;
/** a request that gets no answer ends, so the next one can go */
const TIMEOUT_MS = 15_000;

export interface RefNameInfo {
  kind: 'dispatch' | 'plan' | 'run' | 'commit';
  title: string;
  /** a dispatch's stage (core/swarm_out_settle) or a pipeline run's status */
  state?: string;
  /** why a closed dispatch is closed */
  why?: string;
  /** the dispatch an id names: itself, or the one that carries the `source_ref` */
  dispatchId?: string;
  /** the session that answers for a plan */
  owner?: string;
  /** a pipeline run the Pipelines list shows */
  listed?: boolean;
  /** a commit's repository */
  repo?: string;
}

const KINDS: readonly string[] = ['dispatch', 'plan', 'run', 'commit'];
const text = (v: unknown): string | undefined => (typeof v === 'string' && v ? v : undefined);

/** One answer, or null for a kind this build does not know or one without a title. */
function toInfo(raw: unknown): RefNameInfo | null {
  if (typeof raw !== 'object' || raw === null) return null;
  const r = raw as Record<string, unknown>;
  const title = text(r.title);
  if (!title || typeof r.kind !== 'string' || !KINDS.includes(r.kind)) return null;
  return {
    kind: r.kind as RefNameInfo['kind'], title, state: text(r.state), why: text(r.why),
    dispatchId: text(r.dispatch_id), owner: text(r.owner), listed: r.listed === true, repo: text(r.repo),
  };
}

interface Waiting { id: string; resolve: (v: RefNameInfo | null) => void; reject: (e: unknown) => void }

/** One queue: what was asked within BATCH_MS goes out together, the rest after it. */
function lane() {
  let waiting: Waiting[] = [];
  let busy = false;
  const send = async () => {
    await new Promise((r) => setTimeout(r, BATCH_MS));
    while (waiting.length) {
      const ids = new Set([...new Set(waiting.map((w) => w.id))].slice(0, MAX_IDS));
      const mine = waiting.filter((w) => ids.has(w.id));
      waiting = waiting.filter((w) => !ids.has(w.id));
      try {
        const { data } = await api.post('/swarm-out/names', { ids: [...ids] }, { timeout: TIMEOUT_MS });
        const names = new Map(Object.entries((data?.names ?? {}) as Record<string, unknown>));
        mine.forEach((w) => w.resolve(toInfo(names.get(w.id))));
      } catch (e) {
        mine.forEach((w) => w.reject(e));
      }
    }
    busy = false;
  };
  return (id: string) => new Promise<RefNameInfo | null>((resolve, reject) => {
    waiting.push({ id, resolve, reject });
    if (!busy) { busy = true; void send(); }
  });
}

/** What the record *id* names. */
export const lookupRefName = lane();
/** What the commit *hash* is (the backend asks git, so it is asked for one at a time, when
 *  the person points at it). */
export const lookupCommit = lane();
