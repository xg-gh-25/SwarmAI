/**
 * shipState — what the ship surfaces show, from the ship loop's two status reads
 * (services/ship.ts). Pure: no request, no React.
 *
 * - ``needsQuestion``: a bound repository whose grant is off, that has a push remote
 *   (origin's branch is known in the CI status) and whose question the person has not
 *   answered on this desktop. The daemon returns off both for a repository nobody answered
 *   and for one the person turned off, so the answer is remembered here
 *   (``markAnswered``). An unanswered repository stays off: nothing here writes a grant.
 * - ``shipChip``: where one run's or dispatch's change stands after DELIVER. Its newest
 *   ledger landing (owner kind ``run`` with the run id, ``dispatch`` with the dispatch id)
 *   gives the state (``left_branch`` when its commits left the branch with its change not
 *   on origin: its work may be lost, it never ships). Both reads drop shipped landings, so shipped is said only when none of
 *   its landings is left unshipped, the CI status lists every unshipped landing (it keeps
 *   the newest 30), and the matching repository's last SHIP pass after it landed read origin
 *   and the ledger (any outcome but a blind one: off, a failed fetch, no branch, invalid
 *   settings, a diverged origin); otherwise the chip says landed.
 *
 * Exports: needsQuestion, isAnswered, markAnswered, shipChip, shipReposToRead, repoMatches,
 *          agoParts, repoName, ChipKind, ShipChipState, ShipOwner
 */
import type { CiRepo, CiStatus, ShipStatus } from '../../services/ship';

const ANSWERED_PREFIX = 'swarm.ship.answered:';

/** The repository's name: its checkout folder. */
export function repoName(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() ?? path;
}

/** Whether the person answered the binding question for this bound checkout here. */
export function isAnswered(repo: string): boolean {
  try { return localStorage.getItem(ANSWERED_PREFIX + repo) === '1'; } catch { return false; }
}

/** Remember the person's answer (after their grant write went through). */
export function markAnswered(repo: string): void {
  try { localStorage.setItem(ANSWERED_PREFIX + repo, '1'); } catch { /* storage off: asked again next time */ }
}

/** Ask the one-time question instead of showing the switch. */
export function needsQuestion(status: ShipStatus, ci: CiRepo | null | undefined, answered: boolean): boolean {
  return status.ship === 'off' && !answered && !!ci?.remote;
}

export type ChipKind = 'landed' | 'held' | 'pushed' | 'ci_running' | 'shipped' | 'ci_red' | 'left_branch';

export interface ShipChipState {
  kind: ChipKind;
  /** the bound checkout the state is read from */
  repo: string;
  /** pushed: the landing's last commit */
  sha?: string;
  /** held: the reason the ledger holds it (its owner's words or the engine's), as data */
  why?: string | null;
}

export interface ShipOwner {
  kind: 'run' | 'dispatch';
  id: string;
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Whether *r* is the repository one of *names* means: its checkout folder, or the
 *  origin's name in the ledger key (``<host>-<owner>-<name>-<8 hex>``), case-insensitively. */
export function repoMatches(r: CiRepo, names: string[]): boolean {
  const base = repoName(r.repo).toLowerCase();
  const key = (r.key ?? '').toLowerCase();
  return names.some((n) => {
    const name = n.trim().toLowerCase();
    if (!name) return false;
    return base === name || new RegExp(`-${escapeRe(name)}-[0-9a-f]{8}$`).test(key);
  });
}

/** Pass outcomes that did not read origin and the ledger: they prove nothing about a
 *  landing. Every other outcome (up to date, pushed, nothing, settling, held, red, ...)
 *  read both after the refresh, so a landing missing from the unshipped lists is shipped,
 *  whatever a newer landing made that pass end with. */
const BLIND_PASS = new Set(['off', 'fetch_failed', 'no_remote_branch', 'no_branch', 'settings_invalid', 'diverged']);

/** Every unshipped landing of *r* is in its list (the CI status keeps the newest 30): its
 *  counts of every key but ``shipped`` (``left_branch`` included) are what the backend
 *  reports as unshipped. */
function complete(r: CiRepo): boolean {
  if (!r.counts) return false;
  const unshipped = Object.entries(r.counts).reduce((n, [state, c]) => (state === 'shipped' ? n : n + (Number(c) || 0)), 0);
  return unshipped <= r.landings.length;
}

function ownerLanding(r: CiRepo, owner: ShipOwner) {
  return r.landings.find((lg) => lg.owner?.kind === owner.kind && lg.owner?.id === owner.id) ?? null;
}

/** The repositories the run's own landings are in, else the ones its names mean (the only
 *  bound one when it names none). */
function relevant(ci: CiStatus, owner: ShipOwner, names: string[]): CiRepo[] {
  const own = ci.repos.filter((r) => ownerLanding(r, owner));
  if (own.length) return own;
  const clean = names.filter((n) => n.trim());
  if (clean.length) return ci.repos.filter((r) => repoMatches(r, clean));
  return ci.repos.length === 1 ? ci.repos : [];
}

/** The bound checkouts whose GET /ship/status the chip needs (hold reason, last pass). */
export function shipReposToRead(ci: CiStatus, owner: ShipOwner, names: string[]): string[] {
  return relevant(ci, owner, names).map((r) => r.repo);
}

export function shipChip(input: {
  owner: ShipOwner;
  /** the run or dispatch landed its change on this machine */
  landed: boolean;
  /** when it landed (ISO); null when not known */
  landedAt: string | null;
  /** the repository names the run carries (its commits' or the dispatch's) */
  repoNames: string[];
  ci: CiStatus;
  /** GET /ship/status by bound checkout path */
  statuses: Record<string, ShipStatus | undefined>;
}): ShipChipState | null {
  const { owner, ci, statuses } = input;
  for (const r of ci.repos) {
    const lg = ownerLanding(r, owner);
    if (!lg) continue;
    // its commits left the branch and its change is not on origin: never waiting to ship
    if (lg.left_branch) return { kind: 'left_branch', repo: r.repo };
    switch (lg.state) {
      case 'held': {
        const row = statuses[r.repo]?.unshipped.find((u) => u.id === lg.id);
        return { kind: 'held', repo: r.repo, why: row?.hold?.why ?? null };
      }
      case 'red':
      case 'infra':
        return { kind: 'ci_red', repo: r.repo };
      case 'pushed':
        return r.pending.length > 0 ? { kind: 'ci_running', repo: r.repo } : { kind: 'pushed', repo: r.repo, sha: lg.last };
      case 'shipped':
        return { kind: 'shipped', repo: r.repo };
      default:
        return { kind: 'landed', repo: r.repo };
    }
  }
  if (!input.landed) return null;
  const repos = relevant(ci, owner, input.repoNames);
  if (!repos.length) return null;
  const at = input.landedAt ? Date.parse(input.landedAt) : NaN;
  for (const r of repos) {
    const pass = statuses[r.repo]?.last_pass;
    if (pass && typeof pass.at === 'number' && !Number.isNaN(at) && pass.at * 1000 >= at
        && !!pass.outcome && !BLIND_PASS.has(pass.outcome) && complete(r)) {
      return { kind: 'shipped', repo: r.repo };
    }
  }
  return { kind: 'landed', repo: repos[0].repo };
}

/** How long ago a unix-seconds time was, as an i18n key and its count. */
export function agoParts(atSec: number, nowMs: number): { key: string; n: number } {
  const s = Math.max(0, Math.round(nowMs / 1000 - atSec));
  if (s < 60) return { key: 'ship.agoNow', n: 0 };
  if (s < 3600) return { key: 'ship.agoMin', n: Math.floor(s / 60) };
  if (s < 86400) return { key: 'ship.agoHour', n: Math.floor(s / 3600) };
  return { key: 'ship.agoDay', n: Math.floor(s / 86400) };
}
