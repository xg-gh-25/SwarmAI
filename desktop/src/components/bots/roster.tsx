/**
 * roster — every Bot on the left of the page, always in sight and in the same place: its own
 * mark says which it is, its second line what it has, its number how many things wait for the
 * person there. A Bot with nothing to say takes one line. Groups: work, external, on a
 * schedule. The numbers are the backend's (GET /bots/roster `waits`, core/bots/cards): their
 * sum is the number on the Bots key of the left nav, so the two never differ. External Bots
 * say what is new in words and add nothing to that number.
 *
 * Above ten rows it has a search; Alt+Up / Alt+Down walk it; it folds to its marks.
 *
 * What a Bot plugin's row looks like and says comes from the plugin (./botPlugin); each kind of
 * what waits says itself (./waits).
 *
 * @exports BotRow, rosterRows, waitsLong, Roster
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { RosterRow } from '../../services/bots';
import type { JobRosterRow } from '../../services/jobs';
import { didNotStart, type T } from '../layout/botsText';
import { lineOf, nameOf, pluginOf, plugins, type BotPlugin } from './botPlugin';
import { jobHealth } from './jobHealth';
import { ADD, HOME, Ic, JOBS, Mark, isTextField } from './kit';
import { ASKS, DRAFT, waitsOf } from './waits';
import { isMac } from '../../utils/platform';

const ALT = isMac() ? '⌥' : 'Alt+';

/** Rows from which the roster has a search. */
const SEARCH_FROM = 10;

export interface BotRow {
  key: string;
  name: string;
  group: 'work' | 'external' | 'schedule';
  icon: string;
  hue: number;
  /** what waits for the person there */
  count: number;
  /** it could not be read */
  unknown?: boolean;
  /** its second line; '' for a quiet Bot */
  line: string;
  tone?: 'error' | 'warning' | 'off';
  toneLabel?: string;
  /** absent for the jobs, and for a Bot shown before the roster is read */
  row?: RosterRow;
  /** what draws it; absent: the page every Bot has */
  plugin?: BotPlugin;
}

const ICONS = ['shield', 'person_search', 'visibility', 'deployed_code', 'smart_display', 'bar_chart', 'notifications',
  'database', 'factory', 'flag', 'rocket_launch', 'menu_book', 'groups', 'receipt_long', 'verified_user', 'science'];

/** Its plugin's mark; what the plugin leaves open is by the Bot's id, always the same. */
function markOf(id: string, plugin: BotPlugin | undefined): [string, number] {
  let n = 0;
  for (const ch of id) n = (n * 31 + (ch.codePointAt(0) ?? 0)) % 9973;
  return [plugin?.icon ?? ICONS[n % ICONS.length], plugin?.hue ?? 1 + (n % 5)];
}

// asked for when a line is drawn, never while the app's files are still loading
const kinds = () => [...plugins().flatMap((p) => p.waits ?? []), DRAFT, ASKS];
/** What waits, one phrase per kind that has any, in the order it matters. */
const phrases = (r: RosterRow, form: 'short' | 'long', t: T): string[] =>
  kinds().map((k) => ({ k, count: waitsOf(r.waits, k) })).filter((x) => x.count > 0).map(({ k, count }) => k.text(form, count, t));
export const waitsLong = (r: RosterRow, t: T) => phrases(r, 'long', t).join(t('ui.Bots.comma'));

const failed = (r: RosterRow) => Number((r.status_params ?? {}).failed ?? 0) > 0;
function toneOf(r: RosterRow): BotRow['tone'] {
  if (r.draft) return undefined;
  if (didNotStart(r) || failed(r) || r.status === 'changed') return 'error';
  if (r.status === 'offline') return 'warning';
  return r.status === 'paused' || r.status === 'not_started' ? 'off' : undefined;
}

/** The rows in the page's order. A Bot whose page reads its own data (`BotPlugin.early`) shows
 *  before the roster is read, or when it cannot be. */
export function rosterRows(rows: RosterRow[] | undefined, jobs: JobRosterRow[] | undefined, t: T): BotRow[] {
  const bots = (rows ?? []).map((r): BotRow => {
    const plugin = pluginOf(r);
    const [icon, hue] = markOf(r.id, plugin);
    const tone = toneOf(r);
    // one that did not start has nothing else to say, and nothing of it is asked
    const dead = didNotStart(r);
    const state = dead ? t('ui.BotsOverlay.state_failed_to_load') : failed(r) ? t('ui.Bots.failing') : t(`ui.BotsOverlay.state_${r.status}`);
    const line = dead ? '' : plugin?.line ? lineOf(plugin, r, t) : phrases(r, 'short', t).join(' · ');
    return { key: r.id, row: r, plugin, group: r.group === 'external' ? 'external' : 'work', icon, hue, name: nameOf(plugin, r, t),
      count: r.attention_count ?? 0, unknown: r.attention_count == null && !dead, line: line || (tone ? state : ''),
      tone, toneLabel: tone && state };
  });
  if (!rows) {
    for (const plugin of plugins().filter((p) => p.early)) {
      const [id] = plugin.ids;
      const [icon, hue] = markOf(id, plugin);
      bots.push({ key: id, plugin, group: 'work', icon, hue, name: nameOf(plugin, { id }, t), count: 0, line: '' });
    }
  }
  bots.sort((a, b) => Number(!!b.plugin?.early) - Number(!!a.plugin?.early));   // stable: the backend's order otherwise
  const failing = (jobs ?? []).filter((j) => jobHealth(j) === 'failing').length;
  const line = !jobs ? '' : [t('ui.Bots.jobsCount', { count: jobs.length }), failing > 0 && t('ui.Bots.jobsFailing', { count: failing })]
    .filter(Boolean).join(' · ');
  return [...bots, { key: JOBS, group: 'schedule', icon: 'schedule', hue: 5, name: t('ui.Bots.jobs'), count: 0, line,
    tone: failing > 0 ? 'error' : undefined, toneLabel: failing > 0 ? t('ui.Bots.jobsFailing', { count: failing }) : undefined }];
}

const SLIM_KEY = 'swarm.bots.slim';
const readSlim = () => { try { return localStorage.getItem(SLIM_KEY) === '1'; } catch { return false; } };

export function Roster({ rows, current, onOpen, note }: {
  rows: BotRow[]; current: string; onOpen: (key: string) => void;
  /** said under the rows: a list that could not be read */
  note?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const [words, setWords] = useState('');
  const [slim, setSlim] = useState(readSlim);
  const listRef = useRef<HTMLDivElement | null>(null);
  const q = words.trim().toLowerCase();
  const total = rows.reduce((n, r) => n + r.count, 0);
  const shown = useMemo(() => rows.filter((r) => !q || r.name.toLowerCase().includes(q)), [rows, q]);
  const order = useMemo(() => [HOME, ...(['work', 'external', 'schedule'] as const).flatMap((g) => shown.filter((r) => r.group === g).map((r) => r.key))], [shown]);

  useEffect(() => { try { localStorage.setItem(SLIM_KEY, slim ? '1' : '0'); } catch { /* a private window: not kept */ } }, [slim]);
  useEffect(() => {
    listRef.current?.querySelector('[aria-current]')?.scrollIntoView?.({ block: 'nearest' });
  }, [current]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // in a text field Option+Up / Down moves the caret
      if (!e.altKey || (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || e.defaultPrevented || isTextField(e.target)) return;
      const next = order[order.indexOf(current) + (e.key === 'ArrowDown' ? 1 : -1)];
      if (!next || order.indexOf(current) < 0) return;
      e.preventDefault();
      onOpen(next);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [order, current, onOpen]);

  const row = (r: BotRow) => (
    <button key={r.key} type="button" className="bt-row text-left" data-quiet={r.line ? undefined : ''} data-testid={`bots-item-${r.key}`}
      aria-current={r.key === current ? 'page' : undefined} title={r.line ? `${r.name}: ${r.line}` : r.name}
      aria-label={[r.name, r.toneLabel, r.line, r.count > 0 && t('ui.Bots.waitingCount', { count: r.count })].filter(Boolean).join(', ')} onClick={() => { onOpen(r.key); setWords(''); }}>
      <Mark icon={r.icon} hue={r.hue} tone={r.tone} label={r.toneLabel} />
      <span className="bt-row-text">
        <span className="bt-row-name">{r.name}</span>
        {r.line && <span className="bt-row-line">{r.line}</span>}
      </span>
      {r.count > 0 && <span className="bt-count" data-testid={`bots-count-${r.key}`}>{r.count}</span>}
    </button>
  );

  return (
    <nav className="bt-roster" data-slim={slim || undefined} aria-label={t('ui.navTable.bots')} data-testid="bots-roster">
      {rows.length > SEARCH_FROM && (
        <input className="bt-search" value={words} onChange={(e) => setWords(e.target.value)} placeholder={t('ui.Bots.find')}
          aria-label={t('ui.Bots.find')} data-testid="bots-find"
          onKeyDown={(e) => {
            if (e.key === 'Escape' && words) { e.stopPropagation(); setWords(''); }
            if (e.key === 'Enter' && shown[0]) { onOpen(shown[0].key); setWords(''); }
          }} />
      )}
      <div className="bt-roster-list" ref={listRef}>
        {!q && (
          <button type="button" className="bt-row text-left" data-overview data-testid="bots-item-home" onClick={() => onOpen(HOME)}
            aria-current={current === HOME ? 'page' : undefined} title={`${t('ui.Bots.overview')} (${ALT}↑ ${ALT}↓)`} aria-label={t('ui.Bots.overview')}>
            <Mark icon="dashboard" />
            <span className="bt-row-text"><span className="bt-row-name">{t('ui.Bots.overview')}</span></span>
            {total > 0 && <span className="bt-count" data-quiet data-testid="bots-total">{total}</span>}
          </button>
        )}
        {(['work', 'external', 'schedule'] as const).map((g) => {
          const mine = shown.filter((r) => r.group === g);
          return mine.length > 0 && <div key={g} role="group" aria-label={t(`ui.Bots.group_${g}`)}><h5 aria-hidden>{t(`ui.Bots.group_${g}`)}</h5>{mine.map(row)}</div>;
        })}
        {shown.length === 0 && <p>{t('ui.Bots.findNone')}</p>}
        {note}
      </div>
      <div className="bt-foot">
        <button type="button" onClick={() => onOpen(ADD)} aria-current={current === ADD ? 'page' : undefined} title={t('ui.Bots.add')} aria-label={t('ui.Bots.add')} data-testid="bots-item-add">
          <Ic n="add" /><span className="bt-foot-label">{t('ui.Bots.add')}</span>
        </button>
        <button type="button" onClick={() => { setSlim(!slim); setWords(''); }} title={slim ? t('ui.Bots.unfold') : t('ui.Bots.fold')}
          aria-label={slim ? t('ui.Bots.unfold') : t('ui.Bots.fold')} aria-pressed={slim} data-testid="bots-slim">
          <Ic n={slim ? 'left_panel_open' : 'left_panel_close'} />
        </button>
      </div>
    </nav>
  );
}
