/**
 * The alias the person gives a machine, shown everywhere a machine is named (./where
 * machineName, home/FirstLine Machines, home/runLines WhereTag, historyStats, the settings rows).
 *
 * Questions answered:
 * 1. does the one display rule show the alias when set, else the name, and keep Elastic
 *    Workers' fixed label; and does a run's place prefer the fleet's alias over its own?
 * 2. do the Runs view's line of machines and a run's "where" tag show the alias with the raw name on
 *    hover, and the raw name alone once it is cleared?
 * 3. does History's "where" grouping name the machine by its alias, with the raw name in the
 *    group's hover text?
 * 4. does a settings row (EC2 and SSH) show the alias, the raw name on hover and among its facts
 *    once opened, and does its Rename save on Enter or by its button (empty clears), cancel on
 *    Esc, and show a refusal under the field?
 */
import { describe, it, expect, vi, beforeEach, afterAll } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import i18n from '../../../i18n';
import type { SwarmOutFleet, SwarmOutFleetHive, SwarmOutRun } from '../../../services/swarmOut';
import { machineName, machineNameWithRaw, machineRawName, namedInFleet, runWhere } from '../where';
import { groupKey, groups } from '../historyStats';

const mocks = {
  get: vi.fn(), elastic: vi.fn(), instances: vi.fn(), accounts: vi.fn(), cfg: vi.fn(), setAlias: vi.fn(), ssh: vi.fn(),
};
vi.mock('../../../services/awsAccount', () => ({
  awsAccountService: {
    get: (...a: unknown[]) => mocks.get(...a), elasticStatus: (...a: unknown[]) => mocks.elastic(...a),
    setElasticStandby: vi.fn(), setFleet: vi.fn(), createDefaultVpc: vi.fn(), permissionTemplate: vi.fn(), check: vi.fn(),
  },
  problemOf: (e: unknown) => ({ kind: 'error', message: e instanceof Error ? e.message : String(e) }),
}));
vi.mock('../../../services/hive', async (orig) => ({
  ...(await orig<typeof import('../../../services/hive')>()),
  hiveService: {
    listInstances: (...a: unknown[]) => mocks.instances(...a), listAccounts: (...a: unknown[]) => mocks.accounts(...a),
    setAlias: (...a: unknown[]) => mocks.setAlias(...a), listSsh: (...a: unknown[]) => mocks.ssh(...a),
    setIdleStop: vi.fn(), deleteInstance: vi.fn(), retryInstance: vi.fn(), stopInstance: vi.fn(), startInstance: vi.fn(),
    listAccess: vi.fn(async () => []), addAccess: vi.fn(), revokeAccess: vi.fn(), rotateHostKey: vi.fn(),
    brainStatus: vi.fn(() => new Promise(() => {})),
  },
}));
vi.mock('../../../services/settings', () => ({
  settingsService: { getAPIConfiguration: (...a: unknown[]) => mocks.cfg(...a), updateAPIConfiguration: vi.fn() },
}));
vi.mock('../../../services/tauri', () => ({ isDesktop: () => false }));
vi.mock('../../awsAccount/ConnectAccount', () => ({ default: () => null }));

import { SettingsView } from '../home/SettingsView';
import { forgetSettingsForTests } from '../home/settings/data';
import { Machines } from '../home/FirstLine';
import { WhereTag } from '../home/runLines';

const fh = (name: string, over: Partial<SwarmOutFleetHive> = {}): SwarmOutFleetHive => ({
  name, status: 'running', region: 'us-east-1', version: '2.5.5', instance_type: null, reachable: true, streaming: 0,
  saturated: false, memory_percent: 20, carrier: 'ssh', alias: null, ...over,
});
const run = (over: Partial<SwarmOutRun> = {}): SwarmOutRun => ({
  dispatch_id: 'so_1', hive_id: 'h1', hive: 'dev-dsk-gawan-2a-a7db1d50', session_id: 's1', title: 'Fix it',
  origin: 'chat', sent_at: '2026-12-24T01:00:00Z', state: 'stopped', state_reason: 'idle', ...over,
} as SwarmOutRun);
const RAW = 'dev-dsk-gawan-2a-a7db1d50';

beforeEach(async () => {
  forgetSettingsForTests();
  for (const m of Object.values(mocks)) m.mockReset();
  mocks.get.mockResolvedValue({ state: 'connected', account: { account_id: '444455556666', region: 'us-east-1' },
    hive: { state: 'available', counted: 1, instance_type: 'm7g.xlarge', region: 'us-east-1', prices: {} } });
  mocks.elastic.mockResolvedValue({ host_version: '2.5.5', can_enable: true, reason: null, standby: false, standby_last: null, size: null, hives: [] });
  mocks.accounts.mockResolvedValue([]);
  mocks.cfg.mockResolvedValue({ hiveIdleStopMinutes: 120 });
  mocks.ssh.mockResolvedValue([]);
  mocks.instances.mockResolvedValue([]);
  await i18n.changeLanguage('en');
});
afterAll(async () => { await i18n.changeLanguage('en'); });

describe('the display rule (where.machineName)', () => {
  it('shows the alias, else the name, and keeps the Elastic Workers label', () => {
    expect(machineName({ name: RAW, alias: 'Dev B' })).toBe('Dev B');
    expect(machineRawName({ name: RAW, alias: 'Dev B' })).toBe(RAW);
    expect(machineName({ name: RAW, alias: null })).toBe(RAW);
    expect(machineName({ name: RAW, alias: '   ' })).toBe(RAW);
    expect(machineRawName({ name: RAW })).toBeUndefined();
    expect(machineName({ name: 'elastic', carrier: 'agentcore', alias: 'Pool' })).toBe('Elastic Workers');
    expect(machineRawName({ name: 'elastic', carrier: 'agentcore', alias: 'Pool' })).toBeUndefined();
    // a delete or retry confirmation names both, so a look-alike alias cannot decide which machine
    expect(machineNameWithRaw({ name: RAW, alias: 'Dev B' })).toBe(`Dev B (${RAW})`);
    expect(machineNameWithRaw({ name: RAW })).toBe(RAW);
  });

  it("names a run's place by the fleet's alias first, else the run's own", () => {
    const fleet: SwarmOutFleet = { running: 1, hives: [fh(RAW, { alias: 'Dev B' })] };
    expect(runWhere(run({ hive_alias: 'Old name' }), fleet)).toEqual({ carrier: 'ssh', name: 'Dev B', raw: RAW });
    // cleared in the fleet: the raw name, even if the run's answer still carries the old alias
    expect(runWhere(run({ hive_alias: 'Old name' }), { running: 1, hives: [fh(RAW)] }).name).toBe(RAW);
    // no fleet (the run's big card): the run's own alias
    expect(runWhere(run({ hive_alias: 'Dev B' }), null)).toMatchObject({ name: 'Dev B', raw: RAW });
    expect(runWhere(run({ hive: 'elastic', hive_alias: null }), null)).toMatchObject({ carrier: 'agentcore', name: 'Elastic Workers' });
    expect(namedInFleet(RAW, fleet)).toEqual({ name: 'Dev B', raw: RAW });
    expect(namedInFleet('other', fleet)).toEqual({ name: 'other' });
  });
});

describe('the Runs view and the where tag', () => {
  it('the machine that cannot take work is named by its alias, the raw name on hover, and by its raw name once cleared', () => {
    const at = (over: Partial<SwarmOutFleetHive>) => <Machines failed={false} onAgain={() => {}} fleet={{ running: 1, hives: [fh(RAW, { blocked: 'pid_exhaustion', ...over })] }} />;
    const { rerender } = render(at({ alias: 'Dev B' }));
    const name = () => screen.getByTestId('sh-blocked-place').querySelector('b')!;
    expect(name().textContent).toBe('Dev B');
    expect(name().parentElement!.title).toBe(RAW);
    rerender(at({}));
    expect(name().textContent).toBe(RAW);
    expect(name().parentElement!.title).toBe('');
  });

  it('the run card names where it ran by the alias, the raw name in its title', () => {
    const fleet: SwarmOutFleet = { running: 1, hives: [fh(RAW, { alias: 'Dev B' })] };
    const { rerender } = render(<WhereTag r={run()} fleet={fleet} />);
    const name = screen.getByTestId('so-where-name');
    expect(name.textContent).toBe('Dev B');
    expect(name.getAttribute('title')).toBe(RAW);
    rerender(<WhereTag r={run()} fleet={{ running: 1, hives: [fh(RAW)] }} />);
    expect(screen.getByTestId('so-where-name').textContent).toBe(RAW);
    expect(screen.getByTestId('so-where-name').getAttribute('title')).toBeNull();
  });
});

describe("History's by-place view", () => {
  it('groups by the alias and keeps the raw name in the hover text', () => {
    const fleet: SwarmOutFleet = { running: 1, hives: [fh(RAW, { alias: 'Dev B' })] };
    expect(groupKey(run(), 'where', fleet)).toBe('SSH · Dev B');
    const [g] = groups([run(), run({ dispatch_id: 'so_2' })], 'where', fleet);
    expect(g.key).toBe('SSH · Dev B');
    expect(g.title).toContain(RAW);
    expect(groups([run()], 'where', { running: 1, hives: [fh(RAW)] })[0].key).toBe(`SSH · ${RAW}`);
  });
});

const ec2 = (over: Record<string, unknown> = {}) => ({
  id: 'i1', name: 'hive-11d9', ownerName: null, hiveType: 'my', accountRef: 'swarmai', region: 'us-east-1', instanceType: 'm7g.xlarge',
  ec2InstanceId: 'i-1', ec2PublicIp: null, elasticIpAllocId: null, securityGroupId: null, iamRoleName: null, cloudfrontDistId: null,
  cloudfrontDomain: 'd.cloudfront.net', s3Bucket: null, authUser: 'admin', status: 'stopped', version: '2.5.5',
  errorMessage: null, createdAt: 't', updatedAt: 't', idleStopMinutes: null, idleStopEffective: 120, idleStopSettable: true,
  alias: null, ...over,
});
const ssh = (over: Record<string, unknown> = {}) => ({
  id: 's1', name: RAW, status: 'stopped', version: '2.5.5', instance_type: null, error_message: null,
  config: { ssh_host: 'dev-dsk.example.com', reaches_private: true, general_tasks: true, mounts: [], mounts_auto: true,
    identity: 'rolesanywhere', not_after: null, renew_error: null },
  reachable: null, cert_valid_until: null, tunnel_error: '', alias: null, ...over,
});

describe('the settings rows', () => {
  it('an EC2 row shows the alias, opened the raw name too, and saves a new one on Enter', async () => {
    mocks.instances.mockResolvedValueOnce([ec2({ alias: '构建机' })]).mockResolvedValue([ec2({ alias: 'Build' })]);
    mocks.setAlias.mockResolvedValue('Build');
    render(<SettingsView />);
    const row = await screen.findByTestId('so-hive-row');
    fireEvent.click(within(row).getByTestId('so-hive-toggle'));
    expect(within(row).getByTestId('so-machine-name').textContent).toBe('构建机');
    expect(within(row).getByTestId('so-machine-name').getAttribute('title')).toBe('hive-11d9');
    expect(within(row).getByTestId('so-machine-raw').textContent).toBe('hive-11d9');
    fireEvent.click(within(row).getByTestId('so-alias-edit'));
    const input = within(row).getByTestId('so-alias-input') as HTMLInputElement;
    expect(input.value).toBe('构建机');
    fireEvent.change(input, { target: { value: '  Build ' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(mocks.setAlias).toHaveBeenCalledWith('i1', 'Build'));
    await waitFor(() => expect(within(row).getByTestId('so-machine-name').textContent).toBe('Build'));
    expect(within(row).queryByTestId('so-alias-input')).toBeNull();
  });

  it('Esc cancels, an empty value clears, and a refusal shows inline', async () => {
    mocks.instances.mockResolvedValueOnce([ec2({ alias: 'Build' })]).mockResolvedValue([ec2()]);
    render(<SettingsView />);
    const row = await screen.findByTestId('so-hive-row');
    fireEvent.click(within(row).getByTestId('so-hive-toggle'));
    fireEvent.click(within(row).getByTestId('so-alias-edit'));
    fireEvent.change(within(row).getByTestId('so-alias-input'), { target: { value: 'Other' } });
    fireEvent.keyDown(within(row).getByTestId('so-alias-input'), { key: 'Escape' });
    expect(document.activeElement).toBe(within(row).getByTestId('so-alias-edit'));
    expect(within(row).queryByTestId('so-alias-input')).toBeNull();
    expect(mocks.setAlias).not.toHaveBeenCalled();
    expect(within(row).getByTestId('so-machine-name').textContent).toBe('Build');
    // refused: the route's words under the field, still editing
    mocks.setAlias.mockRejectedValueOnce(new Error("'Dev B' is the name of another machine"));
    fireEvent.click(within(row).getByTestId('so-alias-edit'));
    fireEvent.change(within(row).getByTestId('so-alias-input'), { target: { value: 'Dev B' } });
    fireEvent.keyDown(within(row).getByTestId('so-alias-input'), { key: 'Enter' });
    expect(await within(row).findByTestId('so-alias-error')).toHaveTextContent('is the name of another machine');
    expect(within(row).getByTestId('so-alias-input')).toBeTruthy();
    // empty clears: null is sent and the raw name comes back
    mocks.setAlias.mockResolvedValueOnce(null);
    fireEvent.change(within(row).getByTestId('so-alias-input'), { target: { value: '   ' } });
    fireEvent.keyDown(within(row).getByTestId('so-alias-input'), { key: 'Enter' });
    await waitFor(() => expect(mocks.setAlias).toHaveBeenLastCalledWith('i1', null));
    await waitFor(() => expect(within(row).getByTestId('so-machine-name').textContent).toBe('hive-11d9'));
    expect(within(row).queryByTestId('so-machine-raw')).toBeNull();
  });

  it('an SSH machine row edits its alias the same way', async () => {
    mocks.ssh.mockResolvedValueOnce([ssh()]).mockResolvedValue([ssh({ alias: 'Dev B' })]);
    mocks.setAlias.mockResolvedValue('Dev B');
    render(<SettingsView />);
    const row = await screen.findByTestId('so-ssh-row');
    fireEvent.click(within(row).getByTestId('so-ssh-toggle'));
    expect(within(row).getByTestId('so-machine-name').textContent).toBe(RAW);
    fireEvent.click(within(row).getByTestId('so-alias-edit'));
    fireEvent.change(within(row).getByTestId('so-alias-input'), { target: { value: 'Dev B' } });
    fireEvent.click(within(row).getByTestId('so-alias-save'));
    await waitFor(() => expect(mocks.setAlias).toHaveBeenCalledWith('s1', 'Dev B'));
    await waitFor(() => expect(within(row).getByTestId('so-machine-name').textContent).toBe('Dev B'));
    expect(within(row).getByTestId('so-machine-raw').textContent).toBe(RAW);
  });

  it('while a name is saved the field keeps the focus, and takes it from nobody afterwards', async () => {
    mocks.ssh.mockResolvedValue([ssh()]);
    let saved: (v: string) => void = () => {};
    mocks.setAlias.mockReturnValue(new Promise((r) => { saved = r; }));
    render(<SettingsView />);
    const row = await screen.findByTestId('so-ssh-row');
    fireEvent.click(within(row).getByTestId('so-ssh-toggle'));
    fireEvent.click(within(row).getByTestId('so-alias-edit'));
    const field = within(row).getByTestId('so-alias-input') as HTMLInputElement;
    fireEvent.change(field, { target: { value: 'Dev B' } });
    fireEvent.keyDown(field, { key: 'Enter' });
    expect([field.disabled, field.readOnly, document.activeElement]).toEqual([false, true, field]);
    // the person goes on to another control meanwhile
    const other = screen.getByTestId('so-machine-add');
    other.focus();
    saved('Dev B');
    await waitFor(() => expect(within(row).queryByTestId('so-alias-input')).toBeNull());
    expect(document.activeElement).toBe(other);
  });
});
