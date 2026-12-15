/**
 * HumanSettingsTab: every standing setting only the person may change, from one read
 * (GET /human-settings), changed through the existing write routes.
 *
 * Questions these tests answer (the services are mocked at their boundary; the tab and the
 * markers editor are the real ones):
 *  - each group shows its rows with their values, a muted note for a default or a toolkit
 *    value, and the file to edit for a value no route sets; a part the backend could not
 *    read is said in its group;
 *  - the grant switch and the CI reader command call the existing ship routes, and the tab
 *    reads the settings again afterwards; a refusal shows the route's own text;
 *  - a Brain's visibility to Bots is changed with its select (PUT through botsService); a
 *    refusal shows its text;
 *  - beside it, the Brain's harness switch hides or shows SwarmAI in its repositories (PUT
 *    through botsService.setBrainHarness), reads an unknown value as hidden, and shows a
 *    refusal's text;
 *  - a row with a richer editor opens it (Swarm Out settings, the AWS account tab, the
 *    Bot's settings) instead of editing here;
 *  - the in-place markers: rows from the read, saved whole through PUT /settings, a 422
 *    shows each problem on the row it names and keeps the edited rows.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../../services/api';
import type { HumanSetting, HumanSettings } from '../../../services/humanSettings';
import { OPEN_BOT_EVENT, OPEN_SETTINGS_EVENT, OPEN_SWARM_OUT_SETTINGS } from '../../common/settingsEvents';

const get = vi.fn<() => Promise<HumanSettings>>();
vi.mock('../../../services/humanSettings', () => ({ humanSettingsService: { get: () => get() } }));
const setGrant = vi.fn();
const setCiCommand = vi.fn();
const clearDelivery = vi.fn();
vi.mock('../../../services/ship', () => ({
  shipService: { setGrant: (...a: unknown[]) => setGrant(...a), setCiCommand: (...a: unknown[]) => setCiCommand(...a),
    clearDelivery: (...a: unknown[]) => clearDelivery(...a) },
}));
const setBrainVisibility = vi.fn();
const setBrainHarness = vi.fn();
vi.mock('../../../services/bots', () => ({
  botsService: { setBrainVisibility: (...a: unknown[]) => setBrainVisibility(...a),
    setBrainHarness: (...a: unknown[]) => setBrainHarness(...a) },
}));
const updateConfig = vi.fn();
vi.mock('../../../services/settings', () => ({
  settingsService: { updateAPIConfiguration: (...a: unknown[]) => updateConfig(...a) },
}));

import HumanSettingsTab from '../HumanSettingsTab';

const REPO = '/u/code/widget';
const repoScope = { kind: 'repository' as const, path: REPO, name: 'widget', branch: 'main', brains: ['Alpha'] };
const endpoint = (method: string, path: string) => ({ kind: 'endpoint' as const, method, path, body: {} });
const editor = (name: string, path: string, bot?: string) =>
  ({ kind: 'editor' as const, editor: name, method: 'PUT', path, body: {}, ...(bot ? { bot } : {}) });
const row = (o: Partial<HumanSetting> & Pick<HumanSetting, 'id' | 'key' | 'group' | 'value' | 'change'>): HumanSetting => ({
  what: 'A setting.', scope: { kind: 'global' }, default: null, is_default: false, source: 'person', ...o,
});

function reply(over: Partial<HumanSettings> = {}): HumanSettings {
  return {
    groups: ['delivery', 'running', 'hives', 'aws', 'bots', 'inbox'],
    problems: [],
    settings: [
      row({ id: `ship_grant:${REPO}`, key: 'ship_grant', group: 'delivery', value: 'auto', scope: repoScope,
            change: endpoint('PUT', '/api/ship/grant') }),
      row({ id: `ci_command:${REPO}`, key: 'ci_command', group: 'delivery', value: null, is_default: true,
            source: 'default', scope: repoScope, change: endpoint('PUT', '/api/ship/ci-command') }),
      row({ id: `delivery:${REPO}`, key: 'delivery', group: 'delivery',
            value: { method: 'invalid', why: 'the toolkit profiles cannot be read' }, scope: repoScope,
            source: 'toolkit', change: endpoint('PUT', '/api/ship/delivery') }),
      row({ id: 'internal_toolkit_dir', key: 'internal_toolkit_dir', group: 'running', is_default: true, source: 'default',
            value: { path: '/data/internal', configured: '', installed: false },
            change: { kind: 'file', file: 'config.json', key: 'internal_toolkit_dir' } }),
      row({ id: 'worktree_inplace_markers', key: 'worktree_inplace_markers', group: 'running',
            value: [{ parent: 'src', marker: '../ws.cfg' }], change: endpoint('PUT', '/api/settings') }),
      row({ id: 'hive_elastic_standby', key: 'hive_elastic_standby', group: 'hives', value: false,
            change: editor('swarm-out-settings', '/api/hive/elastic/standby') }),
      row({ id: 'aws_account', key: 'aws_account', group: 'aws', value: { account_id: '123456789012', region: 'us-west-2' },
            change: editor('aws-account', '/api/aws-account/connect') }),
      row({ id: 'bot_policy:inbox-bot', key: 'bot_policy', group: 'bots', scope: { kind: 'bot', id: 'inbox-bot', name: 'inbox-bot' },
            value: { automatic: ['draft_reply'], reads_brains: 'all', auto_reply_classes: 0 },
            change: editor('bot-settings', '/api/bots/inbox-bot/policy', 'inbox-bot') }),
      row({ id: 'brain_visibility:Beta', key: 'brain_visibility', group: 'bots', value: 'owner-only', is_default: true,
            source: 'default', scope: { kind: 'brain', id: 'Beta', name: 'Beta' },
            change: endpoint('PUT', '/api/bots/brain-visibility/Beta') }),
      row({ id: 'brain_harness:Beta', key: 'brain_harness', group: 'bots', value: 'shown', is_default: true,
            source: 'default', scope: { kind: 'brain', id: 'Beta', name: 'Beta' },
            change: endpoint('PUT', '/api/bots/brain-harness/Beta') }),
    ],
    ...over,
  };
}

const events: { type: string; detail: unknown }[] = [];
const listen = (e: Event) => events.push({ type: e.type, detail: (e as CustomEvent).detail });

beforeEach(() => {
  for (const m of [get, setGrant, setCiCommand, clearDelivery, setBrainVisibility, setBrainHarness, updateConfig]) m.mockReset();
  get.mockResolvedValue(reply());
  events.length = 0;
  for (const t of [OPEN_SETTINGS_EVENT, OPEN_SWARM_OUT_SETTINGS, OPEN_BOT_EVENT]) window.addEventListener(t, listen);
});
afterEach(() => {
  cleanup();
  for (const t of [OPEN_SETTINGS_EVENT, OPEN_SWARM_OUT_SETTINGS, OPEN_BOT_EVENT]) window.removeEventListener(t, listen);
});

const value = (testId: string) => screen.getByTestId(`${testId}-value`).textContent;

describe('HumanSettingsTab — what it shows', () => {
  it('each group with its rows, values and notes', async () => {
    render(<HumanSettingsTab />);
    await screen.findByTestId('human-settings');
    expect(screen.getByText('Only you can change these.', { exact: false })).toBeTruthy();
    expect(screen.getAllByRole('heading').map((h) => h.textContent))
      .toEqual(['Delivery and push', 'Running work', 'Hives', 'AWS account', 'Bots']);   // no inbox rows: no group
    expect(value('human-grant-widget')).toBe('Yes, after its checks');
    expect(value('human-ci-widget')).toBe('GitHub Actions');
    expect(within(screen.getByTestId('human-ci-widget')).getByText('Default')).toBeTruthy();
    expect(screen.getByTestId('human-delivery-widget').textContent)
      .toContain('SwarmAI delivers nothing until this is fixed: the toolkit profiles cannot be read');
    const toolkit = screen.getByTestId('human-row-internal_toolkit_dir');
    expect(toolkit.textContent).toContain('/data/internal');
    expect(toolkit.textContent).toContain('Set internal_toolkit_dir in config.json yourself');
    expect(value('human-row-hive_elastic_standby')).toBe('Off');
    expect(value('human-row-aws_account')).toBe('123456789012 · us-west-2');
    expect(value('human-row-bot_policy:inbox-bot')).toBe('Does on its own: draft_reply');
    expect((screen.getByTestId('human-visibility-select-Beta') as HTMLSelectElement).value).toBe('owner-only');
    expect(get).toHaveBeenCalledTimes(1);
    expect(setGrant).not.toHaveBeenCalled();
    expect(updateConfig).not.toHaveBeenCalled();
  });

  it('a toolkit default is said as such; a part that could not be read is said in its group', async () => {
    const r = reply({ problems: [{ group: 'hives', why: 'RuntimeError: no database' }] });
    r.settings[0] = { ...r.settings[0], source: 'toolkit' };
    get.mockResolvedValue(r);
    render(<HumanSettingsTab />);
    expect((await screen.findByTestId('human-grant-widget')).textContent)
      .toContain('Default from your internal toolkit: sent as a code review its reviewers approve.');
    expect(within(screen.getByTestId('human-group-hives')).getByRole('alert').textContent)
      .toBe('Part of this group could not be read: RuntimeError: no database');
  });

  it('a read that fails says so', async () => {
    get.mockRejectedValue(new Error('down'));
    render(<HumanSettingsTab />);
    expect((await screen.findByTestId('human-load-error')).textContent).toBe('Could not read your settings.');
  });
});

describe('HumanSettingsTab — changing a setting', () => {
  it('the grant switch calls PUT /ship/grant and reads the settings again', async () => {
    setGrant.mockResolvedValue('off');
    render(<HumanSettingsTab />);
    const sw = await screen.findByTestId('human-grant-switch-widget');
    expect(sw.getAttribute('aria-checked')).toBe('true');
    fireEvent.click(sw);
    await waitFor(() => expect(setGrant).toHaveBeenCalledWith(REPO, 'off'));
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    expect(localStorage.getItem(`swarm.ship.answered:${REPO}`)).toBe('1');
  });

  it('the CI reader command: Change, then Save sends the trimmed command; empty sends null', async () => {
    setCiCommand.mockResolvedValue(undefined);
    render(<HumanSettingsTab />);
    fireEvent.click(await screen.findByTestId('human-ci-edit-widget'));
    fireEvent.change(screen.getByTestId('human-ci-input-widget'), { target: { value: '  ci-read --repo widget ' } });
    fireEvent.click(screen.getByTestId('human-ci-save-widget'));
    await waitFor(() => expect(setCiCommand).toHaveBeenCalledWith(REPO, 'ci-read --repo widget'));
    await waitFor(() => expect(screen.queryByTestId('human-ci-input-widget')).toBeNull());
    fireEvent.click(screen.getByTestId('human-ci-edit-widget'));
    fireEvent.change(screen.getByTestId('human-ci-input-widget'), { target: { value: '   ' } });
    fireEvent.click(screen.getByTestId('human-ci-save-widget'));
    await waitFor(() => expect(setCiCommand).toHaveBeenLastCalledWith(REPO, null));
  });

  it('a refusal shows the route\'s text and keeps the value', async () => {
    setGrant.mockRejectedValue(new ApiError({ code: 'not_the_person',
      message: "granting automatic pushes is the person's decision (asked by: agent)" }, 403));
    render(<HumanSettingsTab />);
    fireEvent.click(await screen.findByTestId('human-grant-switch-widget'));
    expect((await screen.findByTestId('human-repo-error-widget')).textContent)
      .toBe("granting automatic pushes is the person's decision (asked by: agent)");
    expect(screen.getByTestId('human-repo-error-widget').getAttribute('role')).toBe('alert');
    expect(screen.getByTestId('human-grant-switch-widget').getAttribute('aria-checked')).toBe('true');
    expect(get).toHaveBeenCalledTimes(1);
  });

  it('a CI command the route refuses shows its reason and keeps the form', async () => {
    setCiCommand.mockRejectedValue(new ApiError({ code: 'VALIDATION_FAILED',
      message: 'the CI reader command is not a command line (unbalanced quotes?)' }, 400));
    render(<HumanSettingsTab />);
    fireEvent.click(await screen.findByTestId('human-ci-edit-widget'));
    fireEvent.change(screen.getByTestId('human-ci-input-widget'), { target: { value: 'ci "' } });
    fireEvent.click(screen.getByTestId('human-ci-save-widget'));
    expect((await screen.findByTestId('human-repo-error-widget')).textContent)
      .toBe('the CI reader command is not a command line (unbalanced quotes?)');
    expect((screen.getByTestId('human-ci-input-widget') as HTMLInputElement).value).toBe('ci "');
  });

  it('a Brain\'s visibility is changed with its select; a refusal shows its text', async () => {
    setBrainVisibility.mockRejectedValueOnce(new ApiError({ code: 'not_found', message: 'there is no Brain "Beta"' }, 404));
    render(<HumanSettingsTab />);
    const select = await screen.findByTestId('human-visibility-select-Beta');
    fireEvent.change(select, { target: { value: 'internal-ok' } });
    await waitFor(() => expect(setBrainVisibility).toHaveBeenCalledWith('Beta', 'internal-ok'));
    expect((await screen.findByTestId('human-visibility-error-Beta')).textContent).toBe('there is no Brain "Beta"');
    setBrainVisibility.mockResolvedValueOnce(undefined);
    fireEvent.change(select, { target: { value: 'internal-ok' } });
    await waitFor(() => expect(screen.queryByTestId('human-visibility-error-Beta')).toBeNull());
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  });

  it('a Brain\'s harness switch sits beside its visibility and hides SwarmAI; a refusal shows its text', async () => {
    setBrainHarness.mockRejectedValueOnce(new ApiError({ code: 'caller_refused', message: 'the person\'s decision' }, 403));
    render(<HumanSettingsTab />);
    const row = await screen.findByTestId('human-visibility-Beta');
    const sw = within(row).getByTestId('human-harness-switch-Beta');
    expect(within(row).getByText('Hide SwarmAI from this Brain\'s repositories')).toBeTruthy();
    expect(sw.getAttribute('aria-checked')).toBe('false');
    fireEvent.click(sw);
    await waitFor(() => expect(setBrainHarness).toHaveBeenCalledWith('Beta', 'hidden'));
    expect((await screen.findByTestId('human-harness-error-Beta')).textContent).toBe('the person\'s decision');
    setBrainHarness.mockResolvedValueOnce(undefined);
    fireEvent.click(sw);
    await waitFor(() => expect(screen.queryByTestId('human-harness-error-Beta')).toBeNull());
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  });

  it('an unknown harness value reads as hidden, and the switch shows it again', async () => {
    const r = reply();
    r.settings = r.settings.map((x) => (x.key === 'brain_harness' ? { ...x, value: 'off', is_default: false } : x));
    get.mockResolvedValue(r);
    setBrainHarness.mockResolvedValue(undefined);
    render(<HumanSettingsTab />);
    const sw = await screen.findByTestId('human-harness-switch-Beta');
    expect(sw.getAttribute('aria-checked')).toBe('true');
    fireEvent.click(sw);
    await waitFor(() => expect(setBrainHarness).toHaveBeenCalledWith('Beta', 'shown'));
  });

  it('the person\'s own delivery hiding the toolkit\'s: one click hands it back', async () => {
    const r = reply();
    r.settings[2] = { ...r.settings[2], value: { method: 'push' }, source: 'person', toolkit_available: true };
    get.mockResolvedValue(r);
    clearDelivery.mockResolvedValue(undefined);
    render(<HumanSettingsTab />);
    expect((await screen.findByTestId('human-delivery-widget')).textContent)
      .toContain('Set by you for this repository; it wins over the toolkit.');
    fireEvent.click(screen.getByTestId('human-delivery-toolkit-widget'));
    await waitFor(() => expect(clearDelivery).toHaveBeenCalledWith(REPO));
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  });

  it('no toolkit delivery to go back to: no button', async () => {
    const r = reply();
    r.settings[2] = { ...r.settings[2], value: { method: 'push' }, source: 'person', toolkit_available: false };
    get.mockResolvedValue(r);
    render(<HumanSettingsTab />);
    await screen.findByTestId('human-delivery-widget');
    expect(screen.queryByTestId('human-delivery-toolkit-widget')).toBeNull();
  });

  it('a row with a richer editor opens it instead of editing here', async () => {
    render(<HumanSettingsTab />);
    fireEvent.click(await screen.findByTestId('human-open-hive_elastic_standby'));
    fireEvent.click(screen.getByTestId('human-open-aws_account'));
    fireEvent.click(screen.getByTestId('human-open-bot_policy:inbox-bot'));
    expect(events.map((e) => e.type)).toContain(OPEN_SWARM_OUT_SETTINGS);
    expect(events).toContainEqual({ type: OPEN_SETTINGS_EVENT, detail: { tab: 'aws-account' } });
    expect(events.find((e) => e.type === OPEN_BOT_EVENT)?.detail).toMatchObject({ bot: 'inbox-bot', tab: 'settings' });
  });
});

describe('HumanSettingsTab — in-place markers', () => {
  const markers = () => within(screen.getByTestId('human-markers'));
  const input = (label: string) => markers().getByLabelText(label) as HTMLInputElement;

  it('rows from the read; add, edit and remove, then Save sends the whole list', async () => {
    updateConfig.mockResolvedValue({ worktreeInplaceMarkers: [{ marker: 'b2', parent: 'p' }, { marker: '../c', parent: 'src' }] });
    render(<HumanSettingsTab />);
    await screen.findByTestId('human-markers');
    expect(input('Marker path, row 1').value).toBe('../ws.cfg');
    expect(input('Parent folder, row 1').value).toBe('src');
    fireEvent.change(input('Marker path, row 1'), { target: { value: ' b2 ' } });
    fireEvent.change(input('Parent folder, row 1'), { target: { value: 'p' } });
    fireEvent.click(markers().getByText('Add'));
    fireEvent.change(input('Parent folder, row 2'), { target: { value: 'src' } });
    fireEvent.change(input('Marker path, row 2'), { target: { value: '../c' } });
    fireEvent.click(markers().getByText('Save'));
    await waitFor(() => expect(updateConfig).toHaveBeenCalledWith({
      worktreeInplaceMarkers: [{ parent: 'p', marker: 'b2' }, { parent: 'src', marker: '../c' }],
    }));
    expect(await markers().findByText('Saved')).toBeTruthy();
    fireEvent.click(markers().getByLabelText('Remove row 2'));
    expect(markers().queryByLabelText('Marker path, row 2')).toBeNull();
  });

  it('a 422 shows each problem on the row it names and keeps the edited rows', async () => {
    const detail = 'worktree_inplace_markers[0]: "marker" must be a relative path with / separators; '
      + 'worktree_inplace_markers[1]: "parent" must be one directory name';
    updateConfig.mockRejectedValue(new ApiError({ code: 'VALIDATION_FAILED', message: detail }, 422));
    render(<HumanSettingsTab />);
    await screen.findByTestId('human-markers');
    fireEvent.change(input('Marker path, row 1'), { target: { value: '/abs' } });
    fireEvent.click(markers().getByText('Add'));
    fireEvent.change(input('Parent folder, row 2'), { target: { value: 'a/b' } });
    fireEvent.change(input('Marker path, row 2'), { target: { value: 'x' } });
    fireEvent.click(markers().getByText('Save'));
    const alerts = await markers().findAllByRole('alert');
    expect(alerts.map((a) => a.textContent)).toEqual([
      'Row 1: "marker" must be a relative path with / separators',
      'Row 2: "parent" must be one directory name',
    ]);
    expect(input('Marker path, row 1').value).toBe('/abs');
    expect(input('Parent folder, row 2').value).toBe('a/b');
  });
});
