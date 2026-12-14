/**
 * RepoShip: one bound repository's shipping under its Local repositories row, read only
 * (the grant and the CI reader command are changed in Settings > Human settings).
 *
 * Questions these tests answer, one per view state:
 *  - an unanswered binding with a push remote asks the question and links to Human
 *    settings to decide it; nothing is written, and no switch or button writes anything;
 *  - the grant as text, with the internal toolkit's default said as such; the state line
 *    (last pass, landings not pushed yet); the CI reader (empty = GitHub Actions); the link
 *    "Change in Human settings" opens that tab;
 *  - a stored delivery setting that cannot be used shows its why; scanners.ok = false says
 *    SHIP holds every push;
 *  - a repository the routes do not know, or a daemon without E4's fields, changes nothing.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { CiStatus, ShipStatus } from '../../../services/ship';
import { OPEN_SETTINGS_EVENT } from '../../common/settingsEvents';

const status = vi.fn<(repo: string) => Promise<ShipStatus>>();
const ciStatus = vi.fn<(repo?: string) => Promise<CiStatus>>();
const setGrant = vi.fn();
const setCiCommand = vi.fn();
vi.mock('../../../services/ship', () => ({
  shipService: {
    status: (r: string) => status(r), ciStatus: (r?: string) => ciStatus(r),
    setGrant: (...a: unknown[]) => setGrant(...a), setCiCommand: (...a: unknown[]) => setCiCommand(...a),
  },
}));

import { RepoShip } from '../RepoShip';

const REPO = '/u/code/SwarmAI';
const NOW = Date.parse('2026-12-01T10:00:00Z');
const st = (o: Partial<ShipStatus> = {}): ShipStatus => ({
  repo: REPO, branch: 'main', ship: 'off', last_pass: null, unshipped: [], ...o,
});
const withRemote: CiStatus = { repos: [{ repo: REPO, branch: 'main', key: 'k', remote: 'c'.repeat(40), landings: [], pending: [] }] };

let opened: (string | undefined)[] = [];
const onOpen = (e: Event) => { opened.push((e as CustomEvent<{ tab?: string }>).detail?.tab); };

beforeEach(() => {
  localStorage.clear();
  status.mockReset(); ciStatus.mockReset(); setGrant.mockReset(); setCiCommand.mockReset();
  ciStatus.mockResolvedValue(withRemote);
  opened = [];
  window.addEventListener(OPEN_SETTINGS_EVENT, onOpen);
});
afterEach(() => { cleanup(); window.removeEventListener(OPEN_SETTINGS_EVENT, onOpen); });

describe('RepoShip', () => {
  it('an unanswered binding asks the question and links to Human settings to decide it', async () => {
    status.mockResolvedValue(st());
    render(<RepoShip path="/u/code/SwarmAI" now={NOW} />);
    const q = await screen.findByTestId('ship-question');
    expect(q.textContent).toContain('Push SwarmAI automatically when a change lands?');
    expect(q.querySelectorAll('button')).toHaveLength(1);
    fireEvent.click(screen.getByTestId('ship-change'));
    expect(screen.getByTestId('ship-change').textContent).toBe('Decide in Human settings');
    expect(opened).toEqual(['human-settings']);
    expect(setGrant).not.toHaveBeenCalled();
  });

  it('no push remote known: the grant read only (off), and the link', async () => {
    status.mockResolvedValue(st());
    ciStatus.mockResolvedValue({ repos: [{ ...withRemote.repos[0], remote: null }] });
    render(<RepoShip path={REPO} now={NOW} />);
    await screen.findByTestId('ship-repo');
    expect(screen.queryByRole('switch')).toBeNull();
    expect(screen.getByTestId('ship-state').textContent).toBe('Off: SwarmAI does not push it');
    fireEvent.click(screen.getByTestId('ship-change'));
    expect(screen.getByTestId('ship-change').textContent).toBe('Change in Human settings');
    expect(opened).toEqual(['human-settings']);
  });

  it('the grant on: last pass, landings not pushed yet, the default CI reader, no input', async () => {
    status.mockResolvedValue(st({ ship: 'auto', last_pass: { at: NOW / 1000 - 300, outcome: 'pushed', pushed: 'abc', why: null },
      unshipped: [{ id: 'l_1', owner: null, state: 'landed', hold: null, at: 1, new: 'b', commits: 1 },
        { id: 'l_2', owner: null, state: 'landed', hold: null, at: 2, new: 'c', commits: 1 }], ci_command: null }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-grant')).textContent).toBe('Ships automatically, after its checks');
    expect(screen.getByTestId('ship-state').textContent).toBe('Pushed 5m ago · 2 landings not pushed yet');
    expect(screen.getByTestId('ship-ci').textContent).toBe('CI: GitHub Actions');
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('switch')).toBeNull();
  });

  it('the internal toolkit\'s default is said as such', async () => {
    status.mockResolvedValue(st({ ship: 'auto', grant_source: 'toolkit' }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-grant')).textContent)
      .toBe('Ships automatically, after its checks · sent as a code review (your internal toolkit)');
  });

  it('a stored CI command is shown', async () => {
    status.mockResolvedValue(st({ ship: 'auto', ci_command: 'scripts/ci.sh' }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-ci')).textContent).toBe('CI: scripts/ci.sh');
  });

  it('part E4 absent: no CI line', async () => {
    status.mockResolvedValue(st({ ship: 'auto' }));
    render(<RepoShip path={REPO} now={NOW} />);
    await screen.findByTestId('ship-repo');
    expect(screen.queryByTestId('ship-ci')).toBeNull();
  });

  it('a delivery setting that cannot be used shows its why; without one, says so', async () => {
    status.mockResolvedValue(st({ ship: 'auto', delivery: { method: 'invalid', why: 'a command delivery needs both commands' } }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-delivery-invalid')).textContent)
      .toBe('The delivery setting is not valid, so SHIP delivers nothing: a command delivery needs both commands');
    cleanup();
    status.mockResolvedValue(st({ ship: 'auto', delivery: { method: 'invalid', why: '' } }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-delivery-invalid')).textContent)
      .toBe('The delivery setting is not valid, so SHIP delivers nothing.');
  });

  it('a delivery that works is not shown here', async () => {
    status.mockResolvedValue(st({ ship: 'auto', delivery: { method: 'command', deliver_command: 'd', readback_command: 'r', source: 'toolkit' } }));
    render(<RepoShip path={REPO} now={NOW} />);
    await screen.findByTestId('ship-repo');
    expect(screen.queryByTestId('ship-delivery-invalid')).toBeNull();
  });

  it('scanners.ok = false: says SHIP holds every push, naming the missing programs', async () => {
    status.mockResolvedValue(st({ ship: 'auto', scanners: { ok: false, missing: ['gitleaks', 'bandit'] } }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-scanners')).textContent)
      .toBe('SHIP holds every push until these scan programs are available: gitleaks, bandit.');
  });

  it('unbound: a repository the routes do not know shows nothing', async () => {
    status.mockRejectedValue(new Error('404'));
    const { container } = render(<RepoShip path="/elsewhere" now={NOW} />);
    await new Promise((r) => setTimeout(r, 0));
    expect(container.innerHTML).toBe('');
  });

  it('an answered binding shows the grant, not the question', async () => {
    localStorage.setItem(`swarm.ship.answered:${REPO}`, '1');
    status.mockResolvedValue(st());
    render(<RepoShip path={REPO} now={NOW} />);
    await screen.findByTestId('ship-repo');
    expect(screen.queryByTestId('ship-question')).toBeNull();
    expect(ciStatus).not.toHaveBeenCalled();
  });
});
