/**
 * AllowPage (Settings, Who may do what): the standing decisions only the person makes, from one read
 * (GET /human-settings), changed through the existing write routes.
 *
 * Questions these tests answer (the services are mocked at their boundary; the page is the
 * real one):
 *  - each group shows its rows with their values and a muted note for a default or a
 *    toolkit value; a group with no rows (its feature not in use) is not shown; a part the
 *    backend could not read is said in its group;
 *  - the ship grant is one row that opens to the repositories that follow it, each still with
 *    its switch, plus the repositories that differ;
 *  - the grant switch calls the existing ship route, and the tab reads the settings again
 *    afterwards; a refusal shows the route's own text;
 *  - a Bot and a channel are rows named as the Bots page names them, which lead to the Bot's
 *    settings instead of editing here;
 *  - the AWS account and the machines are not listed: two tiles lead to where they are;
 *  - a read that failed can be tried again.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../../services/api';
import type { HumanSetting, HumanSettings } from '../../../services/humanSettings';
import { OPEN_BOT_EVENT, OPEN_SETTINGS_EVENT, OPEN_SWARM_OUT_SETTINGS } from '../../common/settingsEvents';

const get = vi.fn<() => Promise<HumanSettings>>();
vi.mock('../../../services/humanSettings', () => ({ humanSettingsService: { get: () => get() } }));
const setGrant = vi.fn();
vi.mock('../../../services/ship', () => ({
  shipService: { setGrant: (...a: unknown[]) => setGrant(...a) },
}));

const setCloud = vi.fn();
vi.mock('../../../services/hive', () => ({ hiveService: { setCloudPublicOnly: (...a: unknown[]) => setCloud(...a) } }));
const roster = vi.fn();
vi.mock('../../../services/bots', () => ({ botsService: { roster: () => roster() } }));

import AllowPage from '../AllowPage';
import { show } from './harness';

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
      row({ id: 'bot_paused:inbox-bot', key: 'bot_paused', group: 'bots', scope: { kind: 'bot', id: 'inbox-bot', name: 'inbox-bot' },
            value: false, change: editor('bot-settings', '/api/bots/inbox-bot/pause', 'inbox-bot') }),
    ],
    ...over,
  };
}

const events: { type: string; detail: unknown }[] = [];
const listen = (e: Event) => events.push({ type: e.type, detail: (e as CustomEvent).detail });

beforeEach(() => {
  for (const m of [get, setGrant, setCloud, roster]) m.mockReset();
  roster.mockResolvedValue({ bots: [], channels_readable: true });
  get.mockResolvedValue(reply());
  events.length = 0;
  for (const t of [OPEN_SETTINGS_EVENT, OPEN_SWARM_OUT_SETTINGS, OPEN_BOT_EVENT]) window.addEventListener(t, listen);
});
afterEach(() => {
  cleanup();
  for (const t of [OPEN_SETTINGS_EVENT, OPEN_SWARM_OUT_SETTINGS, OPEN_BOT_EVENT]) window.removeEventListener(t, listen);
});

const value = (testId: string) => screen.getByTestId(`${testId}-value`).textContent;

describe('AllowPage — what it shows', () => {
  it('each group with its rows, values and notes; a group with no rows is not shown', async () => {
    show(<AllowPage />);
    await screen.findByTestId('human-settings');
    expect(screen.getByText('Only you can change this page', { exact: false })).toBeTruthy();
    // no inbox rows: no group; the account and the machines are the tiles at the end
    expect(screen.getAllByTestId(/^human-group-/).map((g) => g.getAttribute('data-testid'))).toEqual(['human-group-delivery', 'human-group-bots']);
    expect(within(screen.getByTestId('human-group-bots')).getByRole('heading').textContent).toBe('Bots');
    expect(screen.queryByTestId('human-row-aws_account')).toBeNull();
    expect(screen.queryByTestId('human-row-hive_elastic_standby')).toBeNull();
    expect(screen.getByTestId('human-row-bot_paused:inbox-bot').textContent).toContain('inbox-bot');
    expect(value('human-row-bot_paused:inbox-bot')).toBe('Running');
    expect(get).toHaveBeenCalledTimes(1);
    expect(setGrant).not.toHaveBeenCalled();
  });

  it('a Bot has the name the Bots page gives it; a channel says whether it is read, and where that comes from', async () => {
    roster.mockResolvedValue({ bots: [{ id: 'af-cr', kind: 'bot', group: 'work', name: 'Factory CR', status: 'running', waits: {}, fresh: 0 }], channels_readable: true });
    const source = (id: string, name: string, value: boolean) => row({ id: `inbox_source:${id}`, key: 'inbox_source', group: 'inbox', value,
      is_default: value, source: value ? 'default' : 'person', scope: { kind: 'inbox_source', id, name }, change: editor('bot-settings', '/api/inbox/sources/x', 'inbox') });
    const r = reply();
    r.settings.push(row({ id: 'bot_paused:af-cr', key: 'bot_paused', group: 'bots', scope: { kind: 'bot', id: 'af-cr', name: 'af-cr' }, value: true,
      change: editor('bot-settings', '/api/bots/af-cr/pause', 'af-cr') }), source('slack', 'Slack', true), source('mail', 'Mail', false));
    get.mockResolvedValue(r);
    show(<AllowPage />);
    await waitFor(() => expect(screen.getByTestId('human-row-bot_paused:af-cr').textContent).toContain('Factory CR'));
    expect(value('human-row-bot_paused:af-cr')).toBe('Paused');
    expect(screen.getByTestId('human-row-inbox_source:slack').textContent).toContain('Default');
    expect([value('human-row-inbox_source:slack'), value('human-row-inbox_source:mail')]).toEqual(['Read', 'Not read']);
    expect(screen.getByTestId('human-row-inbox_source:mail').textContent).not.toContain('Default');
    fireEvent.click(screen.getByTestId('human-open-inbox_source:mail'));
    expect(events.find((e) => e.type === OPEN_BOT_EVENT)?.detail).toMatchObject({ bot: 'inbox', tab: 'settings' });
  });

  it('whether the cloud ones take only public content is a switch among the Hives, the other Hive rows not listed', async () => {
    const at = (on: boolean) => {
      const r = reply();
      r.settings.push(row({ id: 'cloud_public_only', key: 'cloud_public_only', group: 'hives', value: on, default: false, change: endpoint('PUT', '/api/hive/cloud-public-only') }));
      return r;
    };
    get.mockResolvedValueOnce(at(false)).mockResolvedValue(at(true));
    setCloud.mockRejectedValueOnce(new ApiError({ code: 'HTTP_403', message: 'only the person' }, 403)).mockResolvedValue(undefined);
    show(<AllowPage />);
    const it = await screen.findByTestId('human-cloud-switch');
    expect(screen.queryByTestId('human-row-hive_elastic_standby')).toBeNull();
    expect(it).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(it);
    await waitFor(() => expect(screen.getByTestId('human-cloud-public-only').textContent).toContain('Not saved'));
    expect(it).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(it);
    await waitFor(() => expect(screen.getByTestId('human-cloud-switch')).toHaveAttribute('aria-checked', 'true'));
    expect(setCloud).toHaveBeenLastCalledWith(true);
  });

  it('a kind of setting this page does not know still says what it is', async () => {
    const r = reply();
    r.settings.push(row({ id: 'new:b', key: 'new_key', group: 'bots', what: 'How many it may send a day.', value: 5, scope: { kind: 'bot', id: 'b', name: 'my-bot' }, change: endpoint('PUT', '/x') }));
    get.mockResolvedValue(r);
    show(<AllowPage />);
    const it = await screen.findByTestId('human-row-new:b');
    expect(it.textContent).toMatch(/my-bot.*How many it may send a day\..*5/);
    expect(within(it).queryByRole('button')).toBeNull();   // it leads nowhere
  });

  it('none of the configuration rows is shown, and no file is named', async () => {
    show(<AllowPage />);
    await screen.findByTestId('human-settings');
    expect(screen.queryByText('Running work')).toBeNull();
    expect(screen.queryByText(/CI reader|Delivered by|Internal toolkit|Edited in place|Elastic Workers image/)).toBeNull();
    expect(screen.queryByText(/yourself; no button changes it/)).toBeNull();
  });

  it('the ship grant: one row for the rule, then only the repositories that differ', async () => {
    show(<AllowPage />);
    expect((await screen.findByTestId('human-grant-rule-text')).textContent)
      .toBe('2 repositories: SwarmAI delivers on its own');
    expect(screen.getByTestId('human-grant-rule').textContent).toContain('Set by your internal toolkit');
    const differ = screen.getByTestId('human-grant-differ');
    expect(within(differ).getAllByRole('switch')).toHaveLength(1);
    expect(within(differ).getByTestId('human-grant-switch-widget').getAttribute('aria-checked')).toBe('false');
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
    show(<AllowPage />);
    expect((await screen.findByTestId('human-grant-rule-text')).textContent)
      .toBe('2 repositories: SwarmAI does not deliver on its own');
    expect(screen.getByTestId('human-grant-rule').textContent).toContain('Default');
    expect(screen.queryByTestId('human-grant-differ')).toBeNull();
  });

  it('a granted repository says where it sends; a grant with no recorded URL asks to grant again', async () => {
    const r = reply();
    r.settings = r.settings.map((x) => (x.id === `ship_grant:${REPO}`
      ? { ...x, value: 'auto', source: 'person', ship_url: 'git@github.com:acme/widget.git' } : x));
    r.settings.push({ ...grant('gamma', 'auto', 'person', false), ship_url: null });
    get.mockResolvedValue(r);
    show(<AllowPage />);
    expect((await screen.findByTestId('human-grant-url-widget')).textContent)
      .toBe('After its checks, sent on its own to git@github.com:acme/widget.git');
    expect(screen.getByTestId('human-grant-url-gamma').textContent)
      .toBe('Grant again to confirm where it sends');
  });

  it('a part that could not be read is said in its group, and can be read again', async () => {
    get.mockResolvedValue(reply({ problems: [{ group: 'bots', why: 'RuntimeError: no database' }] }));
    show(<AllowPage />);
    const said = await screen.findByTestId('human-problem-bots');
    expect(screen.getByTestId('human-group-bots').contains(said)).toBe(true);
    expect(said.getAttribute('role')).toBe('alert');
    expect(said.textContent).toContain('Part of this group could not be read: RuntimeError: no database');
    get.mockResolvedValue(reply());
    fireEvent.click(screen.getByTestId('human-problem-bots-retry'));
    await waitFor(() => expect(screen.queryByTestId('human-problem-bots')).toBeNull());
  });

  it('a read that fails says so', async () => {
    get.mockRejectedValue(new Error('down'));
    show(<AllowPage />);
    expect((await screen.findByTestId('human-load-error')).textContent).toContain('Could not read your settings.');
    get.mockResolvedValue(reply());
    fireEvent.click(screen.getByTestId('human-load-error-retry'));
    await screen.findByTestId('human-settings');
    expect(screen.queryByTestId('human-load-error')).toBeNull();
  });
});

describe('AllowPage — changing a setting', () => {
  it('the grant switch calls PUT /ship/grant and reads the settings again', async () => {
    setGrant.mockResolvedValue('auto');
    show(<AllowPage />);
    const sw = await screen.findByTestId('human-grant-switch-widget');
    expect(sw.getAttribute('aria-checked')).toBe('false');
    fireEvent.click(sw);
    await waitFor(() => expect(setGrant).toHaveBeenCalledWith(REPO, 'auto', undefined));
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    expect(localStorage.getItem(`swarm.ship.answered:${REPO}`)).toBe('1');
  });

  it('a repository not granted says where a grant would send, and the grant sends that URL back', async () => {
    const r = reply();
    r.settings = r.settings.map((x) => (x.id === `ship_grant:${REPO}`
      ? { ...x, ship_url: 'git@github.com:acme/widget.git' } : x));
    get.mockResolvedValue(r);
    setGrant.mockResolvedValue('auto');
    show(<AllowPage />);
    expect((await screen.findByTestId('human-grant-url-widget')).textContent)
      .toBe('Would send to git@github.com:acme/widget.git');
    fireEvent.click(screen.getByTestId('human-grant-switch-widget'));
    await waitFor(() => expect(setGrant).toHaveBeenCalledWith(REPO, 'auto', 'git@github.com:acme/widget.git'));
  });

  it('a repository whose origin is no URL SHIP uses cannot be turned on, and says why', async () => {
    const r = reply();
    r.settings = r.settings.map((x) => (x.id === `ship_grant:${REPO}` ? { ...x, ship_url: null } : x));
    get.mockResolvedValue(r);
    show(<AllowPage />);
    expect((await screen.findByTestId('human-grant-url-widget')).textContent)
      .toBe('SwarmAI cannot send to this repository\'s remote address');
    const sw = screen.getByTestId('human-grant-switch-widget') as HTMLButtonElement;
    expect(sw.disabled).toBe(true);
    fireEvent.click(sw);
    expect(setGrant).not.toHaveBeenCalled();
  });

  it('a refusal shows the route\'s text and keeps the value', async () => {
    setGrant.mockRejectedValue(new ApiError({ code: 'not_the_person',
      message: "granting automatic pushes is the person's decision (asked by: agent)" }, 403));
    show(<AllowPage />);
    fireEvent.click(await screen.findByTestId('human-grant-switch-widget'));
    expect((await screen.findByTestId('human-repo-error-widget')).textContent)
      .toBe("granting automatic pushes is the person's decision (asked by: agent)");
    expect(screen.getByTestId('human-repo-error-widget').getAttribute('role')).toBe('alert');
    expect(screen.getByTestId('human-grant-switch-widget').getAttribute('aria-checked')).toBe('false');
    expect(get).toHaveBeenCalledTimes(1);
  });

  it('a row with a richer editor opens it instead of editing here', async () => {
    show(<AllowPage />);
    await screen.findByTestId('human-settings');
    fireEvent.click(screen.getByTestId('human-open-machines'));
    fireEvent.click(screen.getByTestId('human-open-account'));
    fireEvent.click(screen.getByTestId('human-open-bot_paused:inbox-bot'));
    expect(events.map((e) => e.type)).toContain(OPEN_SWARM_OUT_SETTINGS);
    expect(events).toContainEqual({ type: OPEN_SETTINGS_EVENT, detail: { tab: 'account' } });
    expect(events.find((e) => e.type === OPEN_BOT_EVENT)?.detail).toMatchObject({ bot: 'inbox-bot', tab: 'settings' });
  });
});
