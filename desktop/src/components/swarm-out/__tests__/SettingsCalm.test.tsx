/**
 * Swarm Out › Settings, the calm layout (../home/SettingsView): the account id as AWS
 * writes it, the Elastic AgentCore Runtime card, one row per machine under "Remote Cloud EC2"
 * with one facts line, its address once opened, an attention strip only when the machine needs
 * something, the Brains summary and every setting in a closed drawer; the defaults for a new
 * machine only inside the add-machine flow.
 *
 * Questions: (1) is the account id its 12 digits with no spaces; (2) with every machine fine and
 * work able to run, does the line on top say it can, with no attention strip and no open row, does an
 * opened SSH row show `ssh <host>` whole, copy exactly it and type exactly it into a terminal, and does
 * an EC2 row show its address with copy and open; (3) does a certificate ending within the
 * warning window put an attention strip with its renew action and an amber edge on that row
 * only; (4) does the drawer hold the three short task switches (the same API calls as before),
 * the AWS identity line, folders, spec and remove, with no "More"; (5) does "Add a machine" show
 * the two options, the EC2 one with the defaults line, and no defaults section outside it;
 * (6) is the Elastic card's lead the microVM sentence; (7) does the Hive web build offer only copy;
 * (8) does every state that needs the person say so without the drawer, and nothing it said
 * before get lost (ssh's error behind another strip, PID exhaustion without its numbers, the
 * missing-certificate why); does a strip's restart confirm in the drawer, and does closing the
 * drawer drop a pending confirm?
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within, fireEvent } from '@testing-library/react';
import i18n from '../../../i18n';

const mocks = { get: vi.fn(), elastic: vi.fn(), instances: vi.fn(), ssh: vi.fn(), options: vi.fn(), open: vi.fn(), stop: vi.fn(), start: vi.fn() };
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
    listSsh: (...a: unknown[]) => mocks.ssh(...a), setSshOptions: (...a: unknown[]) => mocks.options(...a),
    setIdleStop: vi.fn(), addSsh: vi.fn(), removeSsh: vi.fn(), retrySsh: vi.fn(), updateSsh: vi.fn(), setAlias: vi.fn(),
    deleteInstance: vi.fn(), retryInstance: vi.fn(), stopInstance: (...a: unknown[]) => mocks.stop(...a), startInstance: (...a: unknown[]) => mocks.start(...a),
    listAccess: vi.fn(async () => []), addAccess: vi.fn(), revokeAccess: vi.fn(), rotateHostKey: vi.fn(),
  },
}));
vi.mock('../../../services/settings', () => ({
  settingsService: { getAPIConfiguration: vi.fn(async () => ({ hiveIdleStopMinutes: 120 })), updateAPIConfiguration: vi.fn() },
}));
const desktop = { on: true };
vi.mock('../../../services/tauri', () => ({ isDesktop: () => desktop.on }));
const copied = vi.fn(async (_: string) => true);
vi.mock('../../../utils/clipboard', () => ({ copyToClipboard: (s: string) => copied(s) }));
vi.mock('../../../utils/openExternal', () => ({ openExternal: async (u: string) => mocks.open(u) }));
vi.mock('../../awsAccount/ConnectAccount', () => ({ default: () => null }));
vi.mock('../../settings/HiveBrains', () => ({ HiveBrains: () => null }));

import { SettingsView } from '../home/SettingsView';
import { forgetSettingsForTests } from '../home/settings/data';
import { TERMINAL_RUN_EVENT } from '../../common/settingsEvents';

const now = Date.now() / 1000;
const VIEW = { state: 'connected', account: { account_id: '444455556666', region: 'us-east-1' },
  hive: { state: 'available', counted: 1, instance_type: 'm7g.2xlarge', region: 'us-east-1', prices: { 'm7g.2xlarge': 238 } } };
const ELASTIC = { host_version: '2.6.0', can_enable: true, reason: null, standby: true, standby_last: null, size: null,
  hives: [{ id: 'e1', name: 'elastic', account_ref: 'swarmai', region: 'us-east-1', status: 'ready', error_message: null,
    runtime_status: 'READY', image_version: '2.6.0', up_to_date: true, open_runs: 0, working: false }] };
const HIVE = {
  id: 'h1', name: 'hive-a', alias: null, ownerName: null, hiveType: 'my', accountRef: 'swarmai', region: 'us-east-1',
  instanceType: 'm7g.2xlarge', ec2InstanceId: 'i-1', ec2PublicIp: null, elasticIpAllocId: null, securityGroupId: null,
  iamRoleName: null, cloudfrontDistId: null, cloudfrontDomain: 'hive-a.example.cloudfront.net', s3Bucket: null, authUser: 'host',
  status: 'running', version: '2.6.0', errorMessage: null, createdAt: 't', updatedAt: 't',
  idleStopMinutes: null, idleStopEffective: 120, idleStopSettable: true,
};
const ssh = (id: string, name: string, host: string, over: Record<string, unknown> = {}) => ({
  id, name, alias: null, status: 'running', reachable: true, cert_valid_until: now + 8 * 3600, version: '2.6.0',
  instance_type: 'x86_64 · 4 vCPU · 15 GB', error_message: null, tunnel_error: '', free_gb: 40, blocked: null,
  config: { ssh_host: host, reaches_private: true, general_tasks: true, mounts: ['/workplace'],
    mounts_auto: true, identity: 'rolesanywhere', not_after: now + 20 * 86400, renew_error: null },
  ...over,
});
const BOX1 = ssh('m1', 'dev-box-1', 'dev-box-1.example.com', { alias: 'Box 1' });
const BOX2 = ssh('m2', 'dev-box-2', 'dev-box-2.example.com');

beforeEach(async () => {
  forgetSettingsForTests();
  for (const m of Object.values(mocks)) m.mockReset();
  mocks.get.mockResolvedValue(VIEW);
  mocks.elastic.mockResolvedValue(ELASTIC);
  mocks.instances.mockResolvedValue([HIVE]);
  mocks.ssh.mockResolvedValue([BOX1, BOX2]);
  mocks.options.mockResolvedValue(undefined);
  copied.mockClear();
  desktop.on = true;
  await i18n.changeLanguage('en');
});

const loaded = async () => {
  await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(2));
  await screen.findByTestId('so-hive-row');
  await waitFor(() => expect(screen.getByTestId('so-account-id-value')).toBeInTheDocument());
};
/** The row of the machine of that raw name: said when it has no alias, else on the name's hover. */
const sshCard = (name: string) => screen.getAllByTestId('so-ssh-row').find((r) => { const n = within(r).getByTestId('so-machine-name'); return n.textContent === name || n.title === name; })!;

describe('the calm Settings view', () => {
  it('shows the account id as AWS writes it: 12 digits, no spaces', async () => {
    render(<SettingsView />);
    await loaded();
    expect(screen.getByTestId('so-account-id-value').textContent).toBe('444455556666');
  });

  it('all fine: it says work can run, no strip, rows closed; opened, the command bars say and do exactly the command', async () => {
    render(<SettingsView />);
    await loaded();
    await waitFor(() => expect(screen.getByTestId('so-verdict-parts')).toHaveTextContent('Elastic Workers and 3 machines are ready'));
    expect(screen.getByTestId('place-title').textContent).toBe('Work can run');
    expect(screen.queryAllByTestId('so-attention')).toHaveLength(0);
    expect(screen.queryByTestId('so-ssh-detail')).toBeNull();
    expect(screen.queryByTestId('so-hive-detail')).toBeNull();
    for (const t of screen.getAllByTestId('so-ssh-toggle')) expect(t.getAttribute('aria-expanded')).toBe('false');
    // the shown name is the alias, with its kind first in the line under it
    expect(within(sshCard('dev-box-1')).getByTestId('so-machine-name').textContent).toBe('Box 1');
    expect(within(sshCard('dev-box-1')).getByTestId('so-ssh-facts').textContent).toMatch(/^SSH/);
    expect(screen.queryByTestId('so-ssh-command')).toBeNull();
    for (const b of [...screen.getAllByTestId('so-ssh-toggle'), screen.getByTestId('so-hive-toggle')]) fireEvent.click(b);
    const card = sshCard('dev-box-1');
    expect(within(card).getByTestId('so-machine-raw').textContent).toBe('dev-box-1');
    expect(within(card).getByTestId('so-ssh-command').textContent).toBe('ssh dev-box-1.example.com');
    const runs: Array<{ command: string; title: string }> = [];
    const onRun = (e: Event) => runs.push((e as CustomEvent).detail);
    window.addEventListener(TERMINAL_RUN_EVENT, onRun);
    try {
      fireEvent.click(within(card).getByTestId('so-ssh-connect'));
    } finally { window.removeEventListener(TERMINAL_RUN_EVENT, onRun); }
    expect(runs).toEqual([{ command: 'ssh dev-box-1.example.com', title: 'Box 1' }]);
    fireEvent.click(within(card).getByTestId('so-ssh-copy'));
    await waitFor(() => expect(copied).toHaveBeenCalledWith('ssh dev-box-1.example.com'));
    expect(within(sshCard('dev-box-2')).getByTestId('so-ssh-command').textContent).toBe('ssh dev-box-2.example.com');
    expect(within(card).getByTestId('so-ssh-facts-spec').textContent).toBe('4 vCPU · 15 GB');
    // one facts line: free disk, the certificate's end
    const facts = within(card).getByTestId('so-ssh-facts').textContent ?? '';
    expect(facts).toContain('40 GB free');
    // the time alone today, with its date once it ends after midnight (settings/machineState clock)
    expect(facts).toMatch(/SSH certificate until (\d\d?\/\d\d? )?\d\d:\d\d/);
    // an EC2 card: its address with copy and open
    const hive = screen.getByTestId('so-hive-row');
    expect(within(hive).getByTestId('so-hive-url').textContent).toBe('https://hive-a.example.cloudfront.net');
    fireEvent.click(within(hive).getByTestId('so-hive-url-copy'));
    await waitFor(() => expect(copied).toHaveBeenCalledWith('https://hive-a.example.cloudfront.net'));
    fireEvent.click(within(hive).getByTestId('so-hive-url-open'));
    expect(mocks.open).toHaveBeenCalledWith('https://hive-a.example.cloudfront.net');
    expect(within(hive).getByTestId('so-hive-facts')).toHaveTextContent('m7g.2xlarge');
  });

  it('a certificate ending within the warning window: a strip with its renew and an amber edge, on that row only', async () => {
    mocks.ssh.mockResolvedValue([BOX1, { ...BOX2, cert_valid_until: now + 20 * 60 }]);
    render(<SettingsView />);
    await loaded();
    const soon = sshCard('dev-box-2');
    // it still takes tasks: ready, in the colour of what is to be done soon
    expect(within(soon).getByTestId('so-ssh-state')).toHaveTextContent('Ready');
    expect(within(soon).getByTestId('so-ssh-state').dataset.hue).toBe('soon');
    const strip = within(soon).getByTestId('so-attention');
    expect(within(strip).getByTestId('so-ssh-renew-go')).toBeInTheDocument();
    expect(soon.dataset.attention).toBe('attention');
    expect(within(soon).getByTestId('so-ssh-facts-cert').dataset.warn).toBe('true');
    // opened, what it needs stays first
    fireEvent.click(within(soon).getByTestId('so-ssh-toggle'));
    expect(within(soon).getAllByTestId('so-attention')).toHaveLength(1);
    expect(within(soon).getByTestId('so-attention').compareDocumentPosition(within(soon).getByTestId('so-ssh-detail')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(sshCard('dev-box-1')).queryByTestId('so-attention')).toBeNull();
    expect(sshCard('dev-box-1').dataset.attention).toBeUndefined();
    expect(within(screen.getByTestId('so-hive-row')).queryByTestId('so-attention')).toBeNull();
  });

  it('the drawer holds the two task switches, the version and remove, and nothing that only reports', async () => {
    render(<SettingsView />);
    await loaded();
    const card = sshCard('dev-box-1');
    fireEvent.click(within(card).getByTestId('so-ssh-toggle'));
    const drawer = within(card).getByTestId('so-ssh-detail');
    const label = (id: string) => within(drawer).getByTestId(id).closest('label')!;
    expect(label('so-ssh-private')).toHaveTextContent(/^Private network tasks$/);
    expect(within(drawer).getByRole('switch', { name: 'Private network tasks' })).toHaveAttribute('aria-checked', 'true');
    expect(label('so-ssh-general')).toHaveTextContent(/^Tasks without the private network$/);
    // the long explanation moved to the title
    expect(label('so-ssh-private').getAttribute('title')).toBe(i18n.t('swarmOut.ssh.reachesPrivate'));
    fireEvent.click(within(drawer).getByTestId('so-ssh-private'));
    await waitFor(() => expect(mocks.options).toHaveBeenCalledWith('m1', { reaches_private: false }));
    fireEvent.click(within(drawer).getByTestId('so-ssh-general'));
    await waitFor(() => expect(mocks.options).toHaveBeenCalledWith('m1', { general_tasks: false }));
    expect(within(drawer).getAllByRole('switch')).toHaveLength(2);
    expect(within(drawer).getByTestId('so-ssh-version')).toHaveTextContent('2.6.0');
    for (const id of ['so-ssh-aws-identity', 'so-ssh-mounts', 'so-hive-pids-line']) {
      expect(within(drawer).queryByTestId(id)).toBeNull();
    }
    expect(within(drawer).getByTestId('so-ssh-delete')).toBeInTheDocument();
    expect(within(card).queryByTestId('so-ssh-more')).toBeNull();
    expect(screen.queryByText('More')).toBeNull();
    // the remove confirmation names the alias with the raw name
    fireEvent.click(within(drawer).getByTestId('so-ssh-delete'));
    expect(within(card).getByTestId('so-ssh-delete-confirm')).toHaveTextContent('Box 1 (dev-box-1)');
  });

  it('"Add a machine" shows the two options, the EC2 one with the defaults; no defaults section outside it', async () => {
    render(<SettingsView />);
    await loaded();
    expect(screen.queryByTestId('so-set-rules')).toBeNull();
    expect(screen.queryByTestId('so-defaults-line')).toBeNull();
    fireEvent.click(screen.getByTestId('so-machine-add'));
    const choose = screen.getByTestId('so-machine-choose');
    const ec2 = within(choose).getByTestId('so-add-ec2');
    expect(within(ec2).getByTestId('so-defaults-line').textContent).toBe('Defaults: m7g.2xlarge · Stops after 2 h idle · us-east-1');
    expect(within(ec2).getByTestId('so-hive-add')).toBeInTheDocument();
    expect(ec2).toHaveTextContent('238');
    expect(within(choose).getByTestId('so-ssh-add')).toBeInTheDocument();
    fireEvent.click(within(ec2).getByTestId('so-defaults-edit'));
    expect(within(ec2).getByTestId('so-defaults-form')).toBeInTheDocument();
  });

  it('the Elastic card says what each run is; the sections carry their new names', async () => {
    render(<SettingsView />);
    await loaded();
    const elastic = screen.getByTestId('so-set-elastic');
    expect(within(elastic).getAllByRole('heading').map((h) => h.textContent)).toEqual(['Elastic AgentCore Runtime', 'Elastic Workers']);
    // the view's one tinted card
    expect([...document.querySelectorAll('.lk-focus')].map((e) => (e as HTMLElement).dataset.testid)).toEqual(['so-elastic-row']);
    expect(within(elastic).getByTestId('so-elastic-lead').textContent)
      .toBe('Each task runs in its own AgentCore Runtime microVM, released when it ends · pay per use');
    expect(within(screen.getByTestId('so-set-hives')).getByRole('heading')).toHaveTextContent('Remote Cloud EC2');
    await i18n.changeLanguage('zh');
    await waitFor(() => expect(within(screen.getByTestId('so-set-elastic')).getByTestId('so-elastic-lead').textContent)
      .toBe('每个任务起一个 AgentCore Runtime microVM，跑完即释放 · 按用量计费'));
    expect(within(screen.getByTestId('so-set-hives')).getByRole('heading')).toHaveTextContent('Remote Cloud EC2');
    expect(within(screen.getByTestId('so-set-elastic')).getAllByRole('heading')[0]).toHaveTextContent('弹性AgentCore Runtime');
  });

  it('the Hive web build offers only copy beside the command', async () => {
    desktop.on = false;
    render(<SettingsView />);
    await loaded();
    const card = sshCard('dev-box-1');
    fireEvent.click(within(card).getByTestId('so-ssh-toggle'));
    expect(within(card).getByTestId('so-ssh-copy')).toBeInTheDocument();
    expect(within(card).queryByTestId('so-ssh-connect')).toBeNull();
  });

  it('a machine with no host shows no command', async () => {
    mocks.ssh.mockResolvedValue([{ ...BOX1, config: { ...BOX1.config, ssh_host: null } }, BOX2]);
    render(<SettingsView />);
    await loaded();
    for (const b of screen.getAllByTestId('so-ssh-toggle')) fireEvent.click(b);
    expect(within(sshCard('dev-box-1')).queryByTestId('so-ssh-command')).toBeNull();
    expect(within(sshCard('dev-box-2')).getByTestId('so-ssh-command')).toBeInTheDocument();
  });

  it('an unreachable Hive: its strip restarts it through the drawer confirm; closing the drawer drops it', async () => {
    mocks.stop.mockResolvedValue(undefined);
    mocks.start.mockResolvedValue(undefined);
    const fleet = { running: 1, hives: [{ name: 'hive-a', status: 'running', region: 'us-east-1', version: '2.6.0',
      instance_type: null, reachable: false, streaming: 0, saturated: false, memory_percent: 10, carrier: 'ec2' as const }] };
    render(<SettingsView fleet={fleet} />);
    await loaded();
    const hive = screen.getByTestId('so-hive-row');
    expect(hive.dataset.attention).toBe('error');
    expect(within(hive).queryByTestId('so-hive-detail')).toBeNull();
    fireEvent.click(within(within(hive).getByTestId('so-hive-unreachable')).getByTestId('so-hive-fail-restart'));
    expect(within(hive).getByTestId('so-hive-restart-confirm')).toBeInTheDocument();
    expect(within(hive).getByTestId('so-hive-toggle').getAttribute('aria-expanded')).toBe('true');
    // the toggle closes it, and the confirm with it
    fireEvent.click(within(hive).getByTestId('so-hive-toggle'));
    expect(within(hive).queryByTestId('so-hive-detail')).toBeNull();
    fireEvent.click(within(hive).getByTestId('so-hive-fail-restart'));
    fireEvent.click(within(hive).getByTestId('so-hive-restart-go'));
    await waitFor(() => expect(mocks.start).toHaveBeenCalledWith('h1'));
    expect(mocks.stop).toHaveBeenCalledWith('h1');
    expect(mocks.stop.mock.invocationCallOrder[0]).toBeLessThan(mocks.start.mock.invocationCallOrder[0]);
  });

  it('an expired certificate on a machine that also does not answer: renew strip, ssh\'s error kept in the drawer', async () => {
    mocks.ssh.mockResolvedValue([BOX1, { ...BOX2, cert_valid_until: now - 60, reachable: false,
      tunnel_error: 'connect to host dev-box-2.example.com port 22: Connection timed out' }]);
    render(<SettingsView />);
    await loaded();
    const card = sshCard('dev-box-2');
    expect(within(card).getByTestId('so-ssh-renew-box')).toBeInTheDocument();
    expect(within(card).queryByTestId('so-ssh-unreachable')).toBeNull();
    fireEvent.click(within(card).getByTestId('so-ssh-toggle'));
    expect(within(within(card).getByTestId('so-ssh-detail')).getByTestId('so-ssh-tunnel')).toHaveTextContent('Connection timed out');
  });

  it('PID exhaustion without its process table still says why; a lapsed sign-in on a machine that does not answer says only that', async () => {
    mocks.ssh.mockResolvedValue([
      { ...BOX1, blocked: 'pid_exhaustion', pids: null },
      { ...BOX2, blocked: 'signin_expired', reachable: false, tunnel_error: 'Connection refused' },
    ]);
    render(<SettingsView />);
    await loaded();
    const pids = sshCard('dev-box-1');
    expect(pids.dataset.attention).toBe('error');
    expect(within(pids).getByTestId('so-hive-pids-degraded')).toHaveTextContent('Running out of process slots');
    const signin = sshCard('dev-box-2');
    expect(within(signin).getByTestId('so-ssh-tunnel')).toHaveTextContent('Connection refused');
    expect(within(signin).queryByTestId('so-ssh-blocked')).toBeNull();      // "other tasks still go there" would contradict it
  });

  it('a missing certificate file says why in the drawer, also once its last certificate ended', async () => {
    mocks.ssh.mockResolvedValue([BOX1, { ...BOX2, blocked: 'cert_missing', cert_valid_until: now - 60 }]);
    render(<SettingsView />);
    await loaded();
    const card = sshCard('dev-box-2');
    fireEvent.click(within(card).getByTestId('so-ssh-toggle'));
    expect(within(within(card).getByTestId('so-ssh-detail')).getByTestId('so-ssh-blocked')).toHaveTextContent('never the SSH agent');
  });

  it('closing a drawer that a remove confirm holds open drops the confirm', async () => {
    render(<SettingsView />);
    await loaded();
    const card = sshCard('dev-box-1');
    fireEvent.click(within(card).getByTestId('so-ssh-toggle'));
    fireEvent.click(within(card).getByTestId('so-ssh-delete'));
    expect(within(card).getByTestId('so-ssh-delete-confirm')).toBeInTheDocument();
    fireEvent.click(within(card).getByTestId('so-ssh-toggle'));
    expect(within(card).queryByTestId('so-ssh-detail')).toBeNull();
    fireEvent.click(within(card).getByTestId('so-ssh-toggle'));
    expect(within(card).queryByTestId('so-ssh-delete-confirm')).toBeNull();
  });
});
