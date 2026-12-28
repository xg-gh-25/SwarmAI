/**
 * The ship loop's routes (design docs/design/2026-12-01-ship-loop.md §5): the person's
 * grant per bound repository, the CI reader command, and where each landing stands after
 * DELIVER.
 *
 *   GET  /ship/status?repo=<path>         the grant, the last SHIP pass, the unshipped landings
 *                                         (part E4 adds ci_command and scanners)
 *   PUT  /ship/grant {repo, ship, url}    the person only; url (the ship_url shown) is
 *                                         required for auto (409 without it)
 *   PUT  /ship/ci-command {repo, command} the person only (part E4)
 *   PUT  /ship/delivery {repo, method: 'default'}
 *                                         the person only: clears their own delivery setting
 *                                         (the internal toolkit's delivery applies again); the
 *                                         route's push/command forms have no editor here
 *   GET  /swarm-out/ship/status[?repo=]   every bound repository's ledger, open reds and the
 *                                         pushed shas waiting on CI
 *
 * Both reads answer only the person or an agent session, so they carry the person's caller
 * key (``callerKeyOnRead``, services/callerKey.ts). They are read when a card opens, never
 * polled. The writes are the person's: call them only from a click, each from its one
 * editor. The grant is set in the settings page Who may do what (components/settings/
 * ShipGrants.tsx), the CI reader command and clearing the delivery on the
 * repository's ship line (components/ship/RepoShip.tsx): they are configuration, not one
 * of the decisions that tab lists.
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
  /** off, nothing, up_to_date, pushed, held, settling, red, scan_failed, push_failed,
   *  diverged, fetch_failed, no_remote_branch, no_branch, settings_invalid; for a
   *  repository delivered as a code review also waiting, delivered, delivery_failed,
   *  delivery_changed */
  outcome: string | null;
  pushed: string | null;
  why: string | null;
}

export interface UnshippedLanding {
  id: string;
  owner: LandingOwner | null;
  state: LandingState | string | null;
  /** while held: the reason, and who holds it (owner, scan) */
  hold: { why?: string | null; by?: string | null; at?: number | null } | null;
  at: number | null;
  /** the branch's sha after this landing */
  new: string | null;
  commits: number;
  /** its commits left the branch and its change is not on origin: its work may be lost; it
   *  never ships and is not waiting to (absent on an older daemon) */
  left_branch?: boolean;
}

/** How SHIP delivers the repository's landings (backend core/ship_policy.delivery):
 *  git push, a code review by the person's two commands, or a stored setting SHIP cannot
 *  use (then it delivers nothing at all, and ``why`` says what is wrong). */
export type ShipDelivery =
  | { method: 'push' }
  | { method: 'command'; deliver_command: string; readback_command: string; source?: 'toolkit' }
  | { method: 'invalid'; why: string };

export interface ShipStatus {
  repo: string;
  branch: string;
  ship: ShipGrant;
  /** where the grant comes from: the person, the internal toolkit's default (a repository it
   *  delivers as a code review) or the default off; absent on an older daemon */
  grant_source?: 'person' | 'toolkit' | 'default';
  last_pass: ShipPass | null;
  unshipped: UnshippedLanding[];
  /** part E4: the stored CI reader command (null: GitHub Actions); absent on an older daemon */
  ci_command?: string | null;
  /** part E4: whether the scan programs SHIP needs can run here; absent on an older daemon */
  scanners?: { ok: boolean; missing: string[] };
  /** how landings are delivered; absent on a daemon without command delivery */
  delivery?: ShipDelivery;
  /** where the delivery comes from; absent on an older daemon */
  delivery_source?: 'person' | 'toolkit' | 'default';
  /** a toolkit profile delivers the repository by command: clearing the person's own
   *  delivery hands it back to the toolkit; absent on an older daemon */
  delivery_toolkit?: boolean;
}

export interface CiLanding {
  id: string;
  state: LandingState | string | null;
  owner: LandingOwner | null;
  commits: number;
  first: string;
  last: string;
  on_remote: boolean;
  /** as UnshippedLanding.left_branch */
  left_branch?: boolean;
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
  /** how many of the branch's landings are in each state, shipped ones included; one that
   *  left the branch with its change not on origin is counted under ``left_branch`` only */
  counts?: Record<string, number>;
  /** the pushed shas whose CI has not concluded */
  pending: { sha: string }[];
}

export interface CiStatus {
  repos: CiRepo[];
}

/** The route's ``delivery``; a shape this client does not know reads as invalid (with no
 *  why), never as git push: SHIP itself delivers nothing for such a setting. */
export function asDelivery(v: unknown): ShipDelivery {
  const d = (typeof v === 'object' && v !== null ? v : {}) as Record<string, unknown>;
  if (d.method === 'push') return { method: 'push' };
  if (d.method === 'command' && typeof d.deliver_command === 'string' && typeof d.readback_command === 'string') {
    return { method: 'command', deliver_command: d.deliver_command, readback_command: d.readback_command,
      ...(d.source === 'toolkit' ? { source: 'toolkit' as const } : {}) };
  }
  return { method: 'invalid', why: typeof d.why === 'string' ? d.why : '' };
}

function asStatus(d: Record<string, unknown>): ShipStatus {
  const sc = d.scanners as { ok?: unknown; missing?: unknown } | undefined;
  return {
    repo: String(d.repo ?? ''),
    branch: String(d.branch ?? ''),
    ship: d.ship === 'auto' ? 'auto' : 'off',
    ...(d.grant_source === 'person' || d.grant_source === 'toolkit' || d.grant_source === 'default'
      ? { grant_source: d.grant_source } : {}),
    last_pass: (d.last_pass as ShipPass | null) ?? null,
    unshipped: Array.isArray(d.unshipped) ? (d.unshipped as UnshippedLanding[]) : [],
    ...('ci_command' in d ? { ci_command: typeof d.ci_command === 'string' ? d.ci_command : null } : {}),
    ...(sc && typeof sc === 'object' && typeof sc.ok === 'boolean'
      ? { scanners: { ok: sc.ok, missing: Array.isArray(sc.missing) ? sc.missing.map(String) : [] } } : {}),
    ...('delivery' in d ? { delivery: asDelivery(d.delivery) } : {}),
    ...(d.delivery_source === 'person' || d.delivery_source === 'toolkit' || d.delivery_source === 'default'
      ? { delivery_source: d.delivery_source } : {}),
    ...(typeof d.delivery_toolkit === 'boolean' ? { delivery_toolkit: d.delivery_toolkit } : {}),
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
  /** `url`: the URL the person was shown (human settings' `ship_url`); the daemon refuses an
   *  auto grant when the checkout's origin is another by then. */
  async setGrant(repo: string, ship: ShipGrant, url?: string | null): Promise<ShipGrant> {
    const body = ship === 'auto' && url ? { repo, ship, url } : { repo, ship };
    const { data } = await api.put<{ ship?: string }>('/ship/grant', body);
    return data?.ship === 'auto' ? 'auto' : 'off';
  },

  /** The person clears their own delivery setting (a click only): the internal toolkit's
   *  delivery applies again where its code host profile declares one, else the default. */
  async clearDelivery(repo: string): Promise<void> {
    await api.put('/ship/delivery', { repo, method: 'default' });
  },

  /** The person's CI reader command, null for GitHub Actions (a click only; part E4). */
  async setCiCommand(repo: string, command: string | null): Promise<void> {
    await api.put('/ship/ci-command', { repo, command });
  },
};
