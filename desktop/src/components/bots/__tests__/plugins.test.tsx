/**
 * Bot plugins (../botPlugin, design 2026-12-30-bots-as-plugins), with a made-up one.
 *
 * Invariants under test:
 *   - one line in the list (../plugins) is all: its row, page, settings, card on the "add" page,
 *     line on the overview and the name of its folder in "Get back" are there;
 *   - its page is loaded when it is opened, not before;
 *   - a part of it that throws says so in its own place: the roster, the other Bots and the rest
 *     of the page work, and the next Bot opened starts clean;
 *   - a Bot that could not start says so and why, and nothing of it is loaded or asked.
 */
import { lazy } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import i18n from '../../../i18n';
import { storeBackupService } from '../../../services/storeBackup';
import GetBack from '../../settings/app/GetBack';
import type { BotPlugin } from '../botPlugin';
import { openBots, row, serve } from './harness';

/** What the made-up plugin does: `breaks` names the part that throws. */
const world = vi.hoisted(() => ({ breaks: '', loaded: [] as string[], asked: [] as string[] }));
const part = (name: string) => {
  world.asked.push(name);
  if (world.breaks === name) throw new Error(`${name} broke`);
};
const opened = <P,>(name: string, Of: (p: P) => React.ReactNode) =>
  lazy(async () => { world.loaded.push(name); return { default: (p: P & object) => { part(name); return <>{Of(p)}</>; } }; });
const makeParts = () => ({
  Page: opened<{ id: string }>('page', ({ id }) => <p data-testid="weather-page">Page of {id}</p>),
  Settings: opened<{ id: string }>('settings', ({ id }) => <p data-testid="weather-settings">Settings of {id}</p>),
  AddCard: opened<{ onAdded: (id: string) => void }>('card', ({ onAdded }) => <button data-testid="weather-add" onClick={() => onAdded('weather')}>Add</button>),
});
/** Made before the shared modules load, which read the list as they do. */
const weather = vi.hoisted(() => ({ ids: ['weather', 'tides'], icon: 'cloud', hue: 5, storeNames: { 'Services/weather': 'ui.Settings.storeLibrary' } }) as unknown as BotPlugin);
// the one line in the list
vi.mock('../plugins', async (real) => ({ ...(await real<object>()), weather }));
Object.assign(weather, {
  name: () => { part('name'); return 'Weather'; },
  line: (r) => { part('line'); return `${String(r.status_params?.rain)} mm of rain`; },
  useHome: (r) => { part('home'); return { text: 'Take an umbrella', sub: `${String(r.status_params?.rain)} mm` }; },
} satisfies Pick<BotPlugin, 'name' | 'line' | 'useHome'>);

const ROW = row('weather', { kind: 'channel', group: 'external', name: undefined, status_params: { rain: 7 } });
const OTHER = row('signals', { kind: 'channel', group: 'external', name: undefined, fresh: 2 });
const byId = (id: string) => screen.getByTestId(id);
const open = async (id: string) => fireEvent.click(await screen.findByTestId(`bots-item-${id}`));

beforeEach(() => { Object.assign(world, { breaks: '', loaded: [], asked: [] }); Object.assign(weather, makeParts()); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('one line in the list', () => {
  it('gives its row, its line on the overview, its page, its settings and its card', async () => {
    serve({ roster: [ROW, OTHER] });
    openBots();
    const item = await screen.findByTestId('bots-item-weather');
    expect(item.textContent).toContain('Weather');
    expect(item.textContent).toContain('7 mm of rain');
    expect(item.textContent).toContain('cloud');
    expect(byId('bots-news-weather').textContent).toContain('Take an umbrella');
    expect(byId('bots-news-weather').textContent).toContain('7 mm');
    // nothing of it is loaded before it is opened
    expect(world.loaded).toEqual([]);
    fireEvent.click(item);
    expect((await screen.findByTestId('weather-page')).textContent).toBe('Page of weather');
    expect(world.loaded).toEqual(['page']);
    fireEvent.click(byId('bots-gear'));
    expect((await screen.findByTestId('weather-settings')).textContent).toBe('Settings of weather');
    await open('add');
    fireEvent.click(await screen.findByTestId('weather-add'));
    expect(await screen.findByTestId('weather-page')).toBeTruthy();
  });

  it('gives its folder a name in "Get back"', async () => {
    vi.spyOn(storeBackupService, 'files').mockResolvedValue({ snapshot: 's1', path: '', total: 1, cut: false,
      entries: [{ name: 'Services/weather', path: 'Services/weather', kind: 'folder', size: null, exists: true }] });
    render(<QueryClientProvider client={new QueryClient()}>
      <GetBack snapshots={[{ name: 's1', at: '2026-12-28T10:00:00Z' }]} onClose={vi.fn()} onRunning={vi.fn()} /></QueryClientProvider>);
    fireEvent.click(byId('backup-s1'));
    expect((await screen.findByTestId('backup-enter-Services/weather')).textContent).toContain('Library');
  });
});

describe('one that breaks costs only itself', () => {
  beforeEach(() => { vi.spyOn(console, 'error').mockImplementation(() => undefined); });
  const works = async () => {
    await open('signals');
    await waitFor(() => expect(byId('bots-work').getAttribute('data-bot')).toBe('signals'));
    expect(screen.queryByTestId('overlay-panel-error')).toBeNull();
    expect(byId('bot-title')).toBeTruthy();
  };

  it('its page: said there, with the roster and the other Bots working', async () => {
    world.breaks = 'page';
    serve({ roster: [ROW, OTHER] });
    openBots();
    await open('weather');
    expect((await screen.findByTestId('overlay-panel-error')).textContent).toContain('page broke');
    expect(byId('bots-work').contains(byId('overlay-panel-error'))).toBe(true);
    await works();
  });

  it('its page: the next plugin Bot opened starts clean', async () => {
    world.breaks = 'page';
    serve({ roster: [ROW, { ...ROW, id: 'tides' }] });
    openBots();
    await open('weather');
    await screen.findByTestId('overlay-panel-error');
    world.breaks = '';
    await open('tides');
    expect((await screen.findByTestId('weather-page')).textContent).toBe('Page of tides');
  });

  it('its settings, and its way back to the page', async () => {
    world.breaks = 'settings';
    serve({ roster: [ROW, OTHER] });
    openBots({ target: { bot: 'weather', tab: 'settings' } });
    expect((await screen.findByTestId('overlay-panel-error')).textContent).toContain('settings broke');
    fireEvent.click(byId('bots-gear'));
    expect(await screen.findByTestId('weather-page')).toBeTruthy();
    await works();
  });

  it('its card: the rest of the "add" page stands', async () => {
    world.breaks = 'card';
    serve({ roster: [ROW, OTHER] });
    openBots({ target: { bot: ':add' } });
    expect((await screen.findByTestId('overlay-panel-error')).textContent).toContain('card broke');
    expect(byId('bots-add').textContent).toContain('Add a Bot');
    await works();
  });

  it.each([['line', 'Weather'], ['name', 'weather']])('its %s: its row is there without it', async (what, says) => {
    world.breaks = what;
    serve({ roster: [ROW, OTHER] });
    openBots();
    expect((await screen.findByTestId('bots-item-weather')).textContent).toContain(says);
    await works();
  });

  it('its line on the overview: the overview says the others\'', async () => {
    world.breaks = 'home';
    const { jobs } = serve({ roster: [ROW, OTHER] });
    jobs.fetchRoster.mockResolvedValue([{ id: 'j', name: 'Nightly', consecutiveFailures: 1, enabled: true, lastRun: null, lastError: null, schedule: '', lastStatus: 'failed', type: 'script', source: 'user', totalRuns: 1 }]);
    openBots();
    expect(await screen.findByTestId('bots-news-:jobs')).toBeTruthy();
    expect(screen.queryByTestId('bots-news-weather')).toBeNull();
    expect(byId('bot-title')).toBeTruthy();
    await works();
  });
});

describe('one that could not start', () => {
  const DEAD = { ...ROW, status: 'offline', status_code: 'failed_to_load', status_reason: 'No module named clouds', status_params: {}, attention_count: null } as unknown as typeof ROW;
  afterEach(async () => { await i18n.changeLanguage('en'); });

  it.each([['en', 'Could not start', 'Weather could not start', 'The reason: No module named clouds', 'Weather: It could not start: No module named clouds'],
    ['zh', '没能启动', 'Weather没能启动', '原因：No module named clouds', 'Weather：没能启动：No module named clouds']])(
    'says so and why (%s), and nothing of it is loaded', async (lang, state, title, reason, onOverview) => {
      await i18n.changeLanguage(lang);
      serve({ roster: [DEAD, OTHER] });
      openBots();
      const item = await screen.findByTestId('bots-item-weather');
      expect(item.querySelector('.bt-row-line')!.textContent).toBe(state);
      expect(byId('bots-stopped').textContent).toBe(onOverview);
      expect(screen.queryByTestId('bots-stopped-action')).toBeNull();   // its settings are not there to go to
      expect(screen.queryByTestId('bots-unknown')).toBeNull();
      expect(screen.queryByTestId('bots-news-weather')).toBeNull();
      fireEvent.click(item);
      expect(byId('bot-calm').textContent).toContain(title);
      expect(byId('bot-calm').textContent).toContain(reason);
      expect(screen.queryByTestId('bots-gear')).toBeNull();
      expect(screen.queryByTestId('bot-stop')).toBeNull();              // said once
      await open('add');
      await screen.findByTestId('bots-add');
      expect(world.loaded).toEqual([]);
      expect(world.asked.filter((x) => x !== 'name')).toEqual([]);
    });

  it('a link to its settings says the same; the other Bots open', async () => {
    serve({ roster: [DEAD, OTHER] });
    openBots({ target: { bot: 'weather', tab: 'settings' } });
    expect((await screen.findByTestId('bot-calm')).textContent).toContain('could not start');
    expect(byId('bots-work').querySelector('[data-narrow]')).toBeNull();
    await open('signals');
    expect(await screen.findByTestId('bot-title')).toBeTruthy();
    expect(world.loaded).toEqual([]);
  });

  it('the "add" page opened before the list is read asks for no card until it is', async () => {
    const { bots } = serve();
    let answer: (v: unknown) => void = () => undefined;
    bots.roster.mockReturnValue(new Promise((r) => { answer = r; }));
    openBots({ target: { bot: ':add' } });
    await screen.findByTestId('bots-add');
    await act(async () => undefined);
    expect(world.loaded).toEqual([]);
    await act(async () => answer({ bots: [DEAD], channels_readable: true }));
    await screen.findByTestId('bots-item-weather');
    expect(world.loaded).toEqual([]);
  });

  it('a list that cannot be read takes no card away', async () => {
    const { bots } = serve();
    bots.roster.mockRejectedValue(new Error('down'));
    openBots({ target: { bot: ':add' } });
    expect(await screen.findByTestId('weather-add')).toBeTruthy();
  });

  it('the reason in the code\'s own words comes before the backend\'s sentence', async () => {
    serve({ roster: [{ ...DEAD, status_reason: 'It could not start: x', status_params: { reason: 'x' } }] });
    openBots({ target: { bot: 'weather' } });
    expect((await screen.findByTestId('bot-calm')).textContent).toContain('The reason: x');
  });
});
