/**
 * RepoShip: one bound repository's shipping under its Local repositories row (the grant is
 * changed in Settings, Who may do what; the CI reader command and clearing the person's own
 * delivery have their one editor here).
 *
 * Questions these tests answer, one per view state:
 *  - an unanswered binding with a push remote asks the question and links to Human
 *    settings to decide it; nothing is written, and no switch or button writes anything;
 *  - the grant as text, with the internal toolkit's default said as such; the state line
 *    (last pass, landings not pushed yet, those that left the branch counted apart); the
 *    CI reader (empty = GitHub Actions); the link
 *    "Change in Settings › Who may do what" opens that tab;
 *  - a stored delivery setting that cannot be used shows its why; scanners.ok = false says
 *    SwarmAI holds every push;
 *  - a repository the routes do not know, or a daemon without E4's fields, changes nothing;
 *  - the CI reader command: Change, then Save sends the trimmed command (empty: null) and
 *    reads the status again; a refusal shows the route's text and keeps the form;
 *  - the person's own delivery hiding the toolkit's: one click clears it; without a
 *    toolkit delivery there is no button.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ApiError } from '../../../services/api';
import type { CiStatus, ShipStatus } from '../../../services/ship';
import { OPEN_SETTINGS_EVENT } from '../../common/settingsEvents';

const status = vi.fn<(repo: string) => Promise<ShipStatus>>();
const ciStatus = vi.fn<(repo?: string) => Promise<CiStatus>>();
const setGrant = vi.fn();
const setCiCommand = vi.fn();
const clearDelivery = vi.fn();
vi.mock('../../../services/ship', () => ({
  shipService: {
    status: (r: string) => status(r), ciStatus: (r?: string) => ciStatus(r),
    setGrant: (...a: unknown[]) => setGrant(...a), setCiCommand: (...a: unknown[]) => setCiCommand(...a),
    clearDelivery: (...a: unknown[]) => clearDelivery(...a),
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
  status.mockReset(); ciStatus.mockReset(); setGrant.mockReset(); setCiCommand.mockReset(); clearDelivery.mockReset();
  ciStatus.mockResolvedValue(withRemote);
  opened = [];
  window.addEventListener(OPEN_SETTINGS_EVENT, onOpen);
});
afterEach(() => { cleanup(); window.removeEventListener(OPEN_SETTINGS_EVENT, onOpen); });

describe('RepoShip', () => {
  it('an unanswered binding asks the question and links to Settings to decide it', async () => {
    status.mockResolvedValue(st());
    render(<RepoShip path="/u/code/SwarmAI" now={NOW} />);
    const q = await screen.findByTestId('ship-question');
    expect(q.textContent).toContain('Push SwarmAI automatically when a change lands?');
    expect(q.querySelectorAll('button')).toHaveLength(1);
    fireEvent.click(screen.getByTestId('ship-change'));
    expect(screen.getByTestId('ship-change').textContent).toBe('Decide in Settings › Who may do what');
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
    expect(screen.getByTestId('ship-change').textContent).toBe('Change in Settings › Who may do what');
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

  it('landings that left the branch are counted apart, never as not pushed yet', async () => {
    status.mockResolvedValue(st({ ship: 'auto', last_pass: { at: NOW / 1000 - 300, outcome: 'pushed', pushed: 'abc', why: null },
      unshipped: [{ id: 'l_1', owner: null, state: 'landed', hold: null, at: 1, new: 'b', commits: 1 },
        { id: 'l_2', owner: null, state: 'held', hold: { why: 'scan', by: 'scan' }, at: 2, new: 'c', commits: 1, left_branch: true }] }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-state')).textContent)
      .toBe('Pushed 5m ago · 1 landing not pushed yet · 1 landing left the branch and is not on origin: its work may be lost');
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
      .toBe('The delivery setting is not valid, so SwarmAI delivers nothing: a command delivery needs both commands');
    cleanup();
    status.mockResolvedValue(st({ ship: 'auto', delivery: { method: 'invalid', why: '' } }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-delivery-invalid')).textContent)
      .toBe('The delivery setting is not valid, so SwarmAI delivers nothing.');
  });

  it('a delivery that works is not shown here', async () => {
    status.mockResolvedValue(st({ ship: 'auto', delivery: { method: 'command', deliver_command: 'd', readback_command: 'r', source: 'toolkit' } }));
    render(<RepoShip path={REPO} now={NOW} />);
    await screen.findByTestId('ship-repo');
    expect(screen.queryByTestId('ship-delivery-invalid')).toBeNull();
  });

  it('scanners.ok = false: says SwarmAI holds every push, naming the missing programs', async () => {
    status.mockResolvedValue(st({ ship: 'auto', scanners: { ok: false, missing: ['gitleaks', 'bandit'] } }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-scanners')).textContent)
      .toBe('SwarmAI holds every push until these scan programs are available: gitleaks, bandit.');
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

  it('the CI reader command: Change, then Save sends the trimmed command; empty sends null', async () => {
    status.mockResolvedValue(st({ ship: 'auto', ci_command: null }));
    setCiCommand.mockResolvedValue(undefined);
    render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-ci-edit'));
    fireEvent.change(screen.getByTestId('ship-ci-input'), { target: { value: '  ci-read --repo widget ' } });
    status.mockResolvedValue(st({ ship: 'auto', ci_command: 'ci-read --repo widget' }));
    fireEvent.click(screen.getByTestId('ship-ci-save'));
    await waitFor(() => expect(setCiCommand).toHaveBeenCalledWith(REPO, 'ci-read --repo widget'));
    await waitFor(() => expect(screen.getByTestId('ship-ci').textContent).toBe('CI: ci-read --repo widget'));
    expect(status).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByTestId('ship-ci-edit'));
    fireEvent.change(screen.getByTestId('ship-ci-input'), { target: { value: '   ' } });
    fireEvent.click(screen.getByTestId('ship-ci-save'));
    await waitFor(() => expect(setCiCommand).toHaveBeenLastCalledWith(REPO, null));
  });

  it('a CI command the route refuses shows its reason and keeps the form', async () => {
    status.mockResolvedValue(st({ ship: 'auto', ci_command: null }));
    setCiCommand.mockRejectedValue(new ApiError({ code: 'not_the_person',
      message: "setting a repository's CI reader command is the person's decision (asked by: agent)" }, 403));
    render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-ci-edit'));
    fireEvent.change(screen.getByTestId('ship-ci-input'), { target: { value: 'ci "' } });
    fireEvent.click(screen.getByTestId('ship-ci-save'));
    expect((await screen.findByTestId('ship-error')).textContent)
      .toBe("setting a repository's CI reader command is the person's decision (asked by: agent)");
    expect((screen.getByTestId('ship-ci-input') as HTMLInputElement).value).toBe('ci "');
    expect(status).toHaveBeenCalledTimes(1);
  });

  it('the person\'s own delivery hiding the toolkit\'s: one click hands it back', async () => {
    status.mockResolvedValue(st({ ship: 'auto', delivery: { method: 'push' }, delivery_source: 'person', delivery_toolkit: true }));
    clearDelivery.mockResolvedValue(undefined);
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-delivery-person')).textContent)
      .toContain('Delivery set by you for this repository; it wins over your internal toolkit.');
    status.mockResolvedValue(st({ ship: 'auto', delivery: { method: 'command', deliver_command: 'd', readback_command: 'r', source: 'toolkit' },
      delivery_source: 'toolkit', delivery_toolkit: true }));
    fireEvent.click(screen.getByTestId('ship-delivery-toolkit'));
    await waitFor(() => expect(clearDelivery).toHaveBeenCalledWith(REPO));
    await waitFor(() => expect(screen.queryByTestId('ship-delivery-person')).toBeNull());
  });

  it('no toolkit delivery to go back to, or a delivery nobody set: no button', async () => {
    status.mockResolvedValue(st({ ship: 'auto', delivery: { method: 'push' }, delivery_source: 'person', delivery_toolkit: false }));
    render(<RepoShip path={REPO} now={NOW} />);
    await screen.findByTestId('ship-repo');
    expect(screen.queryByTestId('ship-delivery-toolkit')).toBeNull();
    cleanup();
    status.mockResolvedValue(st({ ship: 'auto', delivery_source: 'toolkit', delivery_toolkit: true }));
    render(<RepoShip path={REPO} now={NOW} />);
    await screen.findByTestId('ship-repo');
    expect(screen.queryByTestId('ship-delivery-toolkit')).toBeNull();
  });
});
