/**
 * ReviewPage — a Bot that reviews code changes: the ones the person can approve now, each a
 * card, then the problems that were merged unfixed, then what changed since the person last
 * looked. Everything else is counted at the end:
 * comments it kept for the person, changes still under review, cancelled ones, fixed problems,
 * changes with nothing to say, and every comment kept in the last 30 days (the person's only
 * copy).
 *
 * It answers from the Bot's records and the live state the Bot runtime keeps fresh (GET
 * /bots/{id}/reviews): opening it never reads the review system. "Approve" opens the change
 * there, where the person approves. "Let Swarm follow up" starts a chat with the comment and
 * records that, "leave it" records that, and so does "it is fixed": each takes the problem off
 * the list and the count. A problem the Bot found fixed in the code since is listed as fixed,
 * with "not fixed" to put it back.
 *
 * @exports ReviewPage, useReviewGroups, forgetVisits
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../layout/OverlayState';
import { BotKeptComments } from '../layout/BotKeptComments';
import { botsService, type BotDetail, type ReviewChoice, type ReviewedChange } from '../../services/bots';
import { webUrl } from '../inbox/parts';
import { reviewFollowPrompt } from '../inbox/chatPrompt';
import { openExternal } from '../../utils/openExternal';
import { copyToClipboard } from '../../utils/clipboard';
import { Act, Face, Go, Open, Section, Tag } from '../look';
import { ArriveTitle, Calm, LineRow, OpenLink, PageHead, Quote, Rest, useArrive, useBots } from './kit';
import { Decisions, Tracked, asksOf, proposalsOf, trackedOf, useRun } from './decisions';
import { changeId, fixedText, groupsOf, isSummary, lastSeen, latelyText, newsSince, newsText, placeOf, readText, shortTime, titleOf, unfixedId, unfixedLine,
  type Kept, type Other, type Unfixed } from './reviewGroups';

/** How often the page reads again while the Bot runtime reads the changes' state. */
const REFRESH_POLL_MS = 1500;

/** Problems merged unfixed that are listed before "more". */
const FIRST_UNFIXED = 6;
/** And what changed since the last visit. */
const FIRST_NEWS = 5;

const LOOKED_KEY = 'swarm.bots.looked.';
/** Coming back within this long is the same visit: what was new then still is. */
const VISIT_MS = 30 * 60_000;
/** Per Bot: up to when its changes had been seen before this visit, and when it was last open. */
const visits = new Map<string, { before: number; open: number }>();
/** Tests start without the last one's. */
export const forgetVisits = () => visits.clear();
/** Up to when this Bot's changes were seen by the person before this visit; null on the first
 *  one. What is shown now counts as seen from the next visit on. */
function useLookedAt(bot: string, rows: ReviewedChange[] | undefined): number | null {
  const [before] = useState(() => {
    const last = visits.get(bot);
    if (last && Date.now() - last.open < VISIT_MS) return last.before;
    try { const kept = localStorage.getItem(LOOKED_KEY + bot); return kept === null ? null : Number(kept) || 0; } catch { return null; }
  });
  useEffect(() => {
    if (before === null) return undefined;
    const open = () => { visits.set(bot, { before, open: Date.now() }); };
    open();
    return open;
  }, [bot, before]);
  useEffect(() => {
    if (!rows) return;
    try { localStorage.setItem(LOOKED_KEY + bot, String(Math.max(before ?? 0, lastSeen(rows)))); } catch { /* a private window: not kept */ }
  }, [bot, rows, before]);
  return before;
}

/** Where an opened one is: from the overview it may be further down than what is listed at first. */
const groupsAt = (merged: Unfixed[], id: string | null | undefined) => merged.findIndex((u) => unfixedId(u) === id);

/** What the Bot said of the change as a whole. */
const saidOf = (r: ReviewedChange) => {
  const top = r.findings.find(isSummary);
  return [r.what, r.summary || top?.body || top?.title || '', r.direction?.why].filter(Boolean).join('\n\n');
};

export function useReviewGroups(botId: string, lastWake: string | null | undefined, enabled = true) {
  const { gone } = useBots();
  const q = useQuery({ ...overlayQuery.botReviews(botId, lastWake), enabled,
    refetchInterval: (x) => (x.state.data?.refreshing ? REFRESH_POLL_MS : false) });
  return { q, groups: groupsOf(q.data?.rows ?? [], gone) };
}

export function ReviewPage({ bot }: { bot: BotDetail }) {
  const { t } = useTranslation();
  const { picked, pick, passOn, toChat, notify, putAway, gone } = useBots();
  const { run, error } = useRun();
  const { q, groups: g } = useReviewGroups(bot.id, bot.last_wake_at);
  const keptQ = useQuery(overlayQuery.botKeptComments(bot.id));
  const looked = useLookedAt(bot.id, q.data?.rows);
  const [all, setAll] = useState(false);
  const [allNews, setAllNews] = useState(false);
  const list = useRef<HTMLDivElement | null>(null);
  // asked for by the keyboard, the next row is where it goes on
  const [asked, setAsked] = useState(false);
  useEffect(() => { if (asked) list.current?.querySelectorAll<HTMLElement>('button.lk-row')[FIRST_UNFIXED]?.focus(); }, [asked]);
  const further = groupsAt(g.merged, picked.merged) >= FIRST_UNFIXED;
  useEffect(() => { if (further) setAll(true); }, [further]);
  const tracked = trackedOf(bot, gone);
  const asks = asksOf(bot, gone).length + proposalsOf(bot, gone).length + (bot.waits?.records ?? 0);

  if (q.isError && !q.data) return <OverlayError testid="bot-reviews-error" message={t('ui.BotReviewTable.unreadable')} onRetry={() => { void q.refetch(); }} />;
  if (!q.data) return <OverlayLoading testid="bot-reviews-loading" />;
  const { rows, days, read_at, refreshing } = q.data;

  const follow = (u: Unfixed) => {
    const sent = toChat(reviewFollowPrompt({ change: u.row.change, url: u.row.url, author: u.row.author,
      title: u.f.title || u.f.ref || '', where: placeOf(u.f), body: u.f.body }), true);
    if (sent && u.f.item) void run(() => botsService.reviewChoice(bot.id, u.f.item!, 'handed'));
  };
  // where the keyboard goes on once `id` left its list: the next one there, else the page's title
  const leave = (zone: string, id: string, ids: string[]) => { const i = ids.indexOf(id); passOn(zone, id, ids[i + 1] ?? ids[i - 1] ?? null); };
  const choose = (item: string, choice: ReviewChoice, said: string, at?: { zone: string; id: string }) =>
    putAway({ ids: [item], bot: bot.id, said, at, counted: choice === 'no_follow' || choice === 'fixed' ? { bot: bot.id, kind: 'unfixed' } : undefined, write: () => botsService.reviewChoice(bot.id, item, choice) });
  const send = async (k: Kept) => {
    const text = [placeOf(k), k.body || k.title].filter(Boolean).join('\n\n');
    if (!(await copyToClipboard(text))) { notify(t('ui.BotReviewTable.copyFailed')); return; }
    const to = webUrl(k.row.url);
    try { if (to) await openExternal(to); } catch { notify(t('ui.BotsReview.openFailed', { url: k.row.url })); return; }
    choose(k.item!, 'sent', t('ui.Bots.copied'));
  };
  const dots = (...parts: string[]) => parts.filter(Boolean).join(' · ');
  const why = ({ row: r, why: w }: Other) => (w === 'stale' && r.live_at ? t('ui.BotReviewTable.staleSince', { time: shortTime(r.live_at) })
    : dots(w === 'wait' ? t('ui.BotReviewTable.whyWait', { count: r.blocking_open })
      : w === 'newer' ? t('ui.BotReviewTable.why_newer', { now: r.newer_revision, was: r.revision })
      : w === 'approved' && r.approved_by?.length ? t('ui.BotReviewTable.approvedBy', { who: r.approved_by.join(t('ui.Bots.listSep')) })
      : t(`ui.BotReviewTable.why_${w}`), readText(r, t)));
  const change = (r: ReviewedChange, id: string, when: string, what = titleOf(r)) => (
    <LineRow key={id} zone="review-row" id={id} who={r.author || r.change} what={what} when={when}>
      <Quote text={saidOf(r) || t('ui.BotReviewTable.noSummary')} small />
      <div className="bt-acts"><OpenLink small url={r.url} label={t('ui.Bots.openChange', { change: r.change })} /></div>
    </LineRow>
  );
  const leaveUnfixed = (u: Unfixed, choice: 'no_follow' | 'fixed', said: string) => {
    leave('merged', unfixedId(u), g.merged.map(unfixedId));
    choose(u.f.item!, choice, said, { zone: 'merged', id: unfixedId(u) });
  };
  const fixedId = ({ row: r, f }: Unfixed) => `f:${f.item ?? r.change + f.ref}`;
  const backToUnfixed = (u: Unfixed) => {
    leave('review-row', fixedId(u), g.fixed.map(fixedId));
    choose(u.f.item!, 'not_fixed', t('ui.BotReviewTable.notFixedSaid'), { zone: 'review-row', id: fixedId(u) });
  };
  const status = (r: ReviewedChange) => dots(latelyText(r, t) || t(`ui.BotReviewTable.status_${r.status}`), readText(r, t));
  const fixed = ({ row: r, f }: Unfixed) => {
    const id = fixedId({ row: r, f });
    const by = fixedText(f, t);
    if (!by) return change(r, id, t('ui.BotReviewTable.fixedOnSite'), f.title || f.ref || '');
    return (
      <LineRow key={id} zone="review-row" id={id} who={r.author || r.change} what={f.title || f.ref || ''} when={by}>
        <p className="bt-by mb-2">{dots(titleOf(r), placeOf(f))}</p>
        <Quote text={f.body} small />
        {f.fixed_since === 'bot' && f.check?.why && <p className="bt-note">{t('ui.BotReviewTable.checkFound', { why: f.check.why })}</p>}
        <div className="bt-acts">
          {f.item && <Act small icon="undo" data-testid="bot-reviews-not-fixed" onClick={() => backToUnfixed({ row: r, f })}>{t('ui.BotReviewTable.notFixed')}</Act>}
          <OpenLink small url={r.url} label={t('ui.Bots.openChange', { change: r.change })} />
          {f.fixed_since === 'bot' && f.check?.by.filter((c) => c.change !== r.change).map((c) => <OpenLink key={c.change} small url={c.url} label={t('ui.Bots.openChange', { change: c.change })} />)}
        </div>
      </LineRow>
    );
  };
  const news = looked === null ? [] : newsSince(rows, looked);

  const merged = all || further ? g.merged : g.merged.slice(0, FIRST_UNFIXED);
  const title = [g.approve.length > 0 && t('ui.Bots.long_approve', { count: g.approve.length }),
    g.merged.length > 0 && t('ui.Bots.long_unfixed', { count: g.merged.length }),
    asks > 0 && t('ui.Bots.long_asks', { count: asks })].filter(Boolean).join(t('ui.Bots.comma'));
  return (
    <>
      <PageHead title={title || t('ui.Bots.allDone')} sub={[t('ui.Bots.reviewedWeek', { days, count: rows.length }),
        refreshing ? t('ui.BotReviewTable.refreshing') : read_at && t('ui.InboxOverlay.updatedAt', { time: shortTime(read_at) })]
        .filter(Boolean).join(' · ')} />
      <Decisions bot={bot} />
      {error && <p className="bt-note" data-tone="error" role="alert" data-testid="bot-reviews-action-error">{error}</p>}
      {!title && <Calm title={t('ui.Bots.reviewCalm')} />}
      {g.approve.length > 0 && (
        <section>
          <Section title={t('ui.Bots.sec_approve')} icon="verified" hue={1} count={g.approve.length} />
          <div className="bt-trio" data-testid="bot-reviews-approve">
            {g.approve.map((r) => <ApproveCard key={changeId(r)} row={r} />)}
          </div>
        </section>
      )}
      {g.merged.length > 0 && (
        <section className={g.approve.length ? 'mt-7' : undefined}>
          <Section title={t('ui.Bots.sec_unfixed')} icon="report" hue="error" count={g.merged.length} />
          <div className="lk-card">
            <div className="lk-rows" ref={list} data-testid="bot-reviews-merged">
              {merged.map((u) => (
                <UnfixedRow key={unfixedId(u)} u={u} open={picked.merged === unfixedId(u)} onToggle={() => pick('merged', picked.merged === unfixedId(u) ? null : unfixedId(u))}
                  onFollow={() => follow(u)} onLeave={u.f.item ? () => leaveUnfixed(u, 'no_follow', t('ui.Bots.left')) : undefined}
                  onFixed={u.f.item ? () => leaveUnfixed(u, 'fixed', t('ui.BotReviewTable.isFixedSaid')) : undefined} />
              ))}
            </div>
            {merged.length < g.merged.length && (
              <div className="bt-more"><Go down onClick={() => { setAll(true); setAsked(true); }} data-testid="bot-reviews-more">{t('ui.Bots.moreN', { count: g.merged.length - merged.length })}</Go></div>
            )}
          </div>
        </section>
      )}
      {news.length > 0 && (
        <section className="mt-7">
          <Section title={t('ui.Bots.sinceLooked')} icon="update" count={news.length} />
          <div className="lk-card">
            <div className="bt-rest-list" data-testid="bot-reviews-news">
              {(allNews ? news : news.slice(0, FIRST_NEWS)).map(({ row: r, news: [c] }) => change(r, `n:${changeId(r)}`, newsText(c, t), c.title || titleOf(r)))}
            </div>
            {!allNews && news.length > FIRST_NEWS && (
              <div className="bt-more"><Go down onClick={() => setAllNews(true)} data-testid="bot-reviews-news-more">{t('ui.Bots.moreN', { count: news.length - FIRST_NEWS })}</Go></div>
            )}
          </div>
        </section>
      )}
      <Rest zone="review-rest" groups={[
        { key: 'for-you', icon: 'visibility', hue: 0, label: t('ui.Bots.restForYou'), count: g.forYou.length, body: () => g.forYou.map((k, i) => (
          <LineRow key={k.item ?? i} zone="review-row" id={k.item ?? `kept-${i}`} who={k.row.author || k.row.change} what={k.title || titleOf(k.row)}
            when={k.confidence != null ? t('ui.Bots.sureOf', { n: k.confidence }) : status(k.row)}>
            <p className="bt-by mb-2">{[titleOf(k.row), placeOf(k)].filter(Boolean).join(' · ')}</p>
            <Quote text={k.body} small />
            <div className="bt-acts">
              {k.item && <Act small out icon="content_copy" title={t('ui.BotReviewTable.sendHint')}
                onClick={() => { void send(k); }} data-testid="bot-reviews-send">{t('ui.Bots.copyAndOpen')}</Act>}
              {k.item && <Act small icon="close" data-testid="bot-reviews-ignore"
                onClick={() => choose(k.item!, 'ignore', t('ui.Bots.ignored'))}>{t('ui.BotReviewTable.ignore')}</Act>}
            </div>
          </LineRow>
        )) },
        { key: 'others', icon: 'hourglass_top', label: t('ui.Bots.restReviewing'), count: g.others.length, body: () => g.others.map((o) => change(o.row, `o:${o.row.source}:${o.row.change}`, why(o))) },
        { key: 'fixed', icon: 'build_circle', hue: 'good', label: t('ui.Bots.restFixed'), count: g.fixed.length, body: () => g.fixed.map(fixed) },
        { key: 'silent', icon: 'check_circle', hue: 'good', label: t('ui.Bots.restClean'), count: g.silent.length, body: () => g.silent.map((r) => change(r, `s:${r.source}:${r.change}`, status(r))) },
        { key: 'cancelled', icon: 'cancel', hue: 'off', label: t('ui.Bots.restCancelled'), count: g.cancelled.length, body: () => g.cancelled.map((r) => change(r, `c:${changeId(r)}`, status(r))) },
        { key: 'kept', icon: 'chat_bubble', label: t('ui.Bots.restKept'), count: keptQ.data?.length ?? 0, body: () => <BotKeptComments botId={bot.id} /> },
        { key: 'tracked', icon: 'bookmark', label: t('ui.Bots.restTracked'), count: tracked.length, body: () => <Tracked bot={bot} /> },
      ]} />
    </>
  );
}

function ApproveCard({ row }: { row: ReviewedChange }) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);
  return (
    <article className="bt-ok" data-testid={`bot-reviews-approve-${row.change}`}>
      <div className="bt-from">
        <Face name={row.author || row.change} small />
        <span className="lk-cut min-w-0 flex-1 text-small text-[var(--color-text-muted)]">{[row.author, shortTime(row.created_at ?? row.reviewed_at)].filter(Boolean).join(' · ')}</span>
        <Tag icon="check" hue="good">{t('ui.Bots.nothingBlocks')}</Tag>
      </div>
      <ArriveTitle id={changeId(row)}>{titleOf(row)}</ArriveTitle>
      <Quote text={saidOf(row)} cut={84} small />
      {row.read_late && <p className="bt-note">{readText(row, t)}</p>}
      <div className="lk-acts mt-3.5">
        <Act main out data-testid={`bot-reviews-go-approve-${row.change}`}
          onClick={() => { const to = webUrl(row.url); setFailed(!to); if (to) openExternal(to).catch(() => setFailed(true)); }}>{t('ui.BotReviewTable.goApprove')}</Act>
        <Tag>{row.change}</Tag>
      </div>
      {failed && <span className="bt-note select-all" data-tone="error" role="alert">{t('ui.BotsReview.openFailed', { url: row.url })}</span>}
    </article>
  );
}

function UnfixedRow({ u, open, onToggle, onFollow, onLeave, onFixed }: { u: Unfixed; open: boolean; onToggle: () => void; onFollow: () => void; onLeave?: () => void; onFixed?: () => void }) {
  const { t } = useTranslation();
  const at = useArrive<HTMLButtonElement>(unfixedId(u));
  return (
    <Open open={open} onToggle={onToggle} buttonRef={at} data-item-id={unfixedId(u)}
      row={<>
        <span className="lk-bar" data-hue="error" />
        <span className="lk-say">
          <span className={open ? 'font-semibold' : 'lk-cut2'}>{u.f.title || u.f.ref}</span>
          <small className={open ? undefined : 'lk-cut2'}>{unfixedLine(u, t)}</small>
        </span>
      </>}>
      <p className="bt-by mb-2">{[titleOf(u.row), placeOf(u.f)].filter(Boolean).join(' · ')}</p>
      <Quote text={u.f.body} cut={200} />
      {u.f.check?.why && u.f.check.verdict !== 'gone' && <p className="bt-note">{t('ui.BotReviewTable.checkFound', { why: u.f.check.why })}</p>}
      <div className="lk-acts mt-3.5">
        <Act icon="bolt" onClick={onFollow} data-testid="bot-reviews-follow">{t('ui.Bots.follow')}</Act>
        {onFixed && <Act icon="check" data-testid="bot-reviews-is-fixed" onClick={onFixed}>{t('ui.BotReviewTable.isFixed')}</Act>}
        {onLeave && <Act icon="close" data-testid="bot-reviews-leave" onClick={onLeave}>{t('ui.Bots.leave')}</Act>}
        <OpenLink url={u.row.url} label={t('ui.Bots.openChange', { change: u.row.change })} />
      </div>
    </Open>
  );
}
