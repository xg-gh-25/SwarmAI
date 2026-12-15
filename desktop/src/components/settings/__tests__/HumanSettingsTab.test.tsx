/**
 * HumanSettingsTab: the standing decisions only the person makes, from one read
 * (GET /human-settings), changed through the existing write routes.
 *
 * Questions these tests answer (the services are mocked at their boundary; the tab is the
 * real one):
 *  - each group shows its rows with their values and a muted note for a default or a
 *    toolkit value; a group with no rows (its feature not in use) is not shown; a part the
 *    backend could not read is said in its group;
 *  - the ship grant is one rule line plus only the repositories that differ from it; the
 *    repositories that follow it are behind a disclosure, each still with its switch;
 *  - the grant switch calls the existing ship route, and the tab reads the settings again
 *    afterwards; a refusal shows the route's own text;
 *  - a Brain's visibility to Bots is changed with its select (PUT through botsService); a
 *    refusal shows its text;
 *  - a row with a richer editor opens it (Swarm Out settings, the AWS account tab, the
 *    Bot's settings) instead of editing here.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../../services/api';
import type { HumanSetting, HumanSettings } from '../../../services/humanSettings';
import { OPEN_BOT_EVENT, OPEN_SETTINGS_EVENT, OPEN_SWARM_OUT_SETTINGS } from '../../common/settingsEvents';

const get = vi.fn<() => Promise<HumanSettings>>();
vi.mock('../../../services/humanSettings', () => ({ humanSettingsService: { get: () => get() } }));
const setGrant = vi.fn();
vi.mock('../../../services/ship', () => ({
  shipService: { setGrant: (...a: unknown[]) => setGrant(...a) },
}));
const setBrainVisibility = vi.fn();
vi.mock('../../../services/bots', () => ({
  botsService: { setBrainVisibility: (...a: unknown[]) => setBrainVisibility(...a) },
}));

import HumanSettingsTab from '../HumanSettingsTab';

const REPO = '/u/code/widget';
const repoScope = (name: string) => ({ kind: 'repository' as const, path: name === 'widget' ? REPO : `/u/code/${name}`,
  name, branch: 'main', brains: ['Alpha'] });
const endpoint = (method: string, path: string) => ({ kind: 'endpoint' as const, method, path, body: {} });
const editor = (name: string, path: string, bot?: string) =>
  ({ kind: 'editor' as const, editor: name, method: 'PUT', path, body: {}, ...(bot ? { bot } : {}) });
const row = (o: Partial<HumanSetting> & Pick<HumanSetting, 'id' | 'key' | 'group' | 'value' | 'change'>): HumanSetting => ({
  what: 'A setting.', scope: { kind: 'global' }, default: null, is_default: false, source: 'person', ...o,
});
const grant = (name: string, value: string, source: string, follows: boolean): HumanSetting =>
  row({ id: `ship_grant:${repoScope(name).path}`, key: 'ship_grant', group: 'delivery', value, source,
        is_default: source === 'default', scope: repoScope(name), follows_rule: follows,
        change: endpoint('PUT', '/api/ship/grant') });

function reply(over: Partial<HumanSettings> = {}): HumanSettings {
  return {
    groups: ['delivery', 'hives', 'aws', 'bots', 'inbox'],
    problems: [],
    rules: { ship_grant: { key: 'ship_grant', value: 'auto', source: 'toolkit', count: 2, total: 3 } },
    settings: [
      grant('alpha', 'auto', 'toolkit', true),
      grant('beta', 'auto', 'toolkit', true),
      grant('widget', 'off', 'person', false),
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
    ],
    ...over,
  };
}

const events: { type: string; detail: unknown }[] = [];
const listen = (e: Event) => events.push({ type: e.type, detail: (e as CustomEvent).detail });

beforeEach(() => {
  for (const m of [get, setGrant, setBrainVisibility]) m.mockReset();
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
  it('each group with its rows, values and notes; a group with no rows is not shown', async () => {
    render(<HumanSettingsTab />);
    await screen.findByTestId('human-settings');
    expect(screen.getByText('Only you can change these.', { exact: false })).toBeTruthy();
    expect(screen.getAllByRole('heading').map((h) => h.textContent))
      .toEqual(['Delivery and push', 'Hives', 'AWS account', 'Bots']);   // no inbox rows: no group
    expect(value('human-row-hive_elastic_standby')).toBe('Off');
    expect(value('human-row-aws_account')).toBe('123456789012 · us-west-2');
    expect(value('human-row-bot_policy:inbox-bot')).toBe('Does on its own: draft_reply');
    expect((screen.getByTestId('human-visibility-select-Beta') as HTMLSelectElement).value).toBe('owner-only');
    expect(get).toHaveBeenCalledTimes(1);
    expect(setGrant).not.toHaveBeenCalled();
  });

  it('none of the configuration rows is shown, and no file is named', async () => {
    render(<HumanSettingsTab />);
    await screen.findByTestId('human-settings');
    expect(screen.queryByText('Running work')).toBeNull();
    expect(screen.queryByText(/CI reader|Delivered by|Internal toolkit|Edited in place|Elastic Workers image/)).toBeNull();
    expect(screen.queryByText(/yourself; no button changes it/)).toBeNull();
  });

  it('the ship grant: one rule line, then only the repositories that differ', async () => {
    render(<HumanSettingsTab />);
    expect((await screen.findByTestId('human-grant-rule-text')).textContent)
      .toBe('2 repositories: SwarmAI delivers on its own, set by your internal toolkit');
    const differ = screen.getByTestId('human-grant-differ');
    expect(differ.textContent).toContain('1 repository differs from this:');
    expect(within(differ).getByTestId('human-grant-widget-value').textContent).toBe('No');
    // the repositories that follow the rule are not listed one by one until asked
    expect(screen.queryByTestId('human-grant-alpha')).toBeNull();
    expect(screen.queryByTestId('human-grant-beta')).toBeNull();
    fireEvent.click(screen.getByTestId('human-grant-rule-toggle'));
    const list = screen.getByTestId('human-grant-rule-list');
    expect(within(list).getByTestId('human-grant-switch-alpha').getAttribute('aria-checked')).toBe('true');
    expect(within(list).getByTestId('human-grant-beta').textContent)
      .toContain('Default from your internal toolkit: sent as a code review its reviewers approve.');
    expect(within(list).queryByTestId('human-grant-widget')).toBeNull();
  });

  it('every repository following the rule: the line alone, no list of differing ones', async () => {
    const r = reply();
    r.settings = r.settings.filter((x) => x.id !== `ship_grant:${REPO}`);
    r.rules = { ship_grant: { key: 'ship_grant', value: 'off', source: 'default', count: 2, total: 2 } };
    r.settings = r.settings.map((x) => (x.key === 'ship_grant' ? { ...x, value: 'off', source: 'default', is_default: true } : x));
    get.mockResolvedValue(r);
    render(<HumanSettingsTab />);
    expect((await screen.findByTestId('human-grant-rule-text')).textContent)
      .toBe('2 repositories: SwarmAI does not deliver on its own, the default');
    expect(screen.queryByTestId('human-grant-differ')).toBeNull();
  });

  it('a part that could not be read is said in its group', async () => {
    get.mockResolvedValue(reply({ problems: [{ group: 'hives', why: 'RuntimeError: no database' }] }));
    render(<HumanSettingsTab />);
    expect((await screen.findByTestId('human-group-hives')).querySelector('[role="alert"]')?.textContent)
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
    setGrant.mockResolvedValue('auto');
    render(<HumanSettingsTab />);
    const sw = await screen.findByTestId('human-grant-switch-widget');
    expect(sw.getAttribute('aria-checked')).toBe('false');
    fireEvent.click(sw);
    await waitFor(() => expect(setGrant).toHaveBeenCalledWith(REPO, 'auto'));
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    expect(localStorage.getItem(`swarm.ship.answered:${REPO}`)).toBe('1');
  });

  it('a refusal shows the route\'s text and keeps the value', async () => {
    setGrant.mockRejectedValue(new ApiError({ code: 'not_the_person',
      message: "granting automatic pushes is the person's decision (asked by: agent)" }, 403));
    render(<HumanSettingsTab />);
    fireEvent.click(await screen.findByTestId('human-grant-switch-widget'));
    expect((await screen.findByTestId('human-repo-error-widget')).textContent)
      .toBe("granting automatic pushes is the person's decision (asked by: agent)");
    expect(screen.getByTestId('human-repo-error-widget').getAttribute('role')).toBe('alert');
    expect(screen.getByTestId('human-grant-switch-widget').getAttribute('aria-checked')).toBe('false');
    expect(get).toHaveBeenCalledTimes(1);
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
