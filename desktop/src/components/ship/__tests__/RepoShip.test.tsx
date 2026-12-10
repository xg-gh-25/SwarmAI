/**
 * RepoShip: one bound repository's shipping under its Local repositories row.
 *
 * Questions these tests answer, one per view state:
 *  - an unanswered binding with a push remote shows the question, "Yes, ship automatically"
 *    first, and writes nothing until a click; yes grants auto, not now grants off, and
 *    either is remembered so the switch shows from then on;
 *  - the switch shows the grant and writes the opposite on a click; a refused write keeps
 *    the grant and shows the route's message;
 *  - the state line (last pass, landings not pushed yet), the CI reader (empty = GitHub
 *    Actions, Save sends the trimmed text or null) and scanners.ok = false;
 *  - the delivery next to the CI reader: the current method from status, Save with Command
 *    sends both trimmed commands (git push sends none), a refused save shows the route's
 *    reason and keeps the form, and a stored setting that is not valid shows its why;
 *  - a repository the routes do not know, or a daemon without E4's fields, changes nothing.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { CiStatus, ShipDelivery, ShipStatus } from '../../../services/ship';
import { ApiError } from '../../../services/api';

const status = vi.fn<(repo: string) => Promise<ShipStatus>>();
const ciStatus = vi.fn<(repo?: string) => Promise<CiStatus>>();
const setGrant = vi.fn<(repo: string, ship: 'auto' | 'off') => Promise<'auto' | 'off'>>();
const setCiCommand = vi.fn<(repo: string, command: string | null) => Promise<void>>();
const setDelivery = vi.fn<(repo: string, method: 'push' | 'command', d: string | null, r: string | null) => Promise<ShipDelivery>>();
vi.mock('../../../services/ship', () => ({
  shipService: {
    status: (r: string) => status(r), ciStatus: (r?: string) => ciStatus(r),
    setGrant: (r: string, s: 'auto' | 'off') => setGrant(r, s),
    setCiCommand: (r: string, c: string | null) => setCiCommand(r, c),
    setDelivery: (r: string, m: 'push' | 'command', d: string | null, b: string | null) => setDelivery(r, m, d, b),
  },
}));

import { RepoShip } from '../RepoShip';
import { isAnswered } from '../shipState';

const REPO = '/u/code/SwarmAI';
const NOW = Date.parse('2026-12-01T10:00:00Z');
const st = (o: Partial<ShipStatus> = {}): ShipStatus => ({
  repo: REPO, branch: 'main', ship: 'off', last_pass: null, unshipped: [], ...o,
});
const withRemote: CiStatus = { repos: [{ repo: REPO, branch: 'main', key: 'k', remote: 'c'.repeat(40), landings: [], pending: [] }] };

beforeEach(() => {
  localStorage.clear();
  status.mockReset(); ciStatus.mockReset(); setGrant.mockReset(); setCiCommand.mockReset(); setDelivery.mockReset();
  ciStatus.mockResolvedValue(withRemote);
});
afterEach(cleanup);

describe('RepoShip', () => {
  it('an unanswered binding shows the question with yes first, and writes nothing on load', async () => {
    status.mockResolvedValue(st());
    render(<RepoShip path="/u/code/SwarmAI" now={NOW} />);
    const q = await screen.findByTestId('ship-question');
    expect(q.textContent).toContain('Push SwarmAI automatically when a change lands?');
    const buttons = q.querySelectorAll('button');
    expect(buttons[0].textContent).toBe('Yes, ship automatically');
    expect(buttons[0].className).toContain('btn-primary');
    expect(buttons[1].textContent).toBe('Not now');
    expect(ciStatus).toHaveBeenCalledWith(REPO);
    expect(setGrant).not.toHaveBeenCalled();
    expect(screen.queryByTestId('ship-switch')).toBeNull();
  });

  it('no push remote known: no question, the switch (off)', async () => {
    status.mockResolvedValue(st());
    ciStatus.mockResolvedValue({ repos: [{ ...withRemote.repos[0], remote: null }] });
    render(<RepoShip path={REPO} now={NOW} />);
    const sw = await screen.findByTestId('ship-switch');
    expect(sw.getAttribute('aria-checked')).toBe('false');
    expect(screen.getByTestId('ship-state').textContent).toBe('Off: SwarmAI does not push it');
    expect(screen.queryByTestId('ship-question')).toBeNull();
  });

  it('the switch on: last pass, landings not pushed yet, the default CI reader', async () => {
    status.mockResolvedValue(st({ ship: 'auto', last_pass: { at: NOW / 1000 - 300, outcome: 'pushed', pushed: 'abc', why: null },
      unshipped: [{ id: 'l_1', owner: null, state: 'landed', hold: null, at: 1, new: 'b', commits: 1 },
        { id: 'l_2', owner: null, state: 'held', hold: { why: 'x' }, at: 1, new: 'c', commits: 1 }] }));
    render(<RepoShip path={REPO} now={NOW} />);
    const sw = await screen.findByTestId('ship-switch');
    expect(sw.getAttribute('aria-checked')).toBe('true');
    expect(screen.getByTestId('ship-state').textContent).toBe('Pushed 5m ago · 2 landings not pushed yet');
    // a daemon without part E4 stores no CI command: no CI reader control
    expect(screen.queryByTestId('ship-ci-edit')).toBeNull();
    // nor one that does not send delivery: no delivery control, no warning
    expect(screen.queryByTestId('ship-delivery-edit')).toBeNull();
    expect(screen.queryByTestId('ship-delivery-invalid')).toBeNull();
    expect(ciStatus).not.toHaveBeenCalled();
    expect(screen.queryByTestId('ship-scanners')).toBeNull();
  });

  it('scanners.ok = false: says SHIP holds every push, naming the missing programs', async () => {
    status.mockResolvedValue(st({ ship: 'auto', scanners: { ok: false, missing: ['gitleaks', 'trufflehog'] } }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-scanners')).textContent)
      .toBe('SHIP holds every push until these scan programs are available: gitleaks, trufflehog.');
  });

  it('scanners.ok = true, or no scanners field: no warning', async () => {
    status.mockResolvedValue(st({ ship: 'auto', scanners: { ok: true, missing: [] } }));
    render(<RepoShip path={REPO} now={NOW} />);
    await screen.findByTestId('ship-switch');
    expect(screen.queryByTestId('ship-scanners')).toBeNull();
  });

  it('part E4 with no stored command: the CI reader is GitHub Actions', async () => {
    status.mockResolvedValue(st({ ship: 'auto', ci_command: null }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-ci-edit')).textContent).toBe('CI: GitHub Actions');
  });

  it('a stored CI command is shown', async () => {
    status.mockResolvedValue(st({ ship: 'auto', ci_command: 'scripts/ci-status.sh' }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-ci-edit')).textContent).toBe('CI: scripts/ci-status.sh');
  });

  it('unbound: a repository the routes do not know shows nothing', async () => {
    status.mockRejectedValue(new Error('404'));
    const { container } = render(<RepoShip path={REPO} now={NOW} />);
    await waitFor(() => expect(status).toHaveBeenCalled());
    await Promise.resolve();
    expect(container.innerHTML).toBe('');
    expect(ciStatus).not.toHaveBeenCalled();
  });
});

describe('writes', () => {
  it('yes grants auto and the switch shows from then on; not now grants off and is remembered', async () => {
    status.mockResolvedValue(st());
    setGrant.mockResolvedValue('auto');
    const { unmount } = render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-yes'));
    await waitFor(() => expect(screen.getByTestId('ship-switch').getAttribute('aria-checked')).toBe('true'));
    expect(setGrant).toHaveBeenCalledWith(REPO, 'auto');
    unmount();

    localStorage.clear();
    setGrant.mockResolvedValue('off');
    render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-no'));
    await waitFor(() => expect(screen.getByTestId('ship-switch').getAttribute('aria-checked')).toBe('false'));
    expect(setGrant).toHaveBeenLastCalledWith(REPO, 'off');
    cleanup();
    render(<RepoShip path={REPO} now={NOW} />);
    await screen.findByTestId('ship-switch');
    expect(screen.queryByTestId('ship-question')).toBeNull();
  });

  it('the switch writes the opposite grant; a refused write keeps it and shows why, unanswered', async () => {
    status.mockResolvedValue(st({ ship: 'auto' }));
    setGrant.mockResolvedValueOnce('off');
    render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-switch'));
    await waitFor(() => expect(screen.getByTestId('ship-switch').getAttribute('aria-checked')).toBe('false'));
    expect(setGrant).toHaveBeenCalledWith(REPO, 'off');
    expect(isAnswered(REPO)).toBe(true);

    setGrant.mockRejectedValueOnce(Object.assign(new Error('x'), { response: { code: 'X', message: 'granting automatic pushes is for the person' } }));
    fireEvent.click(screen.getByTestId('ship-switch'));
    await screen.findByTestId('ship-error');
    expect(screen.getByTestId('ship-switch').getAttribute('aria-checked')).toBe('false');
  });

  it('a refused answer to the question is not remembered', async () => {
    status.mockResolvedValue(st());
    setGrant.mockRejectedValue(new Error('refused'));
    render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-yes'));
    await screen.findByTestId('ship-error');
    expect(screen.getByTestId('ship-question')).toBeTruthy();
    expect(localStorage.length).toBe(0);
  });

  it('the CI reader: Save sends the trimmed command, an empty field sends null', async () => {
    status.mockResolvedValue(st({ ship: 'auto', ci_command: null }));
    setCiCommand.mockResolvedValue();
    render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-ci-edit'));
    fireEvent.change(screen.getByTestId('ship-ci-input'), { target: { value: '  scripts/ci.sh  ' } });
    expect(setCiCommand).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('ship-ci-save'));
    await waitFor(() => expect(screen.getByTestId('ship-ci-edit').textContent).toBe('CI: scripts/ci.sh'));
    expect(setCiCommand).toHaveBeenCalledWith(REPO, 'scripts/ci.sh');

    fireEvent.click(screen.getByTestId('ship-ci-edit'));
    expect((screen.getByTestId('ship-ci-input') as HTMLInputElement).value).toBe('scripts/ci.sh');
    fireEvent.change(screen.getByTestId('ship-ci-input'), { target: { value: '   ' } });
    fireEvent.click(screen.getByTestId('ship-ci-save'));
    await waitFor(() => expect(screen.getByTestId('ship-ci-edit').textContent).toBe('CI: GitHub Actions'));
    expect(setCiCommand).toHaveBeenLastCalledWith(REPO, null);
  });
});

describe('delivery', () => {
  const CMD: ShipDelivery = { method: 'command', deliver_command: 'tools/deliver.sh', readback_command: 'tools/readback.sh' };

  it('shows the current method from status, next to the CI reader', async () => {
    status.mockResolvedValue(st({ ship: 'auto', ci_command: null, delivery: { method: 'push' } }));
    const { unmount } = render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-delivery-edit')).textContent).toBe('Delivery: git push');
    expect(screen.getByTestId('ship-ci-edit')).toBeTruthy();
    expect(screen.queryByTestId('ship-delivery-invalid')).toBeNull();
    unmount();

    status.mockResolvedValue(st({ ship: 'auto', ci_command: null, delivery: CMD }));
    render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-delivery-edit'));
    expect(screen.queryByTestId('ship-delivery-edit')).toBeNull();
    expect((screen.getByTestId('ship-delivery-method') as HTMLSelectElement).value).toBe('command');
    expect((screen.getByTestId('ship-deliver-input') as HTMLInputElement).value).toBe('tools/deliver.sh');
    expect((screen.getByTestId('ship-readback-input') as HTMLInputElement).value).toBe('tools/readback.sh');
    expect(screen.getByTestId('ship-deliver-hint').textContent).toContain('<description file> <origin>..<tip>');
    expect(screen.getByTestId('ship-readback-hint').textContent).toContain('{state, description, commits}');
    // each hint is the description of its input
    for (const w of ['deliver', 'readback']) {
      const id = screen.getByTestId(`ship-${w}-input`).getAttribute('aria-describedby');
      expect(id && document.getElementById(id)).toBe(screen.getByTestId(`ship-${w}-hint`));
    }
    expect(setDelivery).not.toHaveBeenCalled();
  });

  it('git push: no command inputs; Save with Command sends both trimmed commands', async () => {
    status.mockResolvedValue(st({ ship: 'auto', ci_command: null, delivery: { method: 'push' } }));
    setDelivery.mockResolvedValue(CMD);
    render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-delivery-edit'));
    expect((screen.getByTestId('ship-delivery-method') as HTMLSelectElement).value).toBe('push');
    expect(screen.queryByTestId('ship-deliver-input')).toBeNull();
    fireEvent.change(screen.getByTestId('ship-delivery-method'), { target: { value: 'command' } });
    fireEvent.change(screen.getByTestId('ship-deliver-input'), { target: { value: '  tools/deliver.sh ' } });
    fireEvent.change(screen.getByTestId('ship-readback-input'), { target: { value: ' tools/readback.sh  ' } });
    fireEvent.click(screen.getByTestId('ship-delivery-save'));
    await waitFor(() => expect(screen.getByTestId('ship-delivery-edit').textContent).toBe('Delivery: command (code review)'));
    expect(setDelivery).toHaveBeenCalledWith(REPO, 'command', 'tools/deliver.sh', 'tools/readback.sh');
    expect(screen.queryByTestId('ship-delivery-form')).toBeNull();

    // back to git push: the commands are not sent
    setDelivery.mockResolvedValue({ method: 'push' });
    fireEvent.click(screen.getByTestId('ship-delivery-edit'));
    fireEvent.change(screen.getByTestId('ship-delivery-method'), { target: { value: 'push' } });
    fireEvent.click(screen.getByTestId('ship-delivery-save'));
    await waitFor(() => expect(screen.getByTestId('ship-delivery-edit').textContent).toBe('Delivery: git push'));
    expect(setDelivery).toHaveBeenLastCalledWith(REPO, 'push', null, null);
  });

  it('a refused save shows the route\'s reason and keeps the form and the stored method', async () => {
    status.mockResolvedValue(st({ ship: 'auto', delivery: { method: 'push' } }));
    // the reason the route gave (services/api turns a refusal's detail into the message);
    // the route refuses a setting its checks reject with 409
    setDelivery.mockRejectedValue(new ApiError(
      { code: 'DUPLICATE_RESOURCE', message: 'a command delivery needs both a deliver command and a readback command' }, 409));
    render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-delivery-edit'));
    fireEvent.change(screen.getByTestId('ship-delivery-method'), { target: { value: 'command' } });
    fireEvent.change(screen.getByTestId('ship-deliver-input'), { target: { value: 'tools/deliver.sh' } });
    fireEvent.click(screen.getByTestId('ship-delivery-save'));
    expect((await screen.findByTestId('ship-error')).textContent)
      .toBe('a command delivery needs both a deliver command and a readback command');
    expect(setDelivery).toHaveBeenCalledWith(REPO, 'command', 'tools/deliver.sh', null);
    expect(screen.getByTestId('ship-delivery-form')).toBeTruthy();
    fireEvent.click(screen.getByTestId('ship-delivery-cancel'));
    expect(screen.getByTestId('ship-delivery-edit').textContent).toBe('Delivery: git push');
    expect(screen.queryByTestId('ship-error')).toBeNull();
  });

  it('a stored setting that is not valid shows its why, and the form opens on Command', async () => {
    status.mockResolvedValue(st({ ship: 'auto', delivery: { method: 'invalid', why: 'a command delivery needs both a deliver command and a readback command' } }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-delivery-invalid')).textContent)
      .toBe('The delivery setting is not valid, so SHIP delivers nothing: a command delivery needs both a deliver command and a readback command');
    expect(screen.getByTestId('ship-delivery-edit').textContent).toBe('Delivery: not valid');
    fireEvent.click(screen.getByTestId('ship-delivery-edit'));
    expect((screen.getByTestId('ship-delivery-method') as HTMLSelectElement).value).toBe('command');
    expect((screen.getByTestId('ship-deliver-input') as HTMLInputElement).value).toBe('');
  });

  it('a setting that is not valid with no why says so without a reason', async () => {
    status.mockResolvedValue(st({ ship: 'auto', delivery: { method: 'invalid', why: '' } }));
    render(<RepoShip path={REPO} now={NOW} />);
    expect((await screen.findByTestId('ship-delivery-invalid')).textContent)
      .toBe('The delivery setting is not valid, so SHIP delivers nothing.');
  });

  it('while a save runs, the method and both commands cannot be edited', async () => {
    status.mockResolvedValue(st({ ship: 'auto', delivery: CMD }));
    let done: (d: ShipDelivery) => void = () => {};
    setDelivery.mockReturnValue(new Promise((r) => { done = r; }));
    render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-delivery-edit'));
    fireEvent.click(screen.getByTestId('ship-delivery-save'));
    for (const id of ['ship-delivery-method', 'ship-deliver-input', 'ship-readback-input']) {
      await waitFor(() => expect((screen.getByTestId(id) as HTMLInputElement).disabled).toBe(true));
    }
    done(CMD);
    await waitFor(() => expect(screen.queryByTestId('ship-delivery-form')).toBeNull());
  });

  it('another repository: the open form closes, nothing of the previous one is kept', async () => {
    status.mockResolvedValue(st({ ship: 'auto', delivery: CMD }));
    const { rerender } = render(<RepoShip path={REPO} now={NOW} />);
    fireEvent.click(await screen.findByTestId('ship-delivery-edit'));
    expect(screen.getByTestId('ship-delivery-form')).toBeTruthy();
    status.mockResolvedValue(st({ repo: '/u/code/Other', ship: 'auto', delivery: { method: 'push' } }));
    rerender(<RepoShip path="/u/code/Other" now={NOW} />);
    expect((await screen.findByTestId('ship-delivery-edit')).textContent).toBe('Delivery: git push');
    expect(screen.queryByTestId('ship-delivery-form')).toBeNull();
  });
});
