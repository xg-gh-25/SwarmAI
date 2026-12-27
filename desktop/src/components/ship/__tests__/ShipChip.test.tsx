/**
 * ShipChip, and where it sits: a landed local run's Landed commits box and a landed Hive
 * run's dispatch track.
 *
 * Questions these tests answer:
 *  - does each state reach the person as its StatusBadge text and tone (landed, held (why),
 *    pushed <sha>, CI running, CI green and shipped, CI red (owner is on it))?
 *  - does a failed read, or a run nothing in the ledgers belongs to, render nothing?
 *  - does the Hive run card show it for a landed dispatch only?
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import type { CiLanding, CiStatus, ShipStatus } from '../../../services/ship';
import type { SwarmOutRun } from '../../../services/swarmOut';

const status = vi.fn<(repo: string) => Promise<ShipStatus>>();
const ciStatus = vi.fn<(repo?: string) => Promise<CiStatus>>();
vi.mock('../../../services/ship', () => ({
  shipService: { status: (r: string) => status(r), ciStatus: (r?: string) => ciStatus(r) },
}));

import { ShipChip } from '../ShipChip';
import { RunSide } from '../../swarm-out/RunSide';

const REPO = '/u/code/SwarmAI';
const lg = (o: Partial<CiLanding>): CiLanding => ({
  id: 'l_1', state: 'landed', owner: { kind: 'run', id: 'run_a', session: null }, commits: 1,
  first: 'a'.repeat(12), last: '0123456789ab', on_remote: false, ...o,
});
const ciWith = (landings: CiLanding[], pending: { sha: string }[] = []): CiStatus => ({
  repos: [{ repo: REPO, branch: 'main', key: 'github.com-o-swarmai-1a2b3c4d', remote: 'c'.repeat(40), landings, pending, counts: { shipped: 3, ...Object.fromEntries(landings.map((l) => [l.state, 1])) } }],
});
const st = (o: Partial<ShipStatus> = {}): ShipStatus => ({ repo: REPO, branch: 'main', ship: 'auto', last_pass: null, unshipped: [], ...o });

beforeEach(() => { status.mockReset(); ciStatus.mockReset(); status.mockResolvedValue(st()); });
afterEach(cleanup);

const chip = () => render(<ShipChip owner={{ kind: 'run', id: 'run_a' }} landed landedAt="2026-12-01T10:00:00Z" repoNames={['swarmai']} />);

describe('ShipChip', () => {
  const cases: [string, CiStatus, ShipStatus | null, string, string][] = [
    ['landed', ciWith([lg({})]), null, 'Landed', 'neutral'],
    ['held (why)', ciWith([lg({ state: 'held' })]),
      st({ unshipped: [{ id: 'l_1', owner: null, state: 'held', hold: { why: 'unsure the schema change is safe', by: 'owner' }, at: 1, new: 'b', commits: 1 }] }),
      'Held: unsure the schema change is safe', 'warning'],
    ['pushed', ciWith([lg({ state: 'pushed' })]), null, 'Pushed 012345678', 'primary'],
    ['CI running', ciWith([lg({ state: 'pushed' })], [{ sha: 'f'.repeat(40) }]), null, 'CI running', 'primary'],
    ['CI red', ciWith([lg({ state: 'red' })]), null, 'CI red (owner is on it)', 'error'],
    ['shipped', ciWith([]), st({ last_pass: { at: Date.parse('2026-12-01T10:05:00Z') / 1000, outcome: 'up_to_date', pushed: null, why: null } }),
      'CI green, shipped', 'success'],
  ];
  for (const [name, ci, s, text, tone] of cases) {
    it(name, async () => {
      ciStatus.mockResolvedValue(ci);
      if (s) status.mockResolvedValue(s);
      chip();
      const badge = await screen.findByTestId('ship-chip');
      expect(badge.textContent).toBe(text);
      expect(badge.getAttribute('data-tone')).toBe(tone);
    });
  }

  it('a failed read renders nothing', async () => {
    ciStatus.mockRejectedValue(new Error('403'));
    const { container } = chip();
    await waitFor(() => expect(ciStatus).toHaveBeenCalled());
    await Promise.resolve();
    expect(container.innerHTML).toBe('');
  });

  it('a run nothing in the ledgers belongs to renders nothing', async () => {
    ciStatus.mockResolvedValue({ repos: [{ ...ciWith([]).repos[0], repo: '/u/other', key: 'local-other-00000000' }] });
    const { container } = chip();
    await waitFor(() => expect(ciStatus).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    expect(container.innerHTML).toBe('');
  });
});

describe('the Hive run pop-up', () => {
  const way = (r: SwarmOutRun) => render(<RunSide r={r} res={null} runs={[r]} color="red" owner={null} decisions={null} attempts={[]} records={[]} open={null} onOpen={() => {}} asks={[]}
    now={Date.parse('2026-12-01T10:00:00Z')} />);
  const run = (o: Partial<SwarmOutRun>): SwarmOutRun => ({
    dispatch_id: 'd_1', hive_id: 'h', hive: 'hive-1', session_id: 's', title: 't', origin: 'o',
    sent_at: '2026-12-01T09:00:00Z', state: 'stopped', state_reason: 'idle',
    repos: [{ url: 'https://github.com/o/swarmai', ref: null, dir: 'swarmai', name: 'swarmai' }], ...o,
  } as SwarmOutRun);

  it('a landed dispatch shows its chip at its merge step', async () => {
    ciStatus.mockResolvedValue(ciWith([lg({ state: 'red', owner: { kind: 'dispatch', id: 'd_1', session: null } })]));
    way(run({ settle: { code: 'landed', why_not: [], settled: { at: '2026-12-01T09:50:00Z', outcome: 'passed', released: true } } }));
    expect((await screen.findByTestId('swarm-out-card-ship')).textContent).toBe('CI red (owner is on it)');
  });

  it('a repository named only by a Windows path is still matched by its folder', async () => {
    ciStatus.mockResolvedValue({ repos: [{ ...ciWith([]).repos[0], key: 'local-x-00000000' }, { ...ciWith([]).repos[0], repo: '/u/other', key: 'local-o-00000000' }] });
    status.mockResolvedValue(st({ last_pass: { at: Date.parse('2026-12-01T10:00:00Z') / 1000, outcome: 'nothing', pushed: null, why: null } }));
    way(run({ repos: [{ url: 'u', ref: null, dir: 'C:\\work\\SwarmAI' }],
        settle: { code: 'landed', why_not: [], settled: { at: '2026-12-01T09:50:00Z', outcome: 'passed', released: true } } }));
    expect((await screen.findByTestId('swarm-out-card-ship')).textContent).toBe('CI green, shipped');
  });

  it('a dispatch that has not landed reads nothing', () => {
    way(run({ settle: { code: 'waiting', why_not: [], settled: null } }));
    expect(ciStatus).not.toHaveBeenCalled();
    expect(screen.queryByTestId('swarm-out-card-ship')).toBeNull();
  });
});
