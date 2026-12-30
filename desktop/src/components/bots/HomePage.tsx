/**
 * HomePage — the overview Bots opens on, by what the person has to do and not by Bot: who
 * waits for an answer (the first one large, with its draft), what is due within the week, what
 * waits for review and approval, what a Bot asks; then what is new and can wait.
 * The numbers on top say what the total is made of and lead to their section. A thing opens on
 * its Bot's page; only "done" and "approve" act from here. What a plugin's Bot has is drawn by the
 * plugin (`BotPlugin.Waiting`, `useHome`); what any Bot asks is drawn here.
 *
 * The numbers are the roster's (`waits`), the rows each page's own: a section whose rows are
 * still being read, or cannot be, says so and still leads to its Bot.
 */
import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../layout/overlayQueries';
import { didNotStart, statusReason } from '../layout/botsText';
import type { RosterRow } from '../../services/bots';
import { ErrorBoundary } from '../common/ErrorBoundary';
import { clockTime } from '../inbox/parts';
import { Chevron, Tally, type Hue, type TallyPart } from '../look';
import { asksOf, proposalsOf } from './decisions';
import { HomePart, NoRows, ROWS } from './homeParts';
import { settingsOf } from './stopped';
import { plugins, type BotPlugin, type HomeLine } from './botPlugin';
import type { BotRow } from './roster';
import { ASKS, DRAFT, waitsOf, type WaitKind } from './waits';
import { jobHealth } from './jobHealth';
import { Calm, JOBS, Mark, PageHead, StopLine, useBots } from './kit';

const kindsOf = (first: boolean) => plugins().filter((p) => !!p.waitsFirst === first).flatMap((p) => p.waits ?? []);
/** The numbers on top, in the order of their sections. */
const kinds = () => [...kindsOf(true), ASKS, DRAFT, ...kindsOf(false)].flatMap((of) => (of.look ? [{ of, hue: of.look.hue }] : []));

/** Shown once the roster was read: a list that is loading or cannot be read never says that
 *  nothing waits, and neither does a Bot whose count is unknown. */
export function HomePage({ rows, readAt }: { rows: BotRow[]; readAt: number }) {
  const { t } = useTranslation();
  const { go, openGear } = useBots();
  const jobs = useQuery(overlayQuery.jobsRoster());
  // what the Bot plugins have, each asked in a place of its own (`PluginHome`)
  const [told, setTold] = useState<Record<string, HomeLine>>({});
  const tell = useCallback((id: string, line: HomeLine) => setTold((all) => ({ ...all, [id]: line })), []);
  const body = useRef<HTMLDivElement | null>(null);
  const waiting = rows.filter((r) => r.count > 0);
  const unknown = rows.filter((r) => r.unknown);
  const total = waiting.reduce((n, r) => n + r.count, 0);
  const news: Array<{ r: BotRow; text: string; sub: string; hue: Hue }> = rows.map((r) => ({ r, hue: r.hue, ...(told[r.key] ?? NOTHING) })).filter((x) => x.text);
  const failing = (jobs.data ?? []).filter((j) => jobHealth(j) === 'failing');
  const jobsRow = rows.find((r) => r.key === JOBS);
  if (failing.length && jobsRow) {
    news.push({ r: jobsRow, hue: 'error', text: t('ui.Bots.jobsFailingShort', { count: failing.length }),
      sub: failing.slice(0, 3).map((j) => j.name.split(/ \(| — /)[0]).join(t('ui.Bots.listSep')) });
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
  const parts: TallyPart[] = kinds().map((k) => ({ ...k, n: waiting.reduce((n, r) => n + waitsOf(r.row?.waits, k.of), 0) }))
    .filter((p) => p.n > 0).map(({ of, hue, n }) => ({ key: of.kind, hue, n, what: of.text('tally', n, t),
      onGo: () => body.current?.querySelector(`[data-kind="${of.kind}"]`)?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }) }));
  const has = (...kinds: readonly WaitKind[]) => waiting.filter((r) => kinds.some((k) => waitsOf(r.row?.waits, k) > 0));
  const sections = (first: boolean) => plugins().filter((p) => !!p.waitsFirst === first).map(({ Waiting, waits = [] }) => Waiting && has(...waits).map((r) => (
    <ErrorBoundary key={`${waits[0]?.kind}-${r.key}`} variant="panel"><Waiting row={r} /></ErrorBoundary>)));
  return (
    <div ref={body}>
      {rows.map(({ key, row, plugin }) => row && plugin?.useHome && !didNotStart(row)
        && <ErrorBoundary key={key}><PluginHome useHome={plugin.useHome} row={row} tell={tell} /></ErrorBoundary>)}
      <PageHead title={total ? t('ui.Bots.homeWaiting', { count: total }) : unknown.length ? t('ui.Bots.homeUnknown') : t('ui.Bots.homeCalm')}
        sub={[t('ui.Bots.botsCount', { count: bots }), at && t('ui.InboxOverlay.updatedAt', { time: at })].filter(Boolean).join(' · ')} />
      {[...stopped].map(([why, list]) => (
        <StopLine key={why} testid="bots-stopped" tone={list[0].tone === 'error' ? 'error' : 'warning'} {...settingsOf(list[0], () => { go(list[0].key); openGear('settings'); }, t)}>
          <b className="font-semibold">{list.map((r) => r.name).join(t('ui.Bots.listSep'))}</b>{t('ui.Bots.colon')}{why}</StopLine>
      ))}
      {unknown.length > 0 && <StopLine testid="bots-unknown">{t('ui.Bots.unknownCount', { names: unknown.map((r) => r.name).join(t('ui.Bots.listSep')) })}</StopLine>}
      {parts.length > 1 && <Tally parts={parts} />}
      {waiting.length > 0 ? (
        <div data-testid="bots-cards">
          {sections(true)}
          {[ASKS, DRAFT].map((k) => has(k).map((r) => <Asks key={`${k.kind}-${r.key}`} r={r} of={k} />))}
          {sections(false)}
        </div>
      ) : news.length === 0 && !unknown.length && <Calm title={t('ui.Bots.nothingForYou')} sub={t('ui.Bots.nothingSub')} />}
      {news.length > 0 && (
        <section>
          <div className="lk-sec mt-7"><h4>{t('ui.Bots.newNoHurry')}</h4></div>
          <div className="lk-doors" data-testid="bots-news">
            {news.map(({ r, text, sub, hue }) => (
              <button key={r.key} type="button" className="lk-door text-left" data-hue={hue} onClick={() => go(r.key)} data-testid={`bots-news-${r.key}`}>
                <span className="lk-door-top"><Mark icon={r.icon} hue={r.hue} small tone={r.tone} label={r.toneLabel} />{r.name}<Chevron /></span>
                <b className="lk-cut2">{text}</b>{sub && <small className="lk-cut2">{sub}</small>}
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

const NOTHING: HomeLine = { text: '', sub: '' };
/** Asks one Bot plugin for its line and draws nothing: one that throws has none, and the
 *  overview stands. Told before the page is painted. */
function PluginHome({ useHome, row, tell }: { useHome: NonNullable<BotPlugin['useHome']>; row: RosterRow; tell: (id: string, line: HomeLine) => void }) {
  const { text, sub } = useHome(row);
  useLayoutEffect(() => {
    tell(row.id, { text, sub });
    return () => tell(row.id, NOTHING);
  }, [tell, row.id, text, sub]);
  return null;
}

/** What a Bot asks about itself, or a Bot built and not enabled yet. */
function Asks({ r, of }: { r: BotRow; of: WaitKind }) {
  const { t } = useTranslation();
  const { go, gone } = useBots();
  const q = useQuery({ ...overlayQuery.botDetail(r.key), enabled: of === ASKS });
  const things = of === DRAFT ? [{ id: r.key, zone: '', text: r.row?.keeps || t('ui.Bots.long_draft') }]
    : [...(q.data ? asksOf(q.data, gone) : []).map((e) => ({ id: e.escalation, zone: 'ask', text: e.summary })),
      ...(q.data ? proposalsOf(q.data, gone) : []).map((p) => ({ id: p.id, zone: 'ask', text: t('ui.Bots.wantsNewWay') }))];
  if (of === ASKS && (r.row?.waits.records ?? 0) > 0) things.push({ id: r.key, zone: '', text: t('ui.Bots.recordsChanged') });
  return (
    <HomePart r={r} of={of} more={things.length - ROWS}>
      {!things.length && <NoRows q={q} />}
      {things.slice(0, ROWS).map((x) => (
        <button key={x.id} type="button" className="lk-row text-left" onClick={() => go(r.key, x.zone ? { zone: x.zone, id: x.id } : undefined)} data-testid="bots-card-thing">
          <Mark icon={r.icon} hue={r.hue} small tone={r.tone} label={r.toneLabel} />
          <span className="lk-say"><span className="lk-cut2">{x.text}</span><small className="lk-cut">{r.name}</small></span><Chevron />
        </button>
      ))}
    </HomePart>
  );
}
