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
 * @exports BotRow, rosterRows, waitsShort, waitsLong, publishes, markOf, HOME, ADD, JOBS, Roster, INBOX_BOT
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { RosterRow } from '../../services/bots';
import type { JobRosterRow } from '../../services/jobs';
import type { T } from '../layout/botsText';
import { jobHealth } from './jobHealth';
import { Ic, Mark, isTextField } from './kit';
import { isMac } from '../../utils/platform';
import { isPublisher } from '../../services/social';

/** The Inbox Bot's id (backend core/bots/templates.INBOX_BOT). */
export const INBOX_BOT = 'inbox';
/** What is not a Bot: a Bot id cannot start with ':'. */
export const HOME = ':home';
export const ADD = ':add';
export const JOBS = ':jobs';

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
  /** absent for the jobs, and for the Inbox before the roster is read */
  row?: RosterRow;
}

const OWN_MARK: Record<string, [string, number]> = {
  [INBOX_BOT]: ['inbox', 0], github: ['forum', 2], signals: ['newspaper', 3], [JOBS]: ['schedule', 5],
  xiaohongshu: ['auto_stories', 4],
};
const ICONS = ['shield', 'person_search', 'visibility', 'deployed_code', 'smart_display', 'bar_chart', 'notifications',
  'database', 'factory', 'flag', 'rocket_launch', 'menu_book', 'groups', 'receipt_long', 'verified_user', 'science'];

export function markOf(id: string, waits: Record<string, number>): [string, number] {
  const own = OWN_MARK[id];
  if (own) return own;
  let n = 0;
  for (const ch of id) n = (n * 31 + (ch.codePointAt(0) ?? 0)) % 9973;
  // a Bot that reviews changes shares one icon; its hue still tells two of them apart
  return ['approve' in waits || 'unfixed' in waits ? 'rate_review' : ICONS[n % ICONS.length], 1 + (n % 5)];
}

/** What waits, one phrase per kind that has any, in the order it matters. */
function phrases(waits: Record<string, number>, form: 'short' | 'long', t: T): string[] {
  const asks = (waits.escalation ?? 0) + (waits.proposal ?? 0) + (waits.records ?? 0);
  const n: Record<string, number> = { reply: waits.reply ?? 0, due: waits.due ?? 0, approve: waits.approve ?? 0,
    unfixed: waits.unfixed ?? 0, post: waits.post ?? 0, answer: waits.answer ?? 0, draft: waits.draft ?? 0, asks };
  return Object.entries(n).filter(([, count]) => count > 0).map(([k, count]) => (form === 'short' ? t(`ui.Bots.short_${k}`, { count }) : t(`ui.Bots.long_${k}`, { count })));
}
/** What a publishing Bot has, in words: it adds nothing to a number. */
export function publishes(r: RosterRow, t: T): string {
  const p = r.status_params ?? {};
  const n = (k: string) => Number(p[k] ?? 0) || 0;
  if (n('uploading')) return t('ui.Bots.publish_uploading');
  const comments = n('comments') > 0 && t('ui.Bots.publish_comments', { count: n('comments') });
  if (n('ready')) return [t('ui.Bots.publish_ready', { count: n('ready') }), comments].filter(Boolean).join(' · ');
  if (p.today === 'writing' || p.today === 'done' || p.today === 'none') return t(`ui.Bots.publish_${p.today}`);
  return comments || '';
}
export const waitsShort = (r: RosterRow, t: T) => (isPublisher(r.id) ? publishes(r, t) : r.fresh > 0 && r.id === 'signals'
  ? t('ui.Bots.short_picks', { count: r.fresh }) : phrases(r.waits, 'short', t).join(' · '));
export const waitsLong = (r: RosterRow, t: T) => phrases(r.waits, 'long', t).join(t('ui.Bots.comma'));

const failed = (r: RosterRow) => Number((r.status_params ?? {}).failed ?? 0) > 0;
function toneOf(r: RosterRow): BotRow['tone'] {
  if (r.draft) return undefined;
  if (failed(r) || r.status === 'changed') return 'error';
  if (r.status === 'offline') return 'warning';
  return r.status === 'paused' || r.status === 'not_started' ? 'off' : undefined;
}

/** The rows in the page's order. The Inbox shows before the roster is read (or when it cannot
 *  be): its page reads its own data. */
export function rosterRows(rows: RosterRow[] | undefined, jobs: JobRosterRow[] | undefined, t: T): BotRow[] {
  const bots = (rows ?? []).map((r): BotRow => {
    const [icon, hue] = markOf(r.id, r.waits);
    const tone = toneOf(r);
    const state = t(`ui.BotsOverlay.state_${r.status}`);
    return { key: r.id, row: r, group: r.group === 'external' ? 'external' : 'work', icon, hue,
      name: r.id === INBOX_BOT ? t('ui.navTable.inbox') : r.kind === 'channel' ? t(`ui.Bots.name_${r.id}`) : r.name ?? r.id,
      count: r.attention_count ?? 0, unknown: r.attention_count == null, line: waitsShort(r, t) || (tone ? (failed(r) ? t('ui.Bots.failing') : state) : ''),
      tone, toneLabel: tone && (failed(r) ? t('ui.Bots.failing') : state) };
  });
  if (!rows) {
    bots.push({ key: INBOX_BOT, group: 'work', icon: 'inbox', hue: 0, name: t('ui.navTable.inbox'), count: 0, line: '' });
  }
  bots.sort((a, b) => Number(b.key === INBOX_BOT) - Number(a.key === INBOX_BOT));   // stable: the backend's order otherwise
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
