/**
 * The ship loop's routes (design docs/design/2026-12-01-ship-loop.md §5): the person's
 * grant per bound repository, the CI reader command, a held push-rules change, and where
 * each landing stands after DELIVER.
 *
 *   GET  /ship/status?repo=<path>         the grant, the last SHIP pass, the unshipped landings
 *                                         (part E4 adds ci_command and scanners)
 *   PUT  /ship/grant {repo, ship}         the person only
 *   PUT  /ship/ci-command {repo, command} the person only (part E4)
 *   POST /ship/confirm-settings {repo, landing}  the person only
 *   GET  /swarm-out/ship/status[?repo=]   every bound repository's ledger, open reds and the
 *                                         pushed shas waiting on CI
 *
 * Both reads answer only the person or an agent session, so they carry the person's caller
 * key (``callerKeyOnRead``, services/callerKey.ts). They are read when a card opens, never
 * polled. The three writes are the person's decisions: call them only from a click.
 *
 * ``repo`` is any checkout of a bound repository; the routes answer with the bound one.
 */
import api from './api';

export type ShipGrant = 'auto' | 'off';
/** a landing's state in the ledger (backend core/ship_ledger.STATES) */
export type LandingState = 'landed' | 'pushed' | 'shipped' | 'red' | 'infra' | 'held';

export interface LandingOwner {
  /** session | dispatch | run | outside */
  kind: string | null;
  /** the session key, the dispatch id or the run id; null for outside */
  id: string | null;
  session: string | null;
}

/** The last SHIP pass over the branch (backend ship_engine._base); null before the first. */
export interface ShipPass {
  /** unix seconds */
  at: number;
  /** off, nothing, up_to_date, pushed, held, settling, ship_change, red, scan_failed,
   *  push_failed, diverged, fetch_failed, no_remote_branch, no_branch, settings_invalid */
  outcome: string | null;
  pushed: string | null;
  why: string | null;
}

export interface UnshippedLanding {
  id: string;
  owner: LandingOwner | null;
  state: LandingState | string | null;
  /** while held: the reason, and who holds it (owner, scan, ship_change) */
  hold: { why?: string | null; by?: string | null; at?: number | null } | null;
  at: number | null;
  /** the branch's sha after this landing */
  new: string | null;
  commits: number;
}

export interface ShipStatus {
  repo: string;
  branch: string;
  ship: ShipGrant;
  last_pass: ShipPass | null;
  unshipped: UnshippedLanding[];
  /** part E4: the stored CI reader command (null: GitHub Actions); absent on an older daemon */
  ci_command?: string | null;
  /** part E4: whether the scan programs SHIP needs can run here; absent on an older daemon */
  scanners?: { ok: boolean; missing: string[] };
}

export interface CiLanding {
  id: string;
  state: LandingState | string | null;
  owner: LandingOwner | null;
  commits: number;
  first: string;
  last: string;
  on_remote: boolean;
}

export interface CiRepo {
  repo: string;
  branch: string;
  /** the ledger's name: the origin as a slug plus 8 hex */
  key: string;
  /** origin/<branch>'s sha here; null when no remote branch is known */
  remote: string | null;
  /** the landings not shipped yet, newest first (at most 30) */
  landings: CiLanding[];
  /** how many of the branch's landings are in each state, shipped ones included */
  counts?: Record<string, number>;
  /** the pushed shas whose CI has not concluded */
  pending: { sha: string }[];
}

export interface CiStatus {
  repos: CiRepo[];
}

function asStatus(d: Record<string, unknown>): ShipStatus {
  const sc = d.scanners as { ok?: unknown; missing?: unknown } | undefined;
  return {
    repo: String(d.repo ?? ''),
    branch: String(d.branch ?? ''),
    ship: d.ship === 'auto' ? 'auto' : 'off',
    last_pass: (d.last_pass as ShipPass | null) ?? null,
    unshipped: Array.isArray(d.unshipped) ? (d.unshipped as UnshippedLanding[]) : [],
    ...('ci_command' in d ? { ci_command: typeof d.ci_command === 'string' ? d.ci_command : null } : {}),
    ...(sc && typeof sc === 'object' && typeof sc.ok === 'boolean'
      ? { scanners: { ok: sc.ok, missing: Array.isArray(sc.missing) ? sc.missing.map(String) : [] } } : {}),
  };
}

export const shipService = {
  /** GET /ship/status for one bound repository (404: not bound to a Brain). */
  async status(repo: string): Promise<ShipStatus> {
    const { data } = await api.get<Record<string, unknown>>('/ship/status', { params: { repo }, callerKeyOnRead: true });
    return asStatus(data ?? {});
  },

  /** GET /swarm-out/ship/status: every bound repository, or one. */
  async ciStatus(repo?: string): Promise<CiStatus> {
    const { data } = await api.get<{ repos?: CiRepo[] }>('/swarm-out/ship/status',
      { params: repo ? { repo } : undefined, callerKeyOnRead: true });
    return { repos: Array.isArray(data?.repos) ? data.repos.map((r) => ({
      ...r, landings: Array.isArray(r.landings) ? r.landings : [], pending: Array.isArray(r.pending) ? r.pending : [],
    })) : [] };
  },

  /** The person's grant (a click only). */
  async setGrant(repo: string, ship: ShipGrant): Promise<ShipGrant> {
    const { data } = await api.put<{ ship?: string }>('/ship/grant', { repo, ship });
    return data?.ship === 'auto' ? 'auto' : 'off';
  },

  /** The person's CI reader command, null for GitHub Actions (a click only; part E4). */
  async setCiCommand(repo: string, command: string | null): Promise<void> {
    await api.put('/ship/ci-command', { repo, command });
  },

  /** The person confirms the push rules a held landing brings (a click only). */
  async confirmSettings(repo: string, landing: string): Promise<void> {
    await api.post('/ship/confirm-settings', { repo, landing });
  },
};
