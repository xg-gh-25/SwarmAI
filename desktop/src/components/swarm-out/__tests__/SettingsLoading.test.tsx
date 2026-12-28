/**
 * Swarm Out › Settings shows what it has at once (../home/SettingsView: each request fills its own
 * section; the tab's last data is kept for when it opens again).
 *
 * Questions: (1) while the Elastic Workers status has not answered, do the account card and the
 * EC2 list show their data, and does the Elastic card say Loading (never Off); (2) while the
 * account view has not answered, is the button that adds an EC2 Hive disabled, and once a
 * request failed, does its section say it could not be read (never Loading for good) without
 * locking that button; (3) does a reopened tab show the data read last time at once, before
 * any request answers again, including a default the person just changed (in the add-machine
 * flow); (4) is the tab as wide as the panel like the other views, and on a narrow panel does each
 * drawer row put its label above its value instead of keeping a fixed label column?
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within, fireEvent } from '@testing-library/react';
import i18n from '../../../i18n';

const mocks = { get: vi.fn(), elastic: vi.fn(), instances: vi.fn(), accounts: vi.fn(), cfg: vi.fn() };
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
    listInstances: (...a: unknown[]) => mocks.instances(...a), listAccounts: (...a: unknown[]) => mocks.accounts(...a),
    listSsh: vi.fn(async () => []), setIdleStop: vi.fn(),
    deleteInstance: vi.fn(), retryInstance: vi.fn(), stopInstance: vi.fn(), startInstance: vi.fn(), listAccess: vi.fn(async () => []), addAccess: vi.fn(), revokeAccess: vi.fn(), rotateHostKey: vi.fn(),
    brainStatus: vi.fn(() => new Promise(() => {})),
  },
}));
vi.mock('../../../services/settings', () => ({
  settingsService: { getAPIConfiguration: (...a: unknown[]) => mocks.cfg(...a), updateAPIConfiguration: vi.fn(async () => undefined) },
}));
const desktop = { on: false };
vi.mock('../../../services/tauri', () => ({ isDesktop: () => desktop.on }));
vi.mock('../../awsAccount/ConnectAccount', () => ({ default: () => null }));

import { PanelHiddenContext } from '../openSession';
import { SettingsView } from '../home/SettingsView';
import { forgetSettingsForTests } from '../home/settings/data';

const never = () => new Promise(() => {});
const VIEW = { state: 'connected', account: { account_id: '444455556666', region: 'us-east-1' },
  hive: { state: 'available', counted: 1, instance_type: 'm7g.xlarge', region: 'us-east-1', prices: {} } };
const HIVE = {
  id: 'remote-demo', name: 'remote-demo', ownerName: null, hiveType: 'my', accountRef: 'swarmai', region: 'us-east-1',
  instanceType: 'm7g.xlarge', ec2InstanceId: 'i-1', ec2PublicIp: null, elasticIpAllocId: null, securityGroupId: null,
  iamRoleName: null, cloudfrontDistId: null, cloudfrontDomain: 'd.cloudfront.net', s3Bucket: null, authUser: 'admin',
  status: 'stopped', version: '2.5.5', errorMessage: null, createdAt: 't', updatedAt: 't',
  idleStopMinutes: 0, idleStopEffective: 0, idleStopSettable: true,
};
const ELASTIC = { host_version: '2.5.5', can_enable: true, reason: null, standby: true, standby_last: null, size: null,
  hives: [{ id: 'e1', name: 'elastic', account_ref: 'swarmai', region: 'us-east-1', status: 'ready', error_message: null,
    runtime_status: 'READY', image_version: '2.5.5', up_to_date: true, open_runs: 0, working: false }] };

beforeEach(async () => {
  desktop.on = false;
  forgetSettingsForTests();
  for (const m of Object.values(mocks)) m.mockReset();
  mocks.get.mockResolvedValue(VIEW);
  mocks.elastic.mockResolvedValue(ELASTIC);
  mocks.instances.mockResolvedValue([HIVE]);
  mocks.accounts.mockResolvedValue([]);
  mocks.cfg.mockResolvedValue({ hiveIdleStopMinutes: 120 });
  await i18n.changeLanguage('en');
});

describe('the Settings tab shows what it has at once', () => {
  it('sections render on their own', async () => {
    mocks.elastic.mockImplementation(never);                    // AWS does not answer
    render(<SettingsView />);
    expect(await screen.findByTestId('so-account-id-value')).toHaveTextContent('4444');
    expect(await screen.findAllByTestId('so-hive-row')).toHaveLength(1);
    expect(screen.getByTestId('so-elastic-state')).toHaveTextContent('Loading');
    expect(screen.getByTestId('so-elastic-state')).not.toHaveTextContent('Off');
    // the answer on top claims nothing while a part it counts is still unread
    expect(screen.getByTestId('so-verdict').dataset.state).toBe('checking');
    expect((screen.getByTestId('so-elastic-switch') as HTMLButtonElement).disabled).toBe(true);
  });

  it('the add button waits for the account view', async () => {
    mocks.get.mockImplementation(never);
    render(<SettingsView />);
    await screen.findAllByTestId('so-hive-row');
    fireEvent.click(screen.getByTestId('so-machine-add'));
    expect((screen.getByTestId('so-hive-add') as HTMLButtonElement).disabled).toBe(true);
  });

  it('a status that could not be read says so, and an unread account does not lock the add button', async () => {
    mocks.elastic.mockRejectedValue(new Error('500'));
    mocks.get.mockRejectedValue(new Error('500'));
    render(<SettingsView />);
    await waitFor(() => expect(screen.getByTestId('so-elastic-state')).toHaveTextContent('Could not read its status'));
    expect(screen.getByTestId('so-elastic-state')).not.toHaveTextContent('Loading');
    await screen.findAllByTestId('so-hive-row');
    fireEvent.click(screen.getByTestId('so-machine-add'));
    await waitFor(() => expect((screen.getByTestId('so-hive-add') as HTMLButtonElement).disabled).toBe(false));
  });

  it('a failed Elastic Workers status says so, and the answer on top does not wait for it', async () => {
    mocks.elastic.mockRejectedValue(new Error('500'));
    render(<SettingsView />);
    await waitFor(() => expect(screen.getByTestId('so-elastic-state')).toHaveTextContent('Could not read its status'));
    await screen.findAllByTestId('so-hive-row');
    await new Promise((r) => setTimeout(r, 20));
    // the resident Hive can be started by a task: work can run without Elastic Workers, so the
    // answer on top neither waits nor says it could not read
    expect(screen.getByTestId('so-verdict').dataset.state).toBe('can');
  });

  it('accounts and the default idle time that could not be read say so, and are read again', async () => {
    desktop.on = true;
    mocks.accounts.mockRejectedValue(new Error('500'));
    mocks.cfg.mockRejectedValue(new Error('500'));
    mocks.get.mockResolvedValue({ ...VIEW, hive: { state: 'unavailable' } });
    mocks.instances.mockResolvedValue([{ ...HIVE, idleStopMinutes: null }]);
    render(<SettingsView />);
    expect(await screen.findByTestId('so-verdict-part')).toHaveTextContent('part of this could not be read now');
    expect(screen.getByTestId('so-accounts-none')).toHaveTextContent("can't be read now");
    fireEvent.click(within(screen.getByTestId('so-hive-row')).getByTestId('so-hive-toggle'));
    expect(within(screen.getByTestId('so-hive-idle')).getByRole('option', { name: 'Default' })).toBeTruthy();
    fireEvent.click(screen.getByTestId('so-machine-add'));
    fireEvent.click(screen.getByTestId('so-defaults-edit'));
    expect((screen.getByTestId('so-idle') as HTMLSelectElement).selectedOptions[0].textContent).toBe("can't be read now");
    let answered: (v: unknown) => void = () => {};
    mocks.accounts.mockResolvedValue([]);
    mocks.cfg.mockReturnValue(new Promise((r) => { answered = r; }));
    const again = screen.getByTestId('so-settings-again');
    again.focus();
    fireEvent.click(again);
    // it says it reads, a second click asks nothing more, and the focus is not lost with it
    expect(again).toHaveAttribute('aria-busy', 'true');
    const n = mocks.accounts.mock.calls.length;
    fireEvent.click(again);
    expect(mocks.accounts.mock.calls.length).toBe(n);
    await waitFor(() => expect(screen.getByTestId('so-accounts-none')).not.toHaveTextContent("can't be read now"));
    answered({ hiveIdleStopMinutes: 60 });
    await waitFor(() => expect(screen.queryByTestId('so-settings-again')).toBeNull());
    expect(screen.queryByTestId('so-verdict-part')).toBeNull();
    expect(document.activeElement).toBe(screen.getByTestId('place-title'));
    expect((screen.getByTestId('so-idle') as HTMLSelectElement).value).toBe('60');
  });

  it('what could not be read is asked for again by itself and on demand, not while the panel is hidden', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      mocks.elastic.mockRejectedValue(new Error('500'));
      const { unmount } = render(<SettingsView />);
      await waitFor(() => expect(screen.getByTestId('so-elastic-state')).toHaveTextContent('Could not read its status'));
      const n = mocks.elastic.mock.calls.length;
      await vi.advanceTimersByTimeAsync(10_500);
      expect(mocks.elastic.mock.calls.length).toBe(n + 1);
      mocks.elastic.mockResolvedValue(ELASTIC);
      fireEvent.click(await screen.findByTestId('so-settings-again'));
      await waitFor(() => expect(screen.getByTestId('so-elastic-state')).toHaveTextContent('on standby'));
      expect(screen.queryByTestId('so-settings-again')).toBeNull();
      unmount();
      forgetSettingsForTests();
      mocks.elastic.mockRejectedValue(new Error('500'));
      render(<PanelHiddenContext.Provider value><SettingsView /></PanelHiddenContext.Provider>);
      await waitFor(() => expect(screen.getByTestId('so-elastic-state')).toHaveTextContent('Could not read its status'));
      const m = mocks.elastic.mock.calls.length;
      await vi.advanceTimersByTimeAsync(21_000);
      expect(mocks.elastic.mock.calls.length).toBe(m);
    } finally { vi.useRealTimers(); }
  });

  it('a reopened tab shows its last data at once', async () => {
    const first = render(<SettingsView />);
    await waitFor(() => expect(screen.getByTestId('so-elastic-state')).toHaveTextContent('on standby'));
    await screen.findAllByTestId('so-hive-row');
    first.unmount();
    for (const m of [mocks.get, mocks.elastic, mocks.instances, mocks.accounts, mocks.cfg]) m.mockImplementation(never);
    render(<SettingsView />);
    // no wait: the last data is there before anything answers again
    expect(screen.getAllByTestId('so-hive-row')).toHaveLength(1);
    expect(within(screen.getByTestId('so-set-account')).getByTestId('so-account-id-value')).toHaveTextContent('4444');
    expect(screen.getByTestId('so-elastic-state')).toHaveTextContent('on standby');
    expect(mocks.elastic).toHaveBeenCalledTimes(2);             // and it is read again underneath
  });

  it('a default changed on the tab is what a reopened tab shows', async () => {
    mocks.cfg.mockResolvedValue({ hiveIdleStopMinutes: 120 });
    const first = render(<SettingsView />);
    // the defaults for a new machine live in the add-machine flow
    fireEvent.click(await screen.findByTestId('so-machine-add'));
    fireEvent.click(await screen.findByTestId('so-defaults-edit'));
    const sel = await screen.findByTestId('so-idle') as HTMLSelectElement;
    await waitFor(() => expect(sel.value).toBe('120'));
    for (const m of [mocks.get, mocks.elastic, mocks.instances, mocks.accounts, mocks.cfg]) m.mockImplementation(never);
    fireEvent.change(sel, { target: { value: '30' } });
    await waitFor(() => expect(sel.value).toBe('30'));
    first.unmount();
    render(<SettingsView />);
    fireEvent.click(screen.getByTestId('so-machine-add'));
    expect(screen.getByTestId('so-defaults-line')).toHaveTextContent('Stops after 30 min idle');
    fireEvent.click(screen.getByTestId('so-defaults-edit'));
    expect((screen.getByTestId('so-idle') as HTMLSelectElement).value).toBe('30');
  });

  it('fills the panel, and on a narrow panel each row stacks its label above its value', async () => {
    // an opened drawer's rows: label beside value when wide, above it when narrow
    const field = async () => {
      fireEvent.click(within((await screen.findAllByTestId('so-hive-row'))[0]).getByTestId('so-hive-toggle'));
      return screen.getByTestId('so-hive-login');
    };
    const { unmount } = render(<SettingsView />);
    const wide = await field();
    expect(screen.getByTestId('swarm-out-settings').className).not.toMatch(/max-w-/);
    expect(wide.dataset.compact).toBeUndefined();
    expect(wide.firstElementChild!.className).toMatch(/w-\[96px\]/);
    unmount();
    render(<SettingsView compact />);
    const narrow = await field();
    expect(narrow.dataset.compact).toBe('true');
    expect(narrow.className).toMatch(/flex-col/);
    expect(narrow.firstElementChild!.className).not.toMatch(/w-\[96px\]/);
  });
});
