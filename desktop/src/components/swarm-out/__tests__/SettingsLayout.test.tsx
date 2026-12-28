/**
 * Swarm Out › Settings layout (../home/SettingsView): the line on top says whether work can run and on what, Elastic Workers sits on its
 * own above the machines, and EC2 Hives and SSH machines are one list of cards.
 *
 * Questions: (1) does the verdict count what can take work (Elastic
 * Workers ready, the machines ready, off, and the ones needing the person), say so when nothing
 * can; (2) does the Elastic Workers block come before the machine
 * list, outside it; (3) are EC2 and SSH rows in the one list, each with its name, kind, state
 * and facts, closed; (4) does "Add a machine" offer the two kinds and open the
 * SSH form inside the list; (5) does an opened Hive's drawer hold what it changes and the rare and
 * dangerous actions (Host key, delete), with no "More"?
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within, fireEvent } from '@testing-library/react';
import i18n from '../../../i18n';

const mocks = { get: vi.fn(), elastic: vi.fn(), instances: vi.fn(), ssh: vi.fn() };
vi.mock('../../../services/awsAccount', () => ({
  awsAccountService: {
    get: (...a: unknown[]) => mocks.get(...a), elasticStatus: (...a: unknown[]) => mocks.elastic(...a),
    setElasticStandby: vi.fn(), setFleet: vi.fn(), createDefaultVpc: vi.fn(), permissionTemplate: vi.fn(), check: vi.fn(),
  },
  problemOf: (e: unknown) => ({ kind: 'error', message: String(e) }),
}));
vi.mock('../../../services/hive', async (orig) => ({
  ...(await orig<typeof import('../../../services/hive')>()),
  hiveService: {
    listInstances: (...a: unknown[]) => mocks.instances(...a), listAccounts: vi.fn(async () => []),
    listSsh: (...a: unknown[]) => mocks.ssh(...a), setIdleStop: vi.fn(), addSsh: vi.fn(),
    deleteInstance: vi.fn(), retryInstance: vi.fn(), stopInstance: vi.fn(), startInstance: vi.fn(),
    listAccess: vi.fn(async () => []), addAccess: vi.fn(), revokeAccess: vi.fn(), rotateHostKey: vi.fn(),
  },
}));
vi.mock('../../../services/settings', () => ({
  settingsService: { getAPIConfiguration: vi.fn(async () => ({ hiveIdleStopMinutes: 120 })), updateAPIConfiguration: vi.fn() },
}));
vi.mock('../../../services/tauri', () => ({ isDesktop: () => false }));
vi.mock('../../awsAccount/ConnectAccount', () => ({ default: () => null }));
vi.mock('../../settings/HiveBrains', () => ({ HiveBrains: () => null }));

import { SettingsView } from '../home/SettingsView';
import { forgetSettingsForTests } from '../home/settings/data';

const VIEW = { state: 'connected', account: { account_id: '444455556666', region: 'us-east-1' },
  hive: { state: 'available', counted: 2, instance_type: 'm7g.xlarge', region: 'us-east-1', prices: { 'm7g.xlarge': 119 } } };
const hive = (id: string, status: string, extra: Record<string, unknown> = {}) => ({
  id, name: id, ownerName: null, hiveType: 'my', accountRef: 'swarmai', region: 'us-east-1',
  instanceType: 'm7g.xlarge', ec2InstanceId: 'i-1', ec2PublicIp: null, elasticIpAllocId: null, securityGroupId: null,
  iamRoleName: null, cloudfrontDistId: null, cloudfrontDomain: `${id}.cloudfront.net`, s3Bucket: null, authUser: 'host',
  status, version: '2.6.0', errorMessage: null, createdAt: 't', updatedAt: 't',
  idleStopMinutes: null, idleStopEffective: 120, idleStopSettable: true, ...extra,
});
const ELASTIC = (status: string | null) => ({ host_version: '2.6.0', can_enable: true, reason: null, standby: status !== null,
  standby_last: null, size: null,
  hives: status ? [{ id: 'e1', name: 'elastic', account_ref: 'swarmai', region: 'us-east-1', status, error_message: null,
    runtime_status: 'READY', image_version: '2.6.0', up_to_date: true, open_runs: 0, working: false }] : [] });
const now = Date.now() / 1000;
const SSH = { id: 'm1', name: 'dev-box', status: 'running', reachable: true, cert_valid_until: now + 3600, version: '2.6.0',
  instance_type: 'ssh', error_message: null, tunnel_error: '',
  config: { ssh_host: 'dev.example.com', reaches_private: true, general_tasks: true, mounts: [], mounts_auto: true,
    identity: 'rolesanywhere', not_after: now + 86400, renew_error: null } };

beforeEach(async () => {
  forgetSettingsForTests();
  for (const m of Object.values(mocks)) m.mockReset();
  mocks.get.mockResolvedValue(VIEW);
  mocks.elastic.mockResolvedValue(ELASTIC('ready'));
  mocks.instances.mockResolvedValue([hive('demo', 'running'), hive('explorer', 'stopped')]);
  mocks.ssh.mockResolvedValue([SSH]);
  await i18n.changeLanguage('en');
});

/** Everything read: the cards are there and every running machine's first probe answered. */
const loaded = async () => {
  await waitFor(() => expect(screen.getAllByTestId('so-ssh-row').length).toBeGreaterThan(0));
  await waitFor(() => expect(screen.getAllByTestId('so-hive-row').length).toBeGreaterThan(0));
};

/** The view's first line, and each part of what is under it. */
const verdict = () => [screen.getByTestId('place-title').textContent, ...[...(screen.queryByTestId('so-verdict-parts')?.children ?? [])].map((e) => e.textContent)];

describe('the Settings tab answers first, then lists what runs work', () => {
  it('the sentence counts what can take work, and what needs the person', async () => {
    mocks.ssh.mockResolvedValue([SSH, { ...SSH, id: 'm2', name: 'broken-box', status: 'error', reachable: null, error_message: 'boom' }]);
    const first = render(<SettingsView />);
    await loaded();
    // a running EC2 Hive and a reachable SSH machine are ready; a stopped Hive is off
    await waitFor(() => expect(verdict()).toEqual(['Work can run', 'Elastic Workers and 2 machines are ready', '1 machine is off', '1 machine needs you']));
    first.unmount();
    forgetSettingsForTests();
    mocks.ssh.mockResolvedValue([SSH]);
    render(<SettingsView />);
    await loaded();
    await waitFor(() => expect(verdict()).toEqual(['Work can run', 'Elastic Workers and 2 machines are ready', '1 machine is off']));
  });

  it('a broken machine is counted as needing the person; nothing at all says what to do', async () => {
    mocks.instances.mockResolvedValue([hive('demo', 'error', { errorMessage: 'boom' })]);
    mocks.ssh.mockResolvedValue([]);
    mocks.elastic.mockResolvedValue(ELASTIC(null));
    render(<SettingsView />);
    await waitFor(() => expect(screen.getByTestId('so-verdict').dataset.state).toBe('none'));
    expect(verdict()).toEqual(['Nothing can take work now', '1 machine needs you']);
  });

  it('never "nothing can run" on a guess: an unread SSH list is checking, a failed read says so', async () => {
    mocks.instances.mockResolvedValue([]);
    mocks.elastic.mockResolvedValue(ELASTIC(null));
    let answer: (v: unknown) => void = () => {};
    mocks.ssh.mockImplementation(() => new Promise((r) => { answer = r; }));
    const first = render(<SettingsView />);
    await waitFor(() => expect(mocks.instances).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByTestId('so-verdict').dataset.state).toBe('checking');     // it claims nothing
    answer([SSH]);                                              // its only machine is an SSH one
    await screen.findByTestId('so-ssh-row');
    await waitFor(() => expect(screen.getByTestId('so-verdict').dataset.state).toBe('can'));
    first.unmount();
    forgetSettingsForTests();
    mocks.ssh.mockRejectedValue(new Error('500'));
    render(<SettingsView />);
    await waitFor(() => expect(screen.getByTestId('so-verdict').dataset.state).toBe('unreadable'));
  });

  it('an opened drawer stays open when a poll changes its state; Restart asks first', async () => {
    const { rerender } = render(<SettingsView />);
    await loaded();
    const row = () => screen.getAllByTestId('so-hive-row')[0];
    fireEvent.click(within(row()).getByTestId('so-hive-toggle'));
    expect(within(row()).getByTestId('so-hive-login')).toBeInTheDocument();
    // the fleet poll now finds it unreachable (its tone turns to error): still open
    rerender(<SettingsView fleet={{ hives: [{ name: 'demo', reachable: false }] } as never} />);
    expect(within(row()).getByTestId('so-hive-login')).toBeInTheDocument();
    expect(within(row()).getByTestId('so-hive-unreachable')).toBeInTheDocument();
    within(row()).getByTestId('so-hive-restart').focus();
    fireEvent.click(within(row()).getByTestId('so-hive-restart'));
    // the question has the focus, and gives it back to the button it stood in for
    expect(document.activeElement).toBe(within(row()).getByTestId('so-hive-restart-confirm'));
    fireEvent.click(within(within(row()).getByTestId('so-hive-restart-confirm')).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(document.activeElement).toBe(within(row()).getByTestId('so-hive-restart')));
  });

  it('Elastic Workers is its own block above the machine list; EC2 and SSH share the list', async () => {
    const { rerender } = render(<SettingsView />);
    await loaded();
    const elastic = screen.getByTestId('so-set-elastic');
    const machines = screen.getByTestId('so-set-hives');
    // the Elastic block comes first in the page and is not inside the machine list
    expect(elastic.compareDocumentPosition(machines) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(machines.contains(elastic)).toBe(false);
    expect(within(elastic).getByTestId('so-elastic-switch')).toBeInTheDocument();
    const list = screen.getByTestId('so-hive-list');
    expect(within(list).getAllByTestId('so-hive-row')).toHaveLength(2);
    expect(within(list).getAllByTestId('so-ssh-row')).toHaveLength(1);
    // a row: name, kind, state and one facts line; its address and its settings once opened
    const row = within(list).getAllByTestId('so-hive-row')[0];
    expect(row).toHaveTextContent('demo');
    expect(row).toHaveTextContent('EC2');
    // ready is said once it answered; before that, what its record says
    expect(within(row).getByTestId('so-hive-state')).toHaveTextContent('Running');
    rerender(<SettingsView fleet={{ hives: [{ name: 'demo', status: 'running', reachable: true }] } as never} />);
    expect(within(row).getByTestId('so-hive-state')).toHaveTextContent('Ready');
    expect(within(row).getByTestId('so-hive-facts')).toHaveTextContent('m7g.xlarge');
    expect(within(row).queryByTestId('so-hive-detail')).toBeNull();
    fireEvent.click(within(row).getByTestId('so-hive-toggle'));
    expect(within(row).getByTestId('so-hive-url')).toHaveTextContent('https://demo.cloudfront.net');
  });

  it('a question open under a closed row stays, with its way back, while the row is opened; Escape leaves it', async () => {
    mocks.instances.mockResolvedValue([hive('demo', 'error', { ec2InstanceId: null, errorMessage: 'boom' })]);
    render(<SettingsView />);
    await loaded();
    const row = screen.getByTestId('so-hive-row');
    within(row).getByTestId('so-hive-retry').focus();
    fireEvent.click(within(row).getByTestId('so-hive-retry'));
    const asked = within(row).getByTestId('so-hive-retry-confirm');
    expect(document.activeElement).toBe(asked);
    expect(asked).toHaveAccessibleName(/^Retry cleans up what the failed deploy of demo left/);
    within(row).getByTestId('so-hive-toggle').focus();
    fireEvent.click(within(row).getByTestId('so-hive-toggle'));
    expect(within(row).getByTestId('so-hive-detail')).toBeInTheDocument();
    expect(within(row).getByTestId('so-hive-retry-confirm')).toBe(asked);
    expect(document.activeElement).toBe(within(row).getByTestId('so-hive-toggle'));
    fireEvent.click(within(row).getByTestId('so-hive-toggle'));
    expect(within(row).queryByTestId('so-hive-detail')).toBeNull();
    expect(within(row).getByTestId('so-hive-retry-confirm')).toBe(asked);
    asked.focus();
    fireEvent.keyDown(asked, { key: 'Escape' });
    expect(within(row).queryByTestId('so-hive-retry-confirm')).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(within(row).getByTestId('so-hive-retry')));
  });

  it('a Hive that is off cannot be restarted, and says why', async () => {
    render(<SettingsView />);
    await loaded();
    const row = screen.getAllByTestId('so-hive-row')[1];
    fireEvent.click(within(row).getByTestId('so-hive-toggle'));
    expect(within(row).getByTestId('so-hive-restart')).toBeDisabled();
    expect(within(row).getByTestId('so-hive-restart').title).toBe('It is not running, so it cannot be restarted');
  });

  it('"Add a machine" offers the two kinds, and the SSH form opens inside the list', async () => {
    render(<SettingsView />);
    await loaded();
    expect(screen.queryByTestId('so-ssh-form')).toBeNull();
    fireEvent.click(screen.getByTestId('so-machine-add'));
    expect(screen.getByTestId('so-add-ec2')).toHaveTextContent('119');       // the EC2 choice names its cost
    fireEvent.click(screen.getByTestId('so-ssh-add'));
    expect(within(screen.getByTestId('so-hive-list')).getByTestId('so-ssh-form')).toBeInTheDocument();
    // the button that opened it closes it
    fireEvent.click(screen.getByTestId('so-machine-add'));
    expect(screen.queryByTestId('so-ssh-form')).toBeNull();
  });

  it('an opened Hive drawer holds what it changes, its version, the Host key and delete; no More', async () => {
    render(<SettingsView />);
    await loaded();
    const row = screen.getAllByTestId('so-hive-row')[0];
    fireEvent.click(within(row).getByTestId('so-hive-toggle'));
    const detail = within(row).getByTestId('so-hive-detail');
    expect(within(detail).getByTestId('so-hive-idle-row')).toBeInTheDocument();
    expect(within(detail).getByTestId('so-hive-login')).toBeInTheDocument();
    expect(within(row).queryByTestId('so-hive-more')).toBeNull();
    for (const id of ['so-hive-version', 'hive-access-rotate', 'so-hive-delete']) {
      expect(within(detail).getByTestId(id)).toBeInTheDocument();
    }
    // what acts is a button with its own name; what cannot be undone says so by its colour
    expect(within(detail).getByRole('button', { name: 'Delete this Hive' })).toHaveAttribute('data-danger');
    expect(within(detail).getByRole('button', { name: 'Restart' })).toBeEnabled();
    expect(row.querySelector('button button')).toBeNull();
  });
});
