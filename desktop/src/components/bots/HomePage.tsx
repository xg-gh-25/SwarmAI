/**
 * HomePage — the overview Bots opens on, by what the person has to do and not by Bot: who
 * waits for an answer (the first one large, with its draft), what is due within the week, what
 * can be approved, what was merged unfixed, what a Bot asks; then what is new and can wait.
 * The numbers on top say what the total is made of and lead to their section. A thing opens on
 * its Bot's page; only "done" and "approve" act from here.
 *
 * The numbers are the roster's (`waits`), the rows each page's own: a section whose rows are
 * still being read, or cannot be, says so and still leads to its Bot.
 */
import { useEffect, useRef, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { overlayQuery } from '../layout/overlayQueries';
import { isPublisher } from '../../services/social';
import { inboxService, type ItemOut, type TrendSummaryOut } from '../../services/inbox';
import { statusReason } from '../layout/botsText';
import { channelIcon, clockTime, relTime, webUrl } from '../inbox/parts';
import { openExternal } from '../../utils/openExternal';
import { Act, Chevron, DateTile, Face, Go, Icon, Section, Tally, type Hue, type TallyPart } from '../look';
import { dueTile } from './agenda';
import { asksOf, proposalsOf } from './decisions';
import { checkedText } from './followed';
import { useInboxItems } from './InboxPage';
import { useDiscuss, useDraft } from './reply';
import { useReviewGroups } from './ReviewPage';
import { changeId, readText, titleOf, unfixedId, unfixedLine } from './reviewGroups';
import { settingsOf } from './stopped';
import { mainOf } from './publish/model';
import { INBOX_BOT, JOBS, waitsLong, type BotRow } from './roster';
import { jobHealth } from './jobHealth';
import { Calm, Mark, PageHead, StopLine, useBots } from './kit';

/** Rows a section lists before "more". */
const ROWS = 3;

type Kind = 'reply' | 'due' | 'approve' | 'unfixed' | 'asks' | 'draft';
const KINDS: Array<[Kind, Hue, string]> = [['reply', 0, 'chat'], ['due', 'soon', 'event'], ['asks', 2, 'help'], ['draft', 2, 'smart_toy'],
  ['approve', 1, 'verified'], ['unfixed', 'error', 'report']];
const LOOK = Object.fromEntries(KINDS.map(([k, hue, icon]) => [k, { hue, icon }])) as Record<Kind, { hue: Hue; icon: string }>;

function waitsOf(r: BotRow, k: Kind): number {
  const w = r.row?.waits ?? {};
  return k === 'asks' ? (w.escalation ?? 0) + (w.proposal ?? 0) + (w.records ?? 0) : w[k] ?? 0;
}

/** Shown once the roster was read: a list that is loading or cannot be read never says that
 *  nothing waits, and neither does a Bot whose count is unknown. */
export function HomePage({ rows, readAt }: { rows: BotRow[]; readAt: number }) {
  const { t } = useTranslation();
  const { go, openGear } = useBots();
  const trends = useQuery({ ...overlayQuery.inboxTrends(), enabled: rows.some((r) => r.key === 'signals') });
  const jobs = useQuery(overlayQuery.jobsRoster());
  // the title of the note a publishing Bot has ready
  const publisher = rows.find((r) => isPublisher(r.key) && (r.row?.status_params?.ready || r.row?.status_params?.uploading));
  const published = useQuery({ ...overlayQuery.socialPage(publisher?.key ?? ''), enabled: !!publisher });
  const body = useRef<HTMLDivElement | null>(null);
  const waiting = rows.filter((r) => r.count > 0);
  const unknown = rows.filter((r) => r.unknown);
  const total = waiting.reduce((n, r) => n + r.count, 0);
  const news: Array<{ r: BotRow; text: string; sub: string; hue: Hue }> = rows.map((r) => ({ r, hue: r.hue, ...newsOf(r, trends.data) })).filter((x) => x.text);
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
  const parts: TallyPart[] = KINDS.map(([key, hue]) => ({ key, hue, n: waiting.reduce((n, r) => n + waitsOf(r, key), 0) }))
    .filter((p) => p.n > 0).map((p) => ({ ...p, what: t(`ui.Bots.tally_${p.key}`, { count: p.n }),
      onGo: () => body.current?.querySelector(`[data-kind="${p.key}"]`)?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }) }));
  const has = (k: Kind) => waiting.filter((r) => waitsOf(r, k) > 0);
  const inbox = waiting.find((r) => r.key === INBOX_BOT);
  return (
    <div ref={body}>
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
          {inbox && <InboxFirst r={inbox} />}
          {has('asks').map((r) => <Asks key={r.key} r={r} kind="asks" />)}
          {has('draft').map((r) => <Asks key={r.key} r={r} kind="draft" />)}
          {has('approve').map((r) => <Approve key={r.key} r={r} />)}
          {has('unfixed').map((r) => <Unfixed key={r.key} r={r} />)}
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

  /** What an external Bot has that can wait. */
  function newsOf(r: BotRow, picks: TrendSummaryOut | undefined): { text: string; sub: string } {
    if (r.group !== 'external' || !r.row) return { text: '', sub: '' };
    if (r.key === 'signals') return { text: r.row.fresh > 0 ? picks?.points[0]?.title ?? '' : '', sub: r.line };
    if (isPublisher(r.key)) {
      // only what the person can do something with; that today's is out is said on its row
      const p = r.row.status_params ?? {};
      const note = published.data && mainOf(published.data, null);
      if (p.ready || p.uploading) {
        const what = p.uploading ? t('ui.Bots.publish_uploading') : t('ui.Publish.head_ready', { count: Number(p.ready) });
        return note && 'note' in note ? { text: note.note.title, sub: what } : { text: what, sub: '' };
      }
      return { text: p.comments ? t('ui.Bots.publish_comments', { count: Number(p.comments) }) : '', sub: '' };
    }
    const { post = 0, answer = 0 } = r.row.waits;
    return post ? { text: waitsLong({ ...r.row, waits: { post } }, t), sub: answer ? waitsLong({ ...r.row, waits: { answer } }, t) : '' }
      : { text: waitsLong({ ...r.row, waits: { answer } }, t), sub: '' };
  }
}

/** One section of a kind: its heading leads to the Bot; `more` is what is not listed. */
function Part({ r, kind, more = 0, plain, beside, children }: { r: BotRow; kind: Kind; more?: number; plain?: boolean; /** next to a part of the same Bot, which leads there */ beside?: boolean; children: ReactNode }) {
  const { t } = useTranslation();
  const { go } = useBots();
  const { hue, icon } = LOOK[kind];
  return (
    <section className="bt-part" data-kind={kind} data-testid={`bots-part-${kind}-${r.key}`}>
      <Section title={t(`ui.Bots.sec_${kind}`)} icon={icon} hue={hue}>
        {!beside && <Go onClick={() => go(r.key)} data-testid={`bots-part-go-${kind}-${r.key}`}>{t('ui.Bots.goTo', { name: r.name })}</Go>}
      </Section>
      {plain ? children : (
        <div className="lk-card">
          <div className="lk-rows">{children}</div>
          {more > 0 && <div className="bt-more"><Go onClick={() => go(r.key)}>{t('ui.Bots.moreN', { count: more })}</Go></div>}
        </div>
      )}
    </section>
  );
}

/** No row for a number above: they are being read, could not be, or went meanwhile. For the
 *  last the numbers are read again, once. */
function NoRows({ q }: { q: { isPending: boolean; isError: boolean } }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const went = !q.isPending && !q.isError;
  useEffect(() => { if (went) void qc.invalidateQueries({ queryKey: overlayQuery.botsRoster().queryKey }); }, [went, qc]);
  return <p className="bt-note px-3 py-2" role="status" data-testid="bots-part-unread">{t(q.isError ? 'ui.Bots.partUnread' : went ? 'ui.Bots.partWent' : 'ui.Bots.partReading')}</p>;
}

function InboxFirst({ r }: { r: BotRow }) {
  const { t, i18n } = useTranslation();
  const { go } = useBots();
  const { reply, aware, replies, week } = useInboxItems();
  const [first, ...others] = replies;
  const waits = waitsOf(r, 'reply') > 0;
  const dues = waitsOf(r, 'due') > 0;
  return (
    <div className="bt-two" data-even>
      {waits && (
        <Part r={r} kind="reply" plain>
          {!first ? <div className="lk-card"><NoRows q={reply} /></div> : (
            <>
              <First key={first.id} item={first} />
              {others.length > 0 && (
                <div className="lk-card mt-2.5">
                  <div className="lk-rows">
                    {others.slice(0, ROWS - 1).map((x) => (
                      <button key={x.id} type="button" className="lk-row text-left" onClick={() => go(r.key, { zone: 'reply', id: x.id })} data-testid="bots-card-thing">
                        <Face name={x.author} small />
                        <span className="lk-say"><span className="lk-cut2">{x.ask || x.excerpt}</span><small className="lk-cut">{x.author}</small></span><Chevron />
                      </button>
                    ))}
                  </div>
                  {others.length > ROWS - 1 && <div className="bt-more"><Go onClick={() => go(r.key)}>{t('ui.Bots.moreN', { count: others.length - ROWS + 1 })}</Go></div>}
                </div>
              )}
            </>
          )}
        </Part>
      )}
      {dues && (
        <Part r={r} kind="due" beside={waits} more={week.length - ROWS}>
          {!week.length && <NoRows q={aware} />}
          {week.slice(0, ROWS).map(({ item }) => (
            <button key={item.id} type="button" className="lk-row text-left" onClick={() => go(r.key, { zone: 'week', id: item.id })} data-testid="bots-card-thing">
              <DateTile {...dueTile(item, i18n.language, t)} />
              <span className="lk-say"><span className="lk-cut2">{item.ask || item.excerpt}</span><small className="lk-cut">{item.author}</small></span><Chevron />
            </button>
          ))}
        </Part>
      )}
    </div>
  );
}

/** Who has waited for an answer, with the whole draft. It is changed and sent in the Inbox, or
 *  worked out in a chat first. */
function First({ item }: { item: ItemOut }) {
  const { t } = useTranslation();
  const { go, putAway } = useBots();
  const { text, making } = useDraft(item);
  const discuss = useDiscuss(item);
  const open = () => go(INBOX_BOT, { zone: 'reply', id: item.id });
  return (
    <article className="lk-focus" data-hue={0} data-testid="bots-first" data-item-id={item.id}>
      <div className="bt-from">
        <Face name={item.author} badge={channelIcon(item.source_kind)} />
        <div className="min-w-0">
          <b className="truncate">{item.author}</b>
          <span className="bt-from-meta">{[item.author_role, item.where || item.channel_label, relTime(item.received_at, t), checkedText(item, t)].filter(Boolean).join(' · ')}</span>
        </div>
      </div>
      <h3 className="bt-ask bt-ask-cut">{item.ask || item.excerpt}</h3>
      <div className="bt-paper" data-testid="bots-first-draft">
        <div className="bt-paper-head"><Icon n="edit_note" />{t(text.trim() ? 'ui.Bots.hasDraft' : 'ui.Bots.draft')}</div>
        <p>{text.trim() ? text : t(making ? 'ui.InboxOverlay.reply.drafting' : 'ui.Bots.noDraft')}</p>
      </div>
      <div className="lk-acts mt-3.5">
        <Act main icon="rate_review" onClick={open} data-testid="bots-first-open">{t(text.trim() ? 'ui.Bots.readDraft' : 'ui.Bots.openIt')}</Act>
        <Act icon="forum" onClick={discuss} data-testid="bots-first-discuss">{t('ui.Bots.discuss')}</Act>
        <Act icon="check" title={t('ui.Bots.doneElsewhere')} data-testid="bots-first-done"
          // the next one stands here at once: the second click of a double click is not for it
          onClick={(e) => e.detail < 2 && putAway({ ids: [item.id], write: (asOf) => inboxService.action(item.id, 'dismiss', undefined, asOf), said: t('ui.Bots.done'), counted: { bot: INBOX_BOT, kind: 'reply' } })}>
          {t('ui.Bots.done')}</Act>
      </div>
    </article>
  );
}

function Approve({ r }: { r: BotRow }) {
  const { t } = useTranslation();
  const { notify } = useBots();
  const { q, groups } = useReviewGroups(r.key, r.row?.last_wake_at);
  const open = (url: string) => {
    const to = webUrl(url);
    const failed = () => notify(t('ui.BotsReview.openFailed', { url }));
    if (to) openExternal(to).catch(failed); else failed();
  };
  return (
    <Part r={r} kind="approve" more={groups.approve.length - ROWS}>
      {!groups.approve.length && <NoRows q={q} />}
      {groups.approve.slice(0, ROWS).map((x) => (
        <div key={changeId(x)} className="lk-row" data-testid="bots-approve">
          <Face name={x.author || x.change} small />
          <span className="lk-say"><b className="lk-cut font-semibold">{titleOf(x)}</b><small className="lk-cut">{[x.author, x.change, readText(x, t), x.what !== titleOf(x) && x.what].filter(Boolean).join(' · ')}</small></span>
          <Act small out onClick={() => open(x.url)}>{t('ui.BotReviewTable.goApprove')}</Act>
        </div>
      ))}
    </Part>
  );
}

function Unfixed({ r }: { r: BotRow }) {
  const { t } = useTranslation();
  const { go } = useBots();
  const { q, groups } = useReviewGroups(r.key, r.row?.last_wake_at);
  return (
    <Part r={r} kind="unfixed" more={groups.merged.length - ROWS}>
      {!groups.merged.length && <NoRows q={q} />}
      {groups.merged.slice(0, ROWS).map((u) => (
        <button key={unfixedId(u)} type="button" className="lk-row text-left" onClick={() => go(r.key, { zone: 'merged', id: unfixedId(u) })} data-testid="bots-card-thing">
          <span className="lk-bar" data-hue="error" />
          <span className="lk-say"><span className="lk-cut2">{u.f.title || u.f.ref}</span><small className="lk-cut2">{unfixedLine(u, t)}</small></span><Chevron />
        </button>
      ))}
    </Part>
  );
}

/** What a Bot asks about itself, or a Bot built and not enabled yet. */
function Asks({ r, kind }: { r: BotRow; kind: 'asks' | 'draft' }) {
  const { t } = useTranslation();
  const { go, gone } = useBots();
  const q = useQuery({ ...overlayQuery.botDetail(r.key), enabled: kind === 'asks' });
  const things = kind === 'draft' ? [{ id: r.key, zone: '', text: r.row?.keeps || t('ui.Bots.long_draft') }]
    : [...(q.data ? asksOf(q.data, gone) : []).map((e) => ({ id: e.escalation, zone: 'ask', text: e.summary })),
      ...(q.data ? proposalsOf(q.data, gone) : []).map((p) => ({ id: p.id, zone: 'ask', text: t('ui.Bots.wantsNewWay') }))];
  if (kind === 'asks' && (r.row?.waits.records ?? 0) > 0) things.push({ id: r.key, zone: '', text: t('ui.Bots.recordsChanged') });
  return (
    <Part r={r} kind={kind} more={things.length - ROWS}>
      {!things.length && <NoRows q={q} />}
      {things.slice(0, ROWS).map((x) => (
        <button key={x.id} type="button" className="lk-row text-left" onClick={() => go(r.key, x.zone ? { zone: x.zone, id: x.id } : undefined)} data-testid="bots-card-thing">
          <Mark icon={r.icon} hue={r.hue} small tone={r.tone} label={r.toneLabel} />
          <span className="lk-say"><span className="lk-cut2">{x.text}</span><small className="lk-cut">{r.name}</small></span><Chevron />
        </button>
      ))}
    </Part>
  );
}
