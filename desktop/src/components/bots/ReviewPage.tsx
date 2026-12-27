/**
 * ReviewPage — a Bot that reviews code changes: the ones the person can approve now, each a
 * card, then the problems that were merged unfixed. Everything else is counted at the end:
 * comments it kept for the person, changes still under review, fixed problems, changes with
 * nothing to say, and every comment kept in the last 30 days (the person's only copy).
 *
 * It answers from the Bot's records and the live state the Bot runtime keeps fresh (GET
 * /bots/{id}/reviews): opening it never reads the review system. "Approve" opens the change
 * there, where the person approves. "Let Swarm follow up" starts a chat with the comment and
 * records that, "leave it" records that: either takes the problem off the list and the count.
 *
 * @exports ReviewPage, useReviewGroups
 */
import { useState } from 'react';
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
import { ArriveButton, ArriveTitle, Calm, LineRow, OpenLink, PageHead, Quote, Rest, useBots } from './kit';
import { Decisions, Tracked, asksOf, proposalsOf, trackedOf, useRun } from './decisions';
import { changeId, groupsOf, isSummary, placeOf, shortTime, unfixedId, type Kept, type Other, type Unfixed } from './reviewGroups';

/** How often the page reads again while the Bot runtime reads the changes' state. */
const REFRESH_POLL_MS = 1500;

const titleOf = (r: ReviewedChange) => r.title || r.what || r.change;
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
  const { picked, pick, toChat, notify, putAway, gone } = useBots();
  const { run, error } = useRun();
  const { q, groups: g } = useReviewGroups(bot.id, bot.last_wake_at);
  const keptQ = useQuery(overlayQuery.botKeptComments(bot.id));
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
  const choose = (item: string, choice: ReviewChoice, said: string) =>
    putAway({ ids: [item], bot: bot.id, said, counted: choice === 'no_follow' ? { bot: bot.id, kind: 'unfixed' } : undefined, write: () => botsService.reviewChoice(bot.id, item, choice) });
  const send = async (k: Kept) => {
    const text = [placeOf(k), k.body || k.title].filter(Boolean).join('\n\n');
    if (!(await copyToClipboard(text))) { notify(t('ui.BotReviewTable.copyFailed')); return; }
    const to = webUrl(k.row.url);
    try { if (to) await openExternal(to); } catch { notify(t('ui.BotsReview.openFailed', { url: k.row.url })); return; }
    choose(k.item!, 'sent', t('ui.Bots.copied'));
  };
  const why = (o: Other) => (o.why === 'stale' && o.row.live_at ? t('ui.BotReviewTable.staleSince', { time: shortTime(o.row.live_at) })
    : o.why === 'wait' ? t('ui.BotReviewTable.whyWait', { count: o.row.blocking_open }) : t(`ui.BotReviewTable.why_${o.why}`));
  const change = (r: ReviewedChange, id: string, when: string, what = titleOf(r)) => (
    <LineRow key={id} zone="review-row" id={id} who={r.author || r.change} what={what} when={when}>
      <Quote text={saidOf(r) || t('ui.BotReviewTable.noSummary')} small />
      <div className="bt-acts"><OpenLink url={r.url} label={t('ui.Bots.openChange', { change: r.change })} /></div>
    </LineRow>
  );
  const status = (r: ReviewedChange) => t(`ui.BotReviewTable.status_${r.status}`);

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
        <div className="bt-trio" data-testid="bot-reviews-approve">
          {g.approve.map((r) => <ApproveCard key={changeId(r)} row={r} />)}
        </div>
      )}
      {g.merged.length > 0 && (
        <>
          <h4 className="bt-zone">{t('ui.Bots.mergedTitle')}</h4>
          <div data-testid="bot-reviews-merged">
            {g.merged.map((u) => {
              const id = unfixedId(u);
              const open = picked.merged === id;
              return (
                <div key={id} className="bt-bad" data-open={open || undefined}>
                  <ArriveButton id={id} className="bt-link-row text-left" aria-expanded={open} onClick={() => pick('merged', open ? null : id)}>
                    <span className="bt-link-text">{u.f.title || u.f.ref}</span>
                    <span className="bt-by">{[u.row.author, u.row.change].filter(Boolean).join(' · ')}</span>
                  </ArriveButton>
                  {open && (
                    <>
                      <p className="bt-by mb-2">{[titleOf(u.row), placeOf(u.f)].filter(Boolean).join(' · ')}</p>
                      <Quote text={u.f.body} cut={200} />
                      <div className="bt-acts">
                        <button type="button" className="btn-md btn-primary" onClick={() => follow(u)} data-testid="bot-reviews-follow">{t('ui.Bots.follow')}</button>
                        {u.f.item && <button type="button" className="btn-md btn-secondary" data-testid="bot-reviews-leave"
                          onClick={() => choose(u.f.item!, 'no_follow', t('ui.Bots.left'))}>{t('ui.Bots.leave')}</button>}
                        <OpenLink url={u.row.url} label={t('ui.Bots.openChange', { change: u.row.change })} />
                      </div>
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}
      <Rest zone="review-rest" groups={[
        { key: 'for-you', label: t('ui.Bots.restForYou'), count: g.forYou.length, body: () => g.forYou.map((k, i) => (
          <LineRow key={k.item ?? i} zone="review-row" id={k.item ?? `kept-${i}`} who={k.row.author || k.row.change} what={k.title || titleOf(k.row)}
            when={k.confidence != null ? t('ui.Bots.sureOf', { n: k.confidence }) : status(k.row)}>
            <p className="bt-by mb-2">{[titleOf(k.row), placeOf(k)].filter(Boolean).join(' · ')}</p>
            <Quote text={k.body} small />
            <div className="bt-acts">
              {k.item && <button type="button" className="btn-md btn-secondary" title={t('ui.BotReviewTable.sendHint')}
                onClick={() => { void send(k); }} data-testid="bot-reviews-send">{t('ui.Bots.copyAndOpen')}</button>}
              {k.item && <button type="button" className="btn-md btn-ghost" data-testid="bot-reviews-ignore"
                onClick={() => choose(k.item!, 'ignore', t('ui.Bots.ignored'))}>{t('ui.BotReviewTable.ignore')}</button>}
            </div>
          </LineRow>
        )) },
        { key: 'others', label: t('ui.Bots.restReviewing'), count: g.others.length, body: () => g.others.map((o) => change(o.row, `o:${o.row.source}:${o.row.change}`, why(o))) },
        { key: 'fixed', label: t('ui.Bots.restFixed'), count: g.fixed.length, body: () => g.fixed.map((u) => change(u.row, `f:${u.f.item ?? u.row.change + u.f.ref}`, status(u.row), u.f.title || u.f.ref || '')) },
        { key: 'silent', label: t('ui.Bots.restClean'), count: g.silent.length, body: () => g.silent.map((r) => change(r, `s:${r.source}:${r.change}`, status(r))) },
        { key: 'kept', label: t('ui.Bots.restKept'), count: keptQ.data?.length ?? 0, body: () => <BotKeptComments botId={bot.id} /> },
        { key: 'tracked', label: t('ui.Bots.restTracked'), count: tracked.length, body: () => <Tracked bot={bot} /> },
      ]} />
    </>
  );
}

function ApproveCard({ row }: { row: ReviewedChange }) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);
  return (
    <article className="bt-ok" data-testid={`bot-reviews-approve-${row.change}`}>
      <span className="bt-by">{[row.author, row.change, shortTime(row.created_at ?? row.reviewed_at)].filter(Boolean).join(' · ')}</span>
      <ArriveTitle id={changeId(row)}>{titleOf(row)}</ArriveTitle>
      <Quote text={saidOf(row)} cut={84} small />
      <div className="bt-acts">
        <button type="button" className="btn-md btn-primary" data-testid={`bot-reviews-go-approve-${row.change}`}
          onClick={() => { const to = webUrl(row.url); setFailed(!to); if (to) openExternal(to).catch(() => setFailed(true)); }}>{t('ui.BotReviewTable.goApprove')}</button>
      </div>
      {failed && <span className="bt-note select-all" data-tone="error" role="alert">{t('ui.BotsReview.openFailed', { url: row.url })}</span>}
    </article>
  );
}
