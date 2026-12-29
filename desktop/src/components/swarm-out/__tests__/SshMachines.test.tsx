/**
 * Swarm Out › settings › SSH machines (../home/settings/SshMachines; design
 * 2026-11-24-swarm-out-ssh-machine §8).
 *
 * Questions: (1) does each machine show the one thing that decides whether it takes tasks
 * (running, certificate expired with a renew line that names no command, unreachable with
 * ssh's error, an install error with its retry); (2) does adding one ask for the host only and
 * send only it, after saying that tasks there run as the person (the AWS profile and the
 * directories are found on the machine); (3) does an opened drawer hold the switches, the
 * version and delete, and the machine's AWS identity only when it could not renew itself;
 * (4) does an expired certificate open a shell on the machine (`ssh <host>`, copied where there
 * is no terminal), with no command to set, and are the rows read again until the new
 * certificate shows?
 */
import { useState } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, render, screen, fireEvent, waitFor, within } from '@testing-library/react';

const mocks = { list: vi.fn(), add: vi.fn(), retry: vi.fn(), options: vi.fn(), remove: vi.fn() };
vi.mock('../../../services/hive', async (orig) => ({
  ...(await orig<typeof import('../../../services/hive')>()),
  hiveService: {
    listSsh: (...a: unknown[]) => mocks.list(...a), addSsh: (...a: unknown[]) => mocks.add(...a),
    retrySsh: (...a: unknown[]) => mocks.retry(...a), setSshOptions: (...a: unknown[]) => mocks.options(...a),
    removeSsh: (...a: unknown[]) => mocks.remove(...a),
  },
}));
vi.mock('../../settings/HiveBrains', () => ({ HiveBrains: () => null }));
const desktop = { on: true };
vi.mock('../../../services/tauri', () => ({ isDesktop: () => desktop.on }));
const copied = vi.fn(async (_: string) => true);
vi.mock('../../../utils/clipboard', () => ({ copyToClipboard: (s: string) => copied(s) }));

import { SshMachinesSection } from '../home/settings/SshMachines';
import { forgetSettingsForTests } from '../home/settings/data';
import { sshCommand } from '../home/settings/machineState';
import { TERMINAL_RUN_EVENT } from '../../common/settingsEvents';

const now = Date.now() / 1000;
const base = {
  version: '2.5.5', instance_type: 'x86_64 · 4 vCPU · 15 GB', error_message: null, tunnel_error: '',
  config: { ssh_host: 'dev-dsk.example.com', reaches_private: true, general_tasks: true,
    mounts: ['/apollo:ro', '/workplace'], mounts_auto: true,
    identity: 'rolesanywhere' as string | null, not_after: now + 20 * 86400 as number | null, renew_error: null as string | null },
};
const MACHINES = [
  { ...base, id: 'm1', name: 'ok-box', status: 'running', reachable: true, cert_valid_until: now + 6 * 3600 },
  { ...base, id: 'm2', name: 'expired-box', status: 'running', reachable: true, cert_valid_until: now - 60 },
  { ...base, id: 'm3', name: 'gone-box', status: 'running', reachable: false, cert_valid_until: null, tunnel_error: 'Permission denied (publickey).' },
  { ...base, id: 'm4', name: 'broken-box', status: 'error', reachable: null, cert_valid_until: null, error_message: 'image: docker did not build',
    config: { ...base.config, identity: null, not_after: null } },
  { ...base, id: 'm5', name: 'old-box', status: 'running', reachable: true, cert_valid_until: null,
    config: { ...base.config, not_after: now - 60, renew_error: 'AccessDenied' } },
];

beforeEach(() => {
  forgetSettingsForTests();                 // each case starts from an empty tab
  Object.values(mocks).forEach((m) => m.mockReset());
  mocks.list.mockResolvedValue(MACHINES);
  mocks.add.mockResolvedValue(undefined);
  mocks.options.mockResolvedValue(undefined);
  mocks.remove.mockResolvedValue([]);
  mocks.retry.mockResolvedValue(undefined);
  desktop.on = true;
  copied.mockClear();
});

const row = (name: string) => screen.getAllByTestId('so-ssh-row').find((r) => r.textContent?.includes(name))!;

describe('SSH machines section', () => {
  it('renders ssh machines section', async () => {
    const onError = vi.fn();
    // the page's "Add a machine" opens the form
    const Page = () => { const [on, set] = useState(false); return <><button type="button" data-testid="so-ssh-add" onClick={() => set(true)} /><SshMachinesSection onError={onError} adding={on} onAddingChange={set} /></>; };
    render(<Page />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(5));
    expect(row('ok-box').dataset.tone).toBe('ok');
    // an expired certificate is the one thing to do, shown without opening the row
    expect(row('expired-box').dataset.tone).toBe('error');
    const renew = within(row('expired-box')).getByTestId('so-ssh-renew').textContent ?? '';
    expect(renew).toMatch(/SSH/);
    expect(renew).not.toMatch(/mwinit/);
    // unreachable: ssh's own error, in its strip
    expect(row('gone-box').dataset.tone).toBe('error');
    expect(within(row('gone-box')).queryByTestId('so-ssh-detail')).toBeNull();   // its strip, with the drawer closed
    expect(within(row('gone-box')).getByTestId('so-ssh-tunnel').textContent).toContain('Permission denied');
    // an install error: its reason and a retry
    expect(within(row('broken-box')).queryByTestId('so-ssh-detail')).toBeNull();   // its strip, with the drawer closed
    expect(within(row('broken-box')).getByTestId('so-ssh-error').textContent).toContain('image:');
    fireEvent.click(within(row('broken-box')).getByTestId('so-ssh-retry'));
    await waitFor(() => expect(mocks.retry).toHaveBeenCalledWith('m4'));

    // its switches and delete reach the backend; its AWS identity renews itself, so it is said
    // only where it ended or could not be renewed
    fireEvent.click(within(row('ok-box')).getByTestId('so-ssh-toggle'));
    expect(within(row('ok-box')).queryByTestId('so-ssh-aws-identity')).toBeNull();
    expect(within(row('ok-box')).getByTestId('so-ssh-version')).toHaveTextContent('2.5.5');
    fireEvent.click(within(row('old-box')).getByTestId('so-ssh-toggle'));
    expect(within(row('old-box')).getByTestId('so-ssh-aws-identity')).toHaveTextContent(/expired/);
    expect(within(row('old-box')).getByTestId('so-ssh-renew-error')).toHaveTextContent('AccessDenied');
    fireEvent.click(within(row('ok-box')).getByTestId('so-ssh-private'));
    await waitFor(() => expect(mocks.options).toHaveBeenCalledWith('m1', { reaches_private: false }));
    fireEvent.click(within(row('ok-box')).getByTestId('so-ssh-general'));
    await waitFor(() => expect(mocks.options).toHaveBeenCalledWith('m1', { general_tasks: false }));
    fireEvent.click(within(row('ok-box')).getByTestId('so-ssh-delete'));
    fireEvent.click(within(row('ok-box')).getByTestId('so-ssh-delete-go'));
    await waitFor(() => expect(mocks.remove).toHaveBeenCalledWith('m1'));

    // adding one: the identity note is shown, the host is the one field and the one thing sent
    fireEvent.click(screen.getByTestId('so-ssh-add'));
    const form = screen.getByTestId('so-ssh-form');
    expect(screen.getByTestId('so-ssh-identity')).toBeTruthy();
    expect(within(form).getAllByRole('textbox')).toHaveLength(1);
    expect(within(form).queryAllByRole('checkbox')).toHaveLength(0);
    expect((screen.getByTestId('so-ssh-add-go') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByTestId('so-ssh-host'), { target: { value: ' dev-dsk-2.example.com ' } });
    fireEvent.click(screen.getByTestId('so-ssh-add-go'));
    await waitFor(() => expect(mocks.add).toHaveBeenCalledWith({ ssh_host: 'dev-dsk-2.example.com' }));
    expect(onError).not.toHaveBeenCalledWith(expect.stringMatching(/./));
  });
});

describe('removing a machine', () => {
  const removeIt = async (left: object[]) => {
    mocks.remove.mockResolvedValue(left);
    const view = render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(5));
    fireEvent.click(within(row('ok-box')).getByTestId('so-ssh-toggle'));
    fireEvent.click(within(row('ok-box')).getByTestId('so-ssh-delete'));
    mocks.list.mockResolvedValue(MACHINES.slice(1));
    fireEvent.click(within(row('ok-box')).getByTestId('so-ssh-delete-go'));
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(4));
    return view;
  };

  it('says what could not be cleared, each with its name and why, until it was read', async () => {
    const view = await removeIt([
      { part: 'machine', name: 'swarmai-hive-ok-box', why: 'timed out' },
      { part: 'aws_profile', name: 'swarmai-hive-ok-box', why: 'AccessDenied' },
      { part: 'aws_role', name: 'SwarmAI-Hive-ok-box', why: 'Throttled' },
    ]);
    const said = screen.getByTestId('so-ssh-left').textContent;
    expect(said).toContain('ok-box is no longer listed here');
    expect(said).toContain('AWS profile swarmai-hive-ok-box (timed out)');
    expect(said).toContain('Roles Anywhere profile swarmai-hive-ok-box (AccessDenied)');
    expect(said).toContain('IAM role SwarmAI-Hive-ok-box (Throttled)');
    // the view left and opened again: the machine is gone, so only this can still say it
    view.unmount();
    render(<SshMachinesSection onError={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('so-ssh-left-close'));
    expect(screen.queryByTestId('so-ssh-left')).toBeNull();
  });

  it('a removal that ends after the view was opened again is said there, beside an earlier one', async () => {
    const first = await removeIt([{ part: 'aws_role', name: 'SwarmAI-Hive-ok-box', why: 'Throttled' }]);
    let end: (left: object[]) => void = () => {};
    mocks.remove.mockReturnValue(new Promise((yes) => { end = yes; }));
    fireEvent.click(within(row('old-box')).getByTestId('so-ssh-toggle'));
    fireEvent.click(within(row('old-box')).getByTestId('so-ssh-delete'));
    fireEvent.click(within(row('old-box')).getByTestId('so-ssh-delete-go'));
    first.unmount();
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(4));
    expect(screen.getAllByTestId('so-ssh-left')).toHaveLength(1);
    mocks.list.mockResolvedValue(MACHINES.slice(1, 4));
    await act(async () => { end([{ part: 'aws_role', name: 'SwarmAI-Hive-old-box', why: 'Throttled' }]); });
    expect(screen.getAllByTestId('so-ssh-left').map((x) => /SwarmAI-Hive-(\S+)/.exec(x.textContent ?? '')?.[1])).toEqual(['ok-box', 'old-box']);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(3));      // and its row is gone
  });

  it('says nothing when all of it was cleared', async () => {
    await removeIt([]);
    expect(screen.queryByTestId('so-ssh-left')).toBeNull();
  });
});

describe('renewing an expired certificate from here', () => {
  it('builds the ssh command, an unusual host quoted as one word', () => {
    expect(sshCommand('me@box')).toBe('ssh me@box');
    expect(sshCommand('a b')).toBe("ssh 'a b'");
  });

  it('types the command into the terminal, then reads the rows again until the new certificate shows', async () => {
    const expired = MACHINES[1];
    mocks.list.mockResolvedValue([expired]);
    const runs: Array<{ command: string; title: string }> = [];
    const onRun = (e: Event) => runs.push((e as CustomEvent).detail);
    window.addEventListener(TERMINAL_RUN_EVENT, onRun);
    try {
      render(<SshMachinesSection onError={vi.fn()} />);
      const go = await screen.findByTestId('so-ssh-renew-go');
      expect(within(screen.getByTestId('so-ssh-renew-box')).queryAllByRole('textbox')).toHaveLength(0);
      expect(screen.queryByTestId('so-ssh-renew-check')).toBeNull();
      fireEvent.click(go);
      expect(runs).toEqual([{ command: 'ssh dev-dsk.example.com', title: 'expired-box' }]);
      expect(screen.getByTestId('so-ssh-renew-started')).toBeTruthy();
      // watched: read again by itself, and once the machine has the new certificate it is ok
      const calls = mocks.list.mock.calls.length;
      mocks.list.mockResolvedValue([{ ...expired, cert_valid_until: Date.now() / 1000 + 43200 }]);
      await waitFor(() => expect(mocks.list.mock.calls.length).toBeGreaterThan(calls), { timeout: 4500 });
      await waitFor(() => expect(row('expired-box').dataset.tone).toBe('ok'));
      expect(screen.queryByTestId('so-ssh-renew-go')).toBeNull();
    } finally {
      window.removeEventListener(TERMINAL_RUN_EVENT, onRun);
    }
  });

  it('where there is no terminal, the command is copied', async () => {
    desktop.on = false;
    const runs: unknown[] = [];
    const onRun = (e: Event) => runs.push(e);
    window.addEventListener(TERMINAL_RUN_EVENT, onRun);
    try {
      render(<SshMachinesSection onError={vi.fn()} />);
      const box = await waitFor(() => within(row('expired-box')).getByTestId('so-ssh-renew-box'));
      fireEvent.click(within(box).getByTestId('so-ssh-renew-go'));
      await waitFor(() => expect(copied).toHaveBeenCalledWith('ssh dev-dsk.example.com'));
      expect(runs).toHaveLength(0);
    } finally {
      window.removeEventListener(TERMINAL_RUN_EVENT, onRun);
    }
  });
});
