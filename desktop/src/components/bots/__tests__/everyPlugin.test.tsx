/**
 * Every Bot plugin in the list (../plugins), each by itself: a new one is under these tests with its
 * line there, and its folder needs none of them.
 *
 * Invariants under test, for each:
 *   - its page, its settings, its settings of a Bot that reads through it and its part of the
 *     "add" page load and open, in English and in Chinese, with nothing of it answered yet and no
 *     text shown as its key;
 *   - its ids, the sources it draws and its folder names are those its manifest declares;
 *   - each text it names is there in both languages;
 *   - when its page or its settings throw, that is said there, and another Bot opens.
 */
import { lazy } from 'react';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import i18n from '../../../i18n';
import type { BotPlugin } from '../botPlugin';
import * as list from '../plugins';
import { detail, openBots, row, serve } from './harness';

const PLUGINS = Object.entries(list) as [string, BotPlugin][];
const manifest = (name: string) => readFileSync(join(__dirname, '../../../../../backend/bot_plugins', name, 'manifest.py'), 'utf8');
/** The names in *what* of the manifest: the strings of a tuple, the keys of a dict. */
function declared(name: string, what: string): string[] {
  const body = new RegExp(`^${what} = ([({][\\s\\S]*?[)}])(?=\\n\\S|\\n*$)`, 'm').exec(manifest(name))?.[1] ?? '';
  return [...body.matchAll(body.startsWith('(') ? /"([^"]+)"/g : /^(?:\{| {4})"([^"]+)":/gm)].map((m) => m[1]);
}

/** A Bot this plugin draws: its own, or one of the person's that reads what it brings. */
function botOf(name: string, plugin: BotPlugin) {
  const inputs = declared(name, 'INPUTS');
  const own = plugin.ids[0];
  const id = own ?? 'a-bot';
  const mine = !own || declared(name, 'TEMPLATES').includes(own);
  const base = detail(id);
  return { id, roster: row(id, { plugin: name, ...(mine ? {} : { kind: 'channel' as const, group: 'external' as const, name: undefined }) }),
    details: mine ? [detail(id, { plugin: name, definition: { ...base.definition, inputs }, accepted: { ...base.accepted, inputs } } as never)] : [] };
}
const other = row('plain', { plugin: '' });
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });
const work = () => screen.getByTestId('bots-work');
const broken = () => screen.queryByTestId('overlay-panel-error');

beforeEach(() => {
  // what the harness does not answer is never answered: a page opens without it
  vi.stubGlobal('XMLHttpRequest', class {
    upload = { addEventListener: () => undefined };
    open() { /* not looked at */ } setRequestHeader() { /* not looked at */ } addEventListener() { /* no answer */ } send() { /* never answered */ } abort() { /* gone */ }
  });
});
afterEach(async () => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); await i18n.changeLanguage('en'); });

describe.each(PLUGINS)('%s', (name, plugin) => {
  it.each(['en', 'zh'])('opens everything it has (%s)', async (lang) => {
    await i18n.changeLanguage(lang);
    const { id, roster, details } = botOf(name, plugin);
    serve({ roster: [roster, other], details: [...details, detail('plain')] });
    openBots();
    fireEvent.click(await screen.findByTestId(`bots-item-${id}`));
    await waitFor(() => expect(work().getAttribute('data-bot')).toBe(id));
    const opened = async (where: string) => {
      await settle();
      expect(broken(), where).toBeNull();
      expect(work().textContent, where).not.toBe('');
      expect(screen.getByTestId('bots-overlay').textContent, where).not.toMatch(/\bui\.[A-Z]\w+\./);
    };
    await opened('its page');
    fireEvent.click(await screen.findByTestId('bots-gear'));
    await opened('its settings');
    fireEvent.click(screen.getByTestId('bots-item-add'));
    await screen.findByTestId('bots-add');
    await opened('its part of the "add" page');
  });

  it('says what its manifest says', () => {
    expect([...plugin.ids].sort()).toEqual([...declared(name, 'IDS'), ...declared(name, 'TEMPLATES')].sort());
    expect(Object.keys(plugin.sources ?? {}).sort()).toEqual(declared(name, 'SOURCES').sort());
    expect(Object.keys(plugin.storeNames ?? {}).sort()).toEqual(declared(name, 'PRIVATE_DIRS').sort());
  });

  it('has every text it names, in both languages', () => {
    const dir = join(__dirname, '../../../botPlugins', name);
    const files = (readdirSync(dir, { recursive: true }) as string[]).filter((f) => /\.tsx?$/.test(f) && !/__tests__/.test(f));
    const keys = [...new Set(files.flatMap((f) => [...readFileSync(join(dir, f), 'utf8').matchAll(/['"`](ui\.\w+(?:\.\w+)+)['"`]/g)].map((m) => m[1])))];
    expect(keys.length).toBeGreaterThan(3);
    expect(['en', 'zh'].flatMap((lng) => keys.filter((k) => !i18n.exists(k, { lng, fallbackLng: [], count: 2 })).map((k) => `${lng}: ${k}`))).toEqual([]);
  });

  it('costs only itself when it throws', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const was = { ...plugin };
    const throws = lazy(async () => ({ default: () => { throw new Error('it broke'); } }));
    const say = () => { throw new Error('it broke'); };
    Object.assign(plugin, { Page: throws, line: say, name: say, useHome: say, ...(plugin.Settings && { Settings: throws }), ...(plugin.AddCard && { AddCard: throws }) });
    try {
      const { id, roster, details } = botOf(name, plugin);
      serve({ roster: [roster, other], details: [...details, detail('plain')] });
      openBots();
      fireEvent.click(await screen.findByTestId(`bots-item-${id}`));
      expect((await screen.findByTestId('overlay-panel-error')).textContent).toContain('it broke');
      fireEvent.click(screen.getByTestId('bots-item-plain'));
      await waitFor(() => expect(work().getAttribute('data-bot')).toBe('plain'));
      expect(await screen.findByTestId('bot-title')).toBeTruthy();
      expect(broken()).toBeNull();
    } finally {
      for (const k of Object.keys(plugin)) if (!(k in was)) delete (plugin as unknown as Record<string, unknown>)[k];
      Object.assign(plugin, was);
    }
  });
});
