/**
 * shipState: the question at binding and a run's place after DELIVER.
 *
 * Questions these tests answer:
 *  - needsQuestion: asked only for an unanswered repository whose grant is off and that has
 *    a push remote; never once answered, never when auto, never without a known remote.
 *  - shipChip: every ledger state of the run's own landing gives its one label (held with
 *    its reason, red/infra, pushed with CI waiting or not, landed, left the branch); shipped only once a SHIP
 *    pass after the landing saw nothing of it left; nothing for a run with no landing in a
 *    ledger it can be matched to, or one that did not land.
 */
import { describe, it, expect, beforeEach } from 'vitest';
import { isAnswered, markAnswered, needsQuestion, repoMatches, shipChip, shipReposToRead } from '../shipState';
import type { CiLanding, CiRepo, CiStatus, ShipStatus } from '../../../services/ship';

const status = (o: Partial<ShipStatus> = {}): ShipStatus => ({
  repo: '/u/code/SwarmAI', branch: 'main', ship: 'off', last_pass: null, unshipped: [], ...o,
});
const landing = (o: Partial<CiLanding> = {}): CiLanding => ({
  id: 'l_1', state: 'landed', owner: { kind: 'run', id: 'run_a', session: null }, commits: 2,
  first: 'aaaaaaaaaaaa', last: 'bbbbbbbbbbbb', on_remote: false, ...o,
});
const repo = (o: Partial<CiRepo> = {}): CiRepo => ({
  repo: '/u/code/SwarmAI', branch: 'main', key: 'github.com-xg-gh-25-swarmai-1a2b3c4d',
  remote: 'c'.repeat(40), landings: [], pending: [], counts: { shipped: 4 }, ...o,
});
const ci = (...repos: CiRepo[]): CiStatus => ({ repos });
const RUN = { kind: 'run' as const, id: 'run_a' };

describe('needsQuestion', () => {
  beforeEach(() => localStorage.clear());

  it('an unanswered repository with a push remote and grant off is asked', () => {
    expect(needsQuestion(status(), repo(), false)).toBe(true);
  });
  it('not once answered, not when auto, not without a remote or a CI status', () => {
    expect(needsQuestion(status(), repo(), true)).toBe(false);
    expect(needsQuestion(status({ ship: 'auto' }), repo(), false)).toBe(false);
    expect(needsQuestion(status(), repo({ remote: null }), false)).toBe(false);
    expect(needsQuestion(status(), null, false)).toBe(false);
  });
  it('the answer is remembered per bound checkout', () => {
    expect(isAnswered('/u/code/SwarmAI')).toBe(false);
    markAnswered('/u/code/SwarmAI');
    expect(isAnswered('/u/code/SwarmAI')).toBe(true);
    expect(isAnswered('/u/code/Other')).toBe(false);
  });
});

describe('shipChip', () => {
  const base = { owner: RUN, landed: true, landedAt: '2026-12-01T10:00:00Z', repoNames: ['swarmai'], statuses: {} };

  it('held, with the reason from GET /ship/status', () => {
    const c = ci(repo({ landings: [landing({ state: 'held' })] }));
    const st = status({ unshipped: [{ id: 'l_1', owner: null, state: 'held', hold: { why: 'not sure the migration is safe', by: 'owner' }, at: 1, new: 'b', commits: 2 }] });
    expect(shipChip({ ...base, ci: c, statuses: { '/u/code/SwarmAI': st } }))
      .toEqual({ kind: 'held', repo: '/u/code/SwarmAI', why: 'not sure the migration is safe' });
    expect(shipChip({ ...base, ci: c })).toEqual({ kind: 'held', repo: '/u/code/SwarmAI', why: null });
  });

  it('red and infra are CI red', () => {
    for (const state of ['red', 'infra']) {
      expect(shipChip({ ...base, ci: ci(repo({ landings: [landing({ state })] })) })?.kind).toBe('ci_red');
    }
  });

  it('pushed: CI running while a pushed sha waits on CI, else pushed with its sha', () => {
    expect(shipChip({ ...base, ci: ci(repo({ landings: [landing({ state: 'pushed' })], pending: [{ sha: 'b'.repeat(40) }] })) })?.kind)
      .toBe('ci_running');
    expect(shipChip({ ...base, ci: ci(repo({ landings: [landing({ state: 'pushed' })] })) }))
      .toEqual({ kind: 'pushed', repo: '/u/code/SwarmAI', sha: 'bbbbbbbbbbbb' });
  });

  it('left_branch: the owner\'s landing left the branch with its change not on origin, never landed', () => {
    expect(shipChip({ ...base, ci: ci(repo({ landings: [landing({ state: 'held', left_branch: true })] })) }))
      .toEqual({ kind: 'left_branch', repo: '/u/code/SwarmAI' });
    expect(shipChip({ ...base, ci: ci(repo({ landings: [landing({ left_branch: false })] })) })?.kind).toBe('landed');
  });

  it('left_branch rows count as unshipped: a fully listed set is complete, a cut one is not', () => {
    const at = Date.parse(base.landedAt) / 1000;
    const after = status({ ship: 'auto', last_pass: { at: at + 60, outcome: 'pushed', pushed: 'p', why: null } });
    const other = { kind: 'session', id: 's', session: 's' };
    const listed = repo({ counts: { shipped: 2, landed: 1, left_branch: 1 }, landings: [
      landing({ id: 'l_a', owner: other }), landing({ id: 'l_b', owner: other, left_branch: true })] });
    expect(shipChip({ ...base, ci: ci(listed), statuses: { '/u/code/SwarmAI': after } })?.kind).toBe('shipped');
    const cut = repo({ counts: { landed: 1, left_branch: 2 }, landings: [
      landing({ id: 'l_a', owner: other }), landing({ id: 'l_b', owner: other, left_branch: true })] });
    expect(shipChip({ ...base, ci: ci(cut), statuses: { '/u/code/SwarmAI': after } })?.kind).toBe('landed');
  });

  it('landed while the ledger holds it unpushed', () => {
    expect(shipChip({ ...base, ci: ci(repo({ landings: [landing()] })) })?.kind).toBe('landed');
  });

  it('the newest landing of the owner decides; another owner\'s never does', () => {
    const c = ci(repo({ landings: [
      landing({ id: 'l_other', state: 'red', owner: { kind: 'run', id: 'run_b', session: null } }),
      landing({ id: 'l_new', state: 'pushed' }), landing({ id: 'l_old', state: 'held' }),
    ] }));
    expect(shipChip({ ...base, ci: c })?.kind).toBe('pushed');
  });

  it('a dispatch is matched by its dispatch id', () => {
    const c = ci(repo({ landings: [landing({ owner: { kind: 'dispatch', id: 'd_1', session: null }, state: 'red' })] }));
    expect(shipChip({ ...base, owner: { kind: 'dispatch', id: 'd_1' }, ci: c })?.kind).toBe('ci_red');
    expect(shipChip({ ...base, owner: { kind: 'run', id: 'd_1' }, ci: c, repoNames: ['nothing'] })).toBeNull();
  });

  it('shipped: nothing of it left unshipped and a SHIP pass after it landed', () => {
    const at = Date.parse(base.landedAt) / 1000;
    const after = status({ ship: 'auto', last_pass: { at: at + 60, outcome: 'up_to_date', pushed: null, why: null } });
    const before = status({ ship: 'auto', last_pass: { at: at - 60, outcome: 'pushed', pushed: 'x', why: null } });
    expect(shipChip({ ...base, ci: ci(repo()), statuses: { '/u/code/SwarmAI': after } })?.kind).toBe('shipped');
    expect(shipChip({ ...base, ci: ci(repo()), statuses: { '/u/code/SwarmAI': before } })?.kind).toBe('landed');
    expect(shipChip({ ...base, ci: ci(repo()), statuses: {} })?.kind).toBe('landed');
    expect(shipChip({ ...base, landedAt: null, ci: ci(repo()), statuses: { '/u/code/SwarmAI': after } })?.kind).toBe('landed');
  });

  it('not shipped after a pass that did not read origin, or when the list is cut', () => {
    const at = Date.parse(base.landedAt) / 1000;
    for (const outcome of ['fetch_failed', 'no_remote_branch', 'no_branch', 'settings_invalid', 'off', 'diverged', null]) {
      const blind = status({ ship: 'auto', last_pass: { at: at + 60, outcome, pushed: null, why: null } });
      expect(shipChip({ ...base, ci: ci(repo()), statuses: { '/u/code/SwarmAI': blind } })?.kind).toBe('landed');
    }
    const after = status({ ship: 'auto', last_pass: { at: at + 60, outcome: 'pushed', pushed: 'p', why: null } });
    // 31 unshipped landings, 30 listed: this run's may be the one left out
    const cut = repo({ counts: { landed: 31 }, landings: Array.from({ length: 30 }, (_, i) =>
      landing({ id: `l_${i}`, owner: { kind: 'session', id: 's', session: 's' } })) });
    expect(shipChip({ ...base, ci: ci(cut), statuses: { '/u/code/SwarmAI': after } })?.kind).toBe('landed');
    expect(shipChip({ ...base, ci: ci(repo({ counts: undefined })), statuses: { '/u/code/SwarmAI': after } })?.kind).toBe('landed');
    // the same pass with every unshipped landing listed: shipped
    expect(shipChip({ ...base, ci: ci(repo()), statuses: { '/u/code/SwarmAI': after } })?.kind).toBe('shipped');
  });

  it('a later landing ending the pass otherwise does not take shipped back', () => {
    const at = Date.parse(base.landedAt) / 1000;
    for (const outcome of ['nothing', 'settling', 'held', 'red', 'scan_failed', 'push_failed']) {
      const later = status({ ship: 'auto', last_pass: { at: at + 600, outcome, pushed: null, why: null } });
      expect(shipChip({ ...base, ci: ci(repo()), statuses: { '/u/code/SwarmAI': later } })?.kind).toBe('shipped');
    }
  });

  it('nothing for a run that did not land, or with no repository it can be matched to', () => {
    expect(shipChip({ ...base, landed: false, ci: ci(repo()) })).toBeNull();
    expect(shipChip({ ...base, repoNames: ['other'], ci: ci(repo()) })).toBeNull();
    expect(shipChip({ ...base, ci: ci() })).toBeNull();
  });

  it('a run naming no repository matches the only bound one, never one of several', () => {
    expect(shipChip({ ...base, repoNames: [], ci: ci(repo()) })?.kind).toBe('landed');
    expect(shipChip({ ...base, repoNames: [], ci: ci(repo(), repo({ repo: '/u/b', key: 'local-b-00000000' })) })).toBeNull();
  });
});

describe('repoMatches / shipReposToRead', () => {
  it('by checkout folder or the origin name in the ledger key, case-insensitively', () => {
    expect(repoMatches(repo(), ['SwarmAI'])).toBe(true);
    expect(repoMatches(repo({ repo: '/u/code/sw2' }), ['swarmai'])).toBe(true);
    expect(repoMatches(repo({ repo: '/u/code/sw2' }), ['swarm'])).toBe(false);
    expect(repoMatches(repo({ repo: '/u/code/sw2', key: 'local-sw2-0a0b0c0d' }), ['sw2'])).toBe(true);
  });
  it('reads the repositories holding the owner\'s landings first', () => {
    const own = repo({ repo: '/u/b', key: 'local-b-00000000', landings: [landing()] });
    expect(shipReposToRead(ci(repo(), own), RUN, ['swarmai'])).toEqual(['/u/b']);
    expect(shipReposToRead(ci(repo()), RUN, ['swarmai'])).toEqual(['/u/code/SwarmAI']);
  });
});
