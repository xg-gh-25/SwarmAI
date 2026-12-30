/**
 * ReviewPage — a Bot that reviews code changes (docs/design/2026-12-30-review-bot-page.md):
 * four numbers of the last 7 days, the changes the Bot reviewed that wait for the person's
 * approval (one quiet line under them for what it has still to review), and one table of what
 * was reviewed.
 *
 * It answers from what the Bot runtime keeps fresh (GET /bots/{id}/reviews): opening it waits
 * for no review site. Opening it and coming back to the window ask for a read when the last one
 * is older than a minute (`useLook`); what is shown stays until its answer is there. The person approves on the review site; nothing here approves for them. The
 * numbers choose what the table shows, and nothing else does. In an opened row a problem
 * merged unfixed can be handed to Swarm (a chat starts with the comment), left alone, or said
 * to be fixed; each is recorded at once and can be taken back in the same place.
 *
 * @exports ReviewPage, useReviews
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { overlayQuery } from '../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../layout/OverlayState';
import { botsService, type BotDetail, type ReviewChoice, type ReviewedChange, type ReviewFinding } from '../../services/bots';
import { webUrl } from '../inbox/parts';
import { reviewFollowPrompt } from '../inbox/chatPrompt';
import { openExternal } from '../../utils/openExternal';
import { openSettings } from '../common/settingsEvents';
import { Act, Chevron, Face, Go, Open, Section, Tally, type Hue, type TallyPart } from '../look';
import { OpenLink, PageHead, Quote, useBots } from './kit';
import { Decisions, asksOf, proposalsOf, useRun } from './decisions';
import { adviceText, approvedText, changeId, crText, heldOf, lineOf, placeOf, shortTime, siteOf, stopOf, titleOf, versionText, waitingOf, whyText } from './reviewText';

/** How often the page reads again: while the Bot runtime reads the review site, and otherwise. */
const REFRESH_POLL_MS = 1500;
const LOOK_MS = 60_000;
/** Rows of the table at first, and what "See more" adds. */
const FIRST_ROWS = 10;
const MORE_ROWS = 20;

type Shown = 'all' | 'commented' | 'approved';
const SHOWS: Record<Shown, (r: ReviewedChange) => boolean> = {
  all: (r) => !r.unread, commented: (r) => r.comments.count > 0, approved: (r) => !!r.approved_you };

export function useReviews(botId: string, lastWake: string | null | undefined) {
  // read again after each wake, under another key: what was there stays until it is
  return useQuery({ ...overlayQuery.botReviews(botId, lastWake), placeholderData: keepPreviousData, refetchInterval: (x) => (x.state.data?.refreshing ? REFRESH_POLL_MS : LOOK_MS) });
}

/** The page is looked at, now and whenever the window is come back to (from the review site,
 *  another app): *onRead* once a read runs because of it. */
function useLook(botId: string, onRead: () => void) {
  const then = useRef(onRead);
  then.current = onRead;
  useEffect(() => {
    let here = true;
    let asking = false;
    const look = () => {
      if (asking || document.visibilityState === 'hidden') return;
      asking = true;
      // not answered: the runtime reads by itself all the same
      botsService.lookAtReviews(botId).then((runs) => { if (runs && here) then.current(); }, () => undefined).finally(() => { asking = false; });
    };
    look();
    window.addEventListener('focus', look);
    document.addEventListener('visibilitychange', look);
    return () => {
      here = false;
      window.removeEventListener('focus', look);
      document.removeEventListener('visibilitychange', look);
    };
  }, [botId]);
}

export function ReviewPage({ bot }: { bot: BotDetail }) {
  const { t } = useTranslation();
  const { gone } = useBots();
  const qc = useQueryClient();
  const q = useReviews(bot.id, bot.last_wake_at);
  useLook(bot.id, () => { void q.refetch(); });
  // the number beside the Bot is this list's: read again when the list changed
  const count = q.data && waitingOf(q.data.rows).length;
  const counted = useRef(count);
  useEffect(() => {
    if (counted.current !== undefined && count !== undefined && counted.current !== count) void qc.invalidateQueries({ queryKey: overlayQuery.botsRoster().queryKey });
    counted.current = count ?? counted.current;
  }, [count, qc]);
  const [shown, setShown] = useState<Shown>('all');
  const [limit, setLimit] = useState(FIRST_ROWS);
  const waits = useRef<HTMLElement | null>(null);
  const table = useRef<HTMLElement | null>(null);

  if (q.isError && !q.data) return <OverlayError testid="bot-reviews-error" message={t('ui.BotReviewTable.unreadable')} onRetry={() => { void q.refetch(); }} />;
  if (!q.data) return <OverlayLoading testid="bot-reviews-loading" />;
  const { rows, read_at, refreshing, unread_queue } = q.data;

  const waiting = waitingOf(rows);
  const of = (s: Shown) => rows.filter(SHOWS[s]);
  // the keyboard goes on from where the number leads
  const goTo = (el: HTMLElement | null) => { el?.focus({ preventScroll: true }); el?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }); };
  const show = (s: Shown) => { setShown(s === shown ? 'all' : s); setLimit(FIRST_ROWS); goTo(table.current); };
  const note = (key: string, count: number) => (count ? t(`ui.BotReviewTable.note_${key}`, { count }) : undefined);
  const parts: TallyPart[] = [
    { key: 'waits', hue: 1, n: waiting.length, what: t('ui.BotReviewTable.num_waits'), onGo: () => goTo(waits.current) },
    { key: 'reviewed', hue: 0, n: of('all').length, what: t('ui.BotReviewTable.num_reviewed'), note: note('own', of('all').filter((r) => r.own).length), on: shown === 'all', onGo: () => show('all') },
    { key: 'commented', hue: 3, n: of('commented').length, what: t('ui.BotReviewTable.num_commented'), note: note('unseen', of('commented').filter((r) => r.comments.drafts > 0).length), on: shown === 'commented', onGo: () => show('commented') },
    { key: 'approved', hue: 2, n: of('approved').length, what: t('ui.BotReviewTable.num_approved'), note: note('merged', of('approved').filter((r) => r.status === 'merged').length), on: shown === 'approved', onGo: () => show('approved') },
  ];
  const asks = asksOf(bot, gone).length + proposalsOf(bot, gone).length + (bot.waits?.records ?? 0);
  const title = [waiting.length > 0 && t('ui.Bots.long_approve', { count: waiting.length }), asks > 0 && t('ui.Bots.long_asks', { count: asks })].filter(Boolean).join(t('ui.Bots.comma'));
  const list = of(shown);
  return (
    <>
      <PageHead title={title || t(read_at && !unread_queue ? 'ui.BotReviewTable.noneWaits' : read_at ? 'ui.BotReviewTable.notAllRead' : 'ui.BotReviewTable.notReadYet')}
        sub={[t('ui.BotReviewTable.window'), read_at && t('ui.InboxOverlay.updatedAt', { time: shortTime(read_at) }), refreshing && t('ui.BotReviewTable.refreshing')].filter(Boolean).join(' · ')} />
      {unread_queue && <p className="bt-note mb-4" role="status" data-testid="bot-reviews-unread-queue">{t('ui.BotReviewTable.queueUnread', { site: siteOf({ source: unread_queue }) })}</p>}
      {q.isError && <p className="bt-note mb-4" data-tone="error" role="alert">{t('ui.BotReviewTable.unreadable')}</p>}
      <Decisions bot={bot} />
      {(read_at || rows.length > 0) && <>
        <Tally parts={parts} lined />
        <section ref={waits} tabIndex={-1} className="bt-goal" aria-label={t('ui.Bots.sec_approve')}>
          <Section title={t('ui.Bots.sec_approve')} icon="verified" hue={1} count={waiting.length} />
          {!waiting.length ? <p className="bt-note" data-testid="bot-reviews-waits-none">{t(unread_queue ? 'ui.BotReviewTable.notAllRead' : 'ui.BotReviewTable.noneWaits')}</p> : (
            <div className="lk-card bt-asked" data-testid="bot-reviews-waits">
              {waiting.map((r) => <Waiting key={changeId(r)} row={r} />)}
            </div>
          )}
          <Held rows={heldOf(rows)} />
        </section>
        <section ref={table} tabIndex={-1} className="bt-goal mt-7" aria-label={t(`ui.BotReviewTable.table_${shown}`)}>
          <Section title={t(`ui.BotReviewTable.table_${shown}`)} icon="rate_review" hue={0} count={list.length} />
          {!list.length ? <p className="bt-note" data-testid="bot-reviews-none">{t('ui.BotReviewTable.tableNone')}</p> : (
            <div className="lk-card">
              <div className="bt-cr-cols" aria-hidden>{COLUMNS.map((c) => <span key={c}>{t(`ui.BotReviewTable.col_${c}`)}</span>)}</div>
              <div className="lk-rows" data-testid="bot-reviews-table">
                {list.slice(0, limit).map((r) => <Row key={changeId(r)} bot={bot.id} row={r} />)}
              </div>
              {list.length > limit && (
                <div className="bt-more"><Go down onClick={() => setLimit(limit + MORE_ROWS)} data-testid="bot-reviews-more">{t('ui.BotReviewTable.seeMore', { count: list.length - limit })}</Go></div>
              )}
            </div>
          )}
        </section>
      </>}
    </>
  );
}

const CR_HUE: Partial<Record<ReviewedChange['cr']['code'], Hue>> = { merged: 'good', approved: 'good', failed: 'error', fault: 'error', unread: 'soon', unknown: 'soon' };
const FIX_HUE: Record<string, Hue> = { open: 'error', unsure: 'soon', fixed: 'good' };
const SEEN_HUE: Record<string, Hue> = { draft: 'soon', unknown: 'soon' };
/** A state in words, coloured by what it says: no fill, so it is no button. */
const Say = ({ hue, children }: { hue?: Hue; children: ReactNode }) => <span className="bt-says" data-hue={hue}>{children}</span>;

/** Why a review failed, as it was recorded (in English): small, beside the page's own words. */
const Why = ({ text }: { text: string }) => <small className="lk-cut2" title={text} lang="en" data-testid="bot-reviews-why">{text}</small>;

/** What the Bot has still to review, or cannot, in one quiet line: opened, their titles with the
 *  reason each. When the Bot itself is what holds them up it leads to where that is put right. */
function Held({ rows }: { rows: ReviewedChange[] }) {
  const { t } = useTranslation();
  const { openGear } = useBots();
  const [open, setOpen] = useState(false);
  if (!rows.length) return null;
  const never = rows.filter((r) => r.held?.final);
  const stopped = rows.filter(stopOf);
  const still = rows.length - never.length - stopped.length;
  const line = [stopped.length > 0 && t('ui.BotReviewTable.heldStopped', { why: whyText(stopped[0], t), count: stopped.length }),
    still > 0 && t('ui.BotReviewTable.heldStill', { count: still }), never.length > 0 && t('ui.BotReviewTable.heldNever', { count: never.length })].filter(Boolean).join(' · ');
  const model = stopped.length > 0 && stopOf(stopped[0]) === 'no_model';
  return (
    <div className="bt-held" data-testid="bot-reviews-held">
      <div className="bt-held-line">
        <button type="button" className="text-left" aria-expanded={open} onClick={() => setOpen(!open)}>{line}<Chevron down /></button>
        {stopped.length > 0 && <Act small onClick={() => (model ? openSettings('ai-models') : openGear('settings'))} data-testid="bot-reviews-held-go">{t(model ? 'ui.Bots.modelSettings' : 'ui.BotsOverlay.goSettings')}</Act>}
      </div>
      {open && (
        <ul>
          {rows.map((r) => (
            <li key={changeId(r)} data-testid={`bot-reviews-held-${r.change}`}>
              <b className="lk-cut">{titleOf(r)}</b>
              <span>{whyText(r, t)}</span>
              <small>{[r.author, r.change].filter(Boolean).join(' · ')}</small>
              {r.held?.why && <Why text={r.held.why} />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Waiting({ row: r }: { row: ReviewedChange }) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);
  const main = r.advice === 'approve';
  const { problems, open, count, fix, unread } = r.comments;
  const line = lineOf(r, t);
  const said = !open ? 'Fixed' : fix === 'unsure' ? 'Unsure' : 'Open';
  const fact = (key: string, value: ReactNode, small?: string) => (
    <div><dt>{t(`ui.BotReviewTable.fact_${key}`)}</dt><dd>{value}{small && <small>{small}</small>}</dd></div>
  );
  return (
    <article data-testid={`bot-reviews-waits-${r.change}`}>
      <div className="bt-asked-top">
        <Face name={r.author || r.change} small />
        <div className="lk-say">
          <h3>{titleOf(r)}</h3>
          {line && <p className="lk-cut2" title={line}>{line}</p>}
          <small>{[r.author, r.change, approvedText(r, t)].filter(Boolean).join(' · ')}</small>
        </div>
        <Act main={main} out data-testid={`bot-reviews-go-${r.change}`}
          onClick={() => { const to = webUrl(r.url); setFailed(!to); if (to) openExternal(to).catch(() => setFailed(true)); }}>
          {t(main ? 'ui.BotReviewTable.goApprove' : 'ui.BotReviewTable.goLook', { site: siteOf(r) })}</Act>
      </div>
      {failed && <span className="bt-note select-all" data-tone="error" role="alert">{t('ui.BotsReview.openFailed', { url: r.url })}</span>}
      <dl>
        {fact('cr', <Say hue={CR_HUE[r.cr.code]}>{crText(r, t)}</Say>, versionText(r, t))}
        {fact('read', t('ui.BotReviewTable.read_this', { n: r.revision }))}
        {fact('comments', problems ? <Say hue={said === 'Open' ? 'error' : said === 'Unsure' ? 'soon' : 'good'}>{t(`ui.BotReviewTable.problems${said}`, { count: problems, open })}</Say>
          : unread ? <Say hue="soon">{t('ui.BotReviewTable.commentsUnread')}</Say> : count ? t('ui.BotReviewTable.noProblems', { count }) : t('ui.BotReviewTable.none'))}
        {fact('advice', <b>{adviceText(r, t)}</b>, r.advice === 'dont_approve' ? r.direction?.why : undefined)}
      </dl>
    </article>
  );
}

const COLUMNS = ['cr', 'reviewed', 'state', 'comments', 'fix', 'approved'] as const;

function Row({ bot, row: r }: { bot: string; row: ReviewedChange }) {
  const { t } = useTranslation();
  const { picked, pick } = useBots();
  const id = changeId(r);
  const open = picked.review === id;
  const { count, seen, fix, drafts } = r.comments;
  const you = r.approved_you;
  const others = (r.approved_by ?? []).filter((a) => !you || you.older || a.toLowerCase() !== (r.you ?? '').toLowerCase());
  const approved = [you && (you.older ? t('ui.BotReviewTable.youOlder', { n: you.revision }) : t('ui.BotReviewTable.you')), ...others].filter(Boolean).join(t('ui.Bots.listSep'));
  const cell = (key: (typeof COLUMNS)[number], value: ReactNode, small?: ReactNode) => (
    <span className="bt-cell"><i>{t(`ui.BotReviewTable.col_${key}`)}</i><span>{value}{small && <small>{small}</small>}</span></span>
  );
  return (
    <Open open={open} onToggle={() => pick('review', open ? null : id)} className="bt-cr" data-testid={`bot-reviews-row-${r.change}`}
      row={<>
        <span className="lk-say"><b className="lk-cut2">{titleOf(r)}</b><small className="lk-cut">{r.own ? t('ui.BotReviewTable.own') : r.author}{' · '}{r.change}</small></span>
        {cell('reviewed', r.unread ? t('ui.BotReviewTable.botUnread') : shortTime(r.reviewed_at))}
        {cell('state', <Say hue={CR_HUE[r.cr.code]}>{crText(r, t)}</Say>)}
        {cell('comments', count ? t('ui.BotReviewTable.nComments', { count }) : t('ui.BotReviewTable.none'), seen && <Say hue={SEEN_HUE[seen]}>{t(`ui.BotReviewTable.seen_${seen}`)}</Say>)}
        {cell('fix', fix ? <Say hue={FIX_HUE[fix]}>{t(`ui.BotReviewTable.fix_${fix}`)}</Say> : '—')}
        {cell('approved', approved || (r.approved_by ? '—' : t('ui.BotReviewTable.approvedUnknown')))}
      </>}>
      {r.findings.map((f, i) => <Finding key={f.ref ?? i} bot={bot} row={r} f={f} />)}
      {!r.findings.length && <Quote text={[r.what, r.summary, r.direction?.why].filter(Boolean).join('\n\n') || (r.unread ? lineOf(r, t) : t('ui.BotReviewTable.noSummary'))} />}
      {r.unread?.why && <p className="bt-note" lang="en">{r.unread.why}</p>}
      <div className="lk-acts mt-3.5">
        <OpenLink url={r.url} label={t(drafts > 0 && r.status !== 'abandoned' ? 'ui.BotReviewTable.goSend' : 'ui.BotReviewTable.goLook', { site: siteOf(r) })} testid="bot-reviews-open" />
      </div>
    </Open>
  );
}

/** Who or what fixed a problem after the merge; '' when the review site says it is fixed. */
function fixedBy(f: ReviewFinding, t: ReturnType<typeof useTranslation>['t']): string {
  if (!f.fixed_since) return '';
  if (f.fixed_since === 'person') return t('ui.BotReviewTable.fixedYouSaid');
  const by = f.check?.by ?? [];
  if (!by.length) return t('ui.BotReviewTable.fixedSince');
  if (by[0].revision) return t('ui.BotReviewTable.fixedInVersion', { n: by[0].revision });
  return t(by.length > 1 ? 'ui.BotReviewTable.fixedByOneOf' : 'ui.BotReviewTable.fixedBy', { who: by.map((c) => c.change).join(t('ui.Bots.listSep')) });
}

function Finding({ bot, row: r, f }: { bot: string; row: ReviewedChange; f: ReviewFinding }) {
  const { t } = useTranslation();
  const { toChat } = useBots();
  const { run, busy, error } = useRun();
  const here = useRef<HTMLElement | null>(null);
  // its button goes with the answer: the keyboard stays at the problem
  const choose = (choice: ReviewChoice) => { here.current?.focus({ preventScroll: true }); void run(() => botsService.reviewChoice(bot, f.item!, choice)); };
  const follow = () => {
    if (toChat(reviewFollowPrompt({ change: r.change, url: r.url, author: r.author, title: f.title || f.ref || '', where: placeOf(f), body: f.body }), true)) choose('handed');
  };
  // after the merge nobody on the review site resolves it: here the person decides
  const mine = r.status === 'merged' && f.problem && !!f.item;
  const stands = mine && (f.fix === 'open' || f.fix === 'unsure');
  const facts = [f.problem && t('ui.BotReviewTable.mustFix'), f.by === 'you' && t('ui.BotReviewTable.byHand'), placeOf(f), f.revision && t('ui.BotReviewTable.version', { n: f.revision }),
    t(`ui.BotReviewTable.seen_${f.seen}`), f.problem && f.fix ? t(`ui.BotReviewTable.fix_${f.fix}`) : f.state === 'fixed' && t('ui.BotReviewTable.fix_fixed'), fixedBy(f, t), f.choice === 'handed' && t('ui.BotReviewTable.handed')];
  return (
    <article ref={here} tabIndex={-1} className="bt-found" data-testid={`bot-reviews-finding-${f.ref ?? 'kept'}`}>
      <h4>{f.title || f.ref}</h4>
      <p className="bt-by">{facts.filter(Boolean).join(' · ')}</p>
      <Quote text={f.body} cut={200} />
      {f.check?.why && <p className="bt-note">{t('ui.BotReviewTable.checkFound', { why: f.check.why, time: shortTime(f.check.looked_at) })}</p>}
      {stands && !f.check && <p className="bt-note">{t('ui.BotReviewTable.checkNone')}</p>}
      {(f.replies ?? []).map((x, i) => <p key={i} className="bt-said mt-2"><b className="font-semibold">{x.author}</b>{t('ui.Bots.colon')}{x.text}</p>)}
      {error && <p className="bt-note" data-tone="error" role="alert" data-testid="bot-reviews-action-error">{error}</p>}
      {mine && (stands || f.fixed_since || f.fix === 'left') && (
        <div className="bt-acts">
          {stands && <Act small icon="bolt" disabled={busy} onClick={follow} data-testid="bot-reviews-follow">{t('ui.Bots.follow')}</Act>}
          {stands && <Act small icon="check" disabled={busy} onClick={() => choose('fixed')} data-testid="bot-reviews-is-fixed">{t('ui.BotReviewTable.isFixed')}</Act>}
          {stands && <Act small icon="close" disabled={busy} onClick={() => choose('no_follow')} data-testid="bot-reviews-leave">{t('ui.Bots.leave')}</Act>}
          {!stands && <Act small icon="undo" disabled={busy} onClick={() => choose('not_fixed')} data-testid="bot-reviews-not-fixed">{t('ui.BotReviewTable.notFixed')}</Act>}
          {f.check?.by.filter((c) => f.fixed_since === 'bot' && c.change !== r.change).map((c) => <OpenLink key={c.change} small url={c.url} label={t('ui.Bots.openChange', { change: c.change })} />)}
        </div>
      )}
    </article>
  );
}
