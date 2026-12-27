/**
 * HomePage — the overview Bots opens on: every Bot that waits for the person, each a card with
 * its first things to do (the Inbox first and wide), then what is new and can wait. A Bot with
 * neither is not here; the roster lists it. A click on a thing opens it, not only its Bot.
 */
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../layout/overlayQueries';
import type { TrendSummaryOut } from '../../services/inbox';
import { statusReason } from '../layout/botsText';
import { clockTime } from '../inbox/parts';
import { dueShort } from './agenda';
import { asksOf, proposalsOf } from './decisions';
import { useInboxItems } from './InboxPage';
import { useReviewGroups } from './ReviewPage';
import { changeId, unfixedId } from './reviewGroups';
import { settingsOf } from './stopped';
import { INBOX_BOT, JOBS, waitsLong, type BotRow } from './roster';
import { jobHealth } from './jobHealth';
import { Calm, Mark, PageHead, StopLine, useBots } from './kit';

/** How many things a card lists: the wide first one, and the others. */
const FIRST = 4;
const OTHERS = 3;

interface Thing { id: string; zone: string; text: string; side: string; due?: boolean }

/** Shown once the roster was read: a list that is loading or cannot be read never says that
 *  nothing waits, and neither does a Bot whose count is unknown. */
export function HomePage({ rows, readAt }: { rows: BotRow[]; readAt: number }) {
  const { t } = useTranslation();
  const { go, openGear } = useBots();
  const trends = useQuery({ ...overlayQuery.inboxTrends(), enabled: rows.some((r) => r.key === 'signals') });
  const jobs = useQuery(overlayQuery.jobsRoster());
  const waiting = rows.filter((r) => r.count > 0);
  const unknown = rows.filter((r) => r.unknown);
  const total = waiting.reduce((n, r) => n + r.count, 0);
  const news = rows.map((r) => ({ r, text: newsOf(r, trends.data) })).filter((x) => x.text);
  const failing = (jobs.data ?? []).filter((j) => jobHealth(j) === 'failing');
  const jobsRow = rows.find((r) => r.key === JOBS);
  if (failing.length && jobsRow) {
    news.push({ r: jobsRow, text: t('ui.Bots.jobsFailingNames', { count: failing.length, names: failing.slice(0, 3).map((j) => j.name.split(/ \(| — /)[0]).join(t('ui.Bots.listSep')) }) });
  }
  // the Bots that cannot work now, one line per reason (an expired sign-in stops several)
  const stopped = new Map<string, BotRow[]>();
  for (const r of rows) {
    if (!r.row || r.row.draft || r.tone === undefined || r.tone === 'off') continue;
    const why = statusReason(r.row, t);
    if (why) stopped.set(why, [...(stopped.get(why) ?? []), r]);
  }
  const at = readAt ? clockTime(new Date(readAt).toISOString()) : '';
  const bots = rows.length - 1;
  return (
    <>
      <PageHead title={total ? t('ui.Bots.homeWaiting', { count: total }) : unknown.length ? t('ui.Bots.homeUnknown') : t('ui.Bots.homeCalm')}
        sub={[t('ui.Bots.botsCount', { count: bots }), at && t('ui.InboxOverlay.updatedAt', { time: at })].filter(Boolean).join(' · ')} />
      {[...stopped].map(([why, list]) => (
        <StopLine key={why} testid="bots-stopped" tone={list[0].tone === 'error' ? 'error' : 'warning'} {...settingsOf(list[0], () => { go(list[0].key); openGear('settings'); }, t)}>
          <b className="font-semibold">{list.map((r) => r.name).join(t('ui.Bots.listSep'))}</b>{t('ui.Bots.colon')}{why}</StopLine>
      ))}
      {unknown.length > 0 && <StopLine testid="bots-unknown">{t('ui.Bots.unknownCount', { names: unknown.map((r) => r.name).join(t('ui.Bots.listSep')) })}</StopLine>}
      {waiting.length > 0 ? (
        <div className="bt-cards" data-testid="bots-cards">
          {waiting.map((r, i) => (r.key === INBOX_BOT ? <InboxCard key={r.key} r={r} first={i === 0} />
            : 'approve' in (r.row?.waits ?? {}) || 'unfixed' in (r.row?.waits ?? {}) ? <ReviewCard key={r.key} r={r} first={i === 0} />
              : <BotCardOf key={r.key} r={r} first={i === 0} />))}
        </div>
      ) : news.length === 0 && !unknown.length && <Calm title={t('ui.Bots.nothingForYou')} sub={t('ui.Bots.nothingSub')} />}
      {news.length > 0 && (
        <>
          <h4 className="bt-zone">{t('ui.Bots.newNoHurry')}</h4>
          <div className="bt-news" data-testid="bots-news">
            {news.map(({ r, text }) => (
              <button key={r.key} type="button" className="bt-link-row text-left" onClick={() => go(r.key)} data-testid={`bots-news-${r.key}`}>
                <span className="bt-news-name"><Mark icon={r.icon} hue={r.hue} small tone={r.tone} label={r.toneLabel} />{r.name}</span>
                <span className="bt-news-text bt-link-text">{text}</span>
              </button>
            ))}
          </div>
        </>
      )}
    </>
  );

  /** What an external Bot has that can wait. */
  function newsOf(r: BotRow, picks: TrendSummaryOut | undefined): string {
    if (r.group !== 'external' || !r.row) return '';
    if (r.key === 'signals') return r.row.fresh > 0 ? picks?.points[0]?.title ?? '' : '';
    return waitsLong({ ...r.row, waits: { post: r.row.waits.post ?? 0, answer: r.row.waits.answer ?? 0 } }, t);
  }
}

function Card({ r, first, things }: { r: BotRow; first: boolean; things: Thing[] }) {
  const { t } = useTranslation();
  const { go } = useBots();
  const shown = things.slice(0, first ? FIRST : OTHERS);
  return (
    <article className="bt-card" data-first={first || undefined} data-testid={`bots-card-${r.key}`}>
      <button type="button" className="bt-card-head text-left" onClick={() => go(r.key)}>
        <span className="bt-card-name"><Mark icon={r.icon} hue={r.hue} small tone={r.tone} label={r.toneLabel} />{r.name}</span>
        <b>{(r.row && waitsLong(r.row, t)) || t('ui.Bots.long_asks', { count: r.count })}</b>
      </button>
      <div className="bt-card-list">
        {shown.map((x) => (
          <button key={x.id} type="button" className="text-left" onClick={() => go(r.key, { zone: x.zone, id: x.id })} data-testid="bots-card-thing">
            <span>{x.text}</span><small data-due={x.due || undefined}>{x.side}</small></button>
        ))}
      </div>
      {r.count > shown.length && <button type="button" className="bt-link" onClick={() => go(r.key)}>{t('ui.Bots.seeAll', { count: r.count })}</button>}
    </article>
  );
}

function InboxCard({ r, first }: { r: BotRow; first: boolean }) {
  const { t } = useTranslation();
  const { replies, week } = useInboxItems();
  return <Card r={r} first={first} things={[
    ...replies.map((x) => ({ id: x.id, zone: 'reply', text: x.ask || x.excerpt, side: x.author })),
    ...week.map((d) => ({ id: d.item.id, zone: 'week', text: d.item.ask || d.item.excerpt, side: dueShort(d.item.due, t), due: true })),
  ]} />;
}

function ReviewCard({ r, first }: { r: BotRow; first: boolean }) {
  const { groups } = useReviewGroups(r.key, r.row?.last_wake_at);
  return <Card r={r} first={first} things={[
    ...groups.approve.map((x) => ({ id: changeId(x), zone: 'approve', text: x.title || x.what || x.change, side: x.author })),
    ...groups.merged.map((u) => ({ id: unfixedId(u), zone: 'merged', text: u.f.title || u.f.ref || '', side: u.row.author })),
  ]} />;
}

function BotCardOf({ r, first }: { r: BotRow; first: boolean }) {
  const { t } = useTranslation();
  const { gone } = useBots();
  const q = useQuery({ ...overlayQuery.botDetail(r.key), enabled: !r.row?.draft });
  const things = r.row?.draft ? [{ id: r.key, zone: '', text: r.row.keeps ?? '', side: '' }]
    : [...(q.data ? asksOf(q.data, gone) : []).map((e) => ({ id: e.escalation, zone: 'ask', text: e.summary, side: '' })),
      ...(q.data ? proposalsOf(q.data, gone) : []).map((p) => ({ id: p.id, zone: 'ask', text: t('ui.Bots.wantsNewWay'), side: '' }))];
  return <Card r={r} first={first} things={things} />;
}
