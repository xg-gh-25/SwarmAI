/**
 * SettingsRail: is the page shown the current one, also when an older id opened it; does a
 * page say its state only once it is known; does it fold, by the person and where it is narrow?
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import { SettingsRail } from '../SettingsRail';
import { accountView, settingsConfig, show } from '../../settings/__tests__/harness';
import type { OverlayId } from '../overlayIds';

const m = vi.hoisted(() => ({ tab: undefined as string | undefined, set: vi.fn(), open: vi.fn(), account: vi.fn(), config: vi.fn(), get: vi.fn() }));
vi.mock('../../../contexts/LayoutContext', () => ({ useLayout: () => ({ settingsTab: m.tab, setSettingsTab: m.set }) }));
vi.mock('../../../contexts/OverlayContext', () => ({ useOverlay: () => ({ openOverlay: m.open }) }));
vi.mock('../../../contexts/ThemeContext', () => ({ useTheme: () => ({ theme: 'dark' }) }));
vi.mock('../../../services/awsAccount', () => ({ awsAccountService: { get: () => m.account() } }));
vi.mock('../../../services/settings', () => ({ settingsService: { getAPIConfiguration: () => m.config() } }));
vi.mock('../../../services/api', async (real) => ({ ...(await real<object>()), default: { get: (url: string) => m.get(url) } }));

const row = (id: string) => screen.getByTestId(`settings-page-${id}`);
const line = (id: string) => row(id).querySelector('.bt-row-line')?.textContent;
const current = () => screen.getAllByRole('button').filter((b) => b.getAttribute('aria-current')).map((b) => b.dataset.testid);
const rail = (active: OverlayId = 'settings') => show(<SettingsRail active={active} />);
const never = () => new Promise(() => {});

beforeEach(() => {
  for (const f of [m.set, m.open, m.account, m.config, m.get]) f.mockReset();
  m.tab = undefined;
  localStorage.clear();
  m.account.mockImplementation(never); m.config.mockImplementation(never); m.get.mockImplementation(never);
});
afterEach(() => vi.unstubAllGlobals());

describe('the page shown', () => {
  it.each([[undefined, 'general'], ['ai-models', 'account'], ['aws-account', 'account'], ['about', 'app'], ['channels', 'channels']])('%s is %s in the list', (tab, id) => {
    m.tab = tab;
    rail();
    expect(current()).toEqual([`settings-page-${id}`]);
  });

  it('a surface is its own row; a click opens each its way', () => {
    rail('usage');
    expect(current()).toEqual(['settings-page-usage']);
    fireEvent.click(row('account'));
    expect([m.set.mock.calls, m.open.mock.calls]).toEqual([[['account']], [['settings']]]);
    fireEvent.click(row('eval'));
    expect(m.open).toHaveBeenLastCalledWith('eval');
  });

  it('Alt+Down goes to the next page', () => {
    rail();
    fireEvent.keyDown(window, { key: 'ArrowDown', altKey: true });
    expect(m.set).toHaveBeenCalledWith('human-settings');
  });
});

describe('the second line', () => {
  it('nothing while nothing is known, nor when it cannot be read', async () => {
    m.account.mockRejectedValue(new Error('down')); m.get.mockRejectedValue(new Error('down'));
    rail();
    await act(async () => {});
    expect(line('general')).toBe('English · Dark');
    for (const id of ['account', 'eval', 'usage', 'channels', 'human-settings', 'capabilities']) expect(line(id), id).toBeUndefined();
  });

  it('what is true, once read', async () => {
    m.account.mockResolvedValue(accountView());
    m.config.mockResolvedValue(settingsConfig());
    m.get.mockImplementation(async (url: string) => ({ data: url === '/eval/health' ? { release: { verdict: 'release' } } : { total: { rows: 3, cost_usd: 4701, unpriced_tokens: 0, billed: 9 } } }));
    rail();
    await waitFor(() => expect(line('account')).toBe('Connected · Opus 5.5'));
    await waitFor(() => expect(line('eval')).toBe('Can be released'));
    await waitFor(() => expect(line('usage')).toBe('7 days $4,701'));
  });

  it.each([[{ state: 'needs_login' as const }, 'Needs you'], [{ state: 'unconnected' as const, account: null }, 'Not connected']])('%o', async (over, said) => {
    m.account.mockResolvedValue(accountView(over));
    rail();
    await waitFor(() => expect(line('account')).toBe(said));
  });

  it('an unfinished verdict says nothing', async () => {
    m.get.mockResolvedValue({ data: { release: { verdict: 'incomplete' }, total: { rows: 0 } } });
    rail();
    await act(async () => {});
    expect(line('eval')).toBeUndefined();
    expect(line('usage')).toBeUndefined();
  });
});

describe('folding', () => {
  const slim = () => screen.getByTestId('settings-rail').dataset.slim;

  it('by its button, and it is remembered', () => {
    const { unmount } = rail();
    fireEvent.click(screen.getByTestId('settings-slim'));
    expect(slim()).toBe('true');
    unmount();
    rail();
    expect(slim()).toBe('true');
  });

  it('by itself where the page is narrow, and then it cannot be unfolded over it', () => {
    let look = () => {};
    vi.stubGlobal('ResizeObserver', class { constructor(f: () => void) { look = f; } observe() {} disconnect() {} });
    const width = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(560);
    rail();
    expect(slim()).toBe('true');
    expect(screen.queryByTestId('settings-slim')).toBeNull();
    width.mockReturnValue(1000);
    act(() => look());
    expect(slim()).toBeUndefined();
    width.mockRestore();
  });
});
