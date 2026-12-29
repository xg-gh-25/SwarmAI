/**
 * InboxPage — the person's work messages: who waits for an answer, one of them large with the
 * draft ready to send, and beside it what must be done within the week, by day; then what the
 * groups the person is in said lately (./followed). The rest is counted at the end and listed
 * only once asked for: to do later, past its date, promised or waited for, only to know, and
 * what the person already answered outside the app. Messages of GitHub and the feeds are other Bots'
 * (docs/design/2026-12-27-bots-redesign.md).
 *
 * Replies keep the server's order (newest first); J / K or a click makes another one large.
 * What is open stays open when a new message comes. "Done" on a reply is "handled elsewhere"
 * (dismiss). Every way of putting something away has a way back for a few seconds.
 *
 * What the Bot is about to answer by itself stands on top with its countdown (./AutoReply); what
 * it answered, or would have in the trial, is counted at the end.
 *
 * Data: /inbox/items per lane, read for this Bot alone. The page never waits on the Bots
 * list: the Inbox Bot's own questions and open loops are added when its page is read. Nor does
 * it wait for a source: who a reply reaches is shown as the draft knows it (./reply). The quiet
 * lists come without the messages' text, which is read when one is opened (`Said`).
 */
import { useEffect, useRef, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../layout/OverlayState';
import { inboxService, type ItemOut, type SnoozeUntil } from '../../services/inbox';
import type { BotDetail } from '../../services/bots';
import { MenuButton, channelIcon, clockTime, relTime } from '../inbox/parts';
import { inboxChatPrompt } from '../inbox/chatPrompt';
import { Act, Chevron, type Hue, DateTile, Face, Open, Section } from '../look';
import { dueTile, dueWithin, type Due } from './agenda';
import { Calm, LineRow, OpenLink, PageHead, Quote, Rest, UnsentLine, useArrive, useBots, type RestGroup } from './kit';
import { AnsweredRow, GroupsLately, checkedText } from './followed';
import { AutoWaiting, HeldNote, autoGroups, useAuto } from './AutoReply';
import { DraftBox, SendButton, sameSender, useItemKeys, useReply, useDiscuss } from './reply';
import { Decisions, Loops, Tracked, loopsOf, trackedOf } from './decisions';

const SNOOZE: Array<{ until: SnoozeUntil; option: string; when: string }> = [
  { until: '3h', option: 'ui.InboxOverlay.reply.laterOption.in3h', when: 'ui.InboxOverlay.reply.laterWhen.in3h' },
  { until: 'tomorrow', option: 'ui.InboxOverlay.reply.laterOption.tomorrow', when: 'ui.InboxOverlay.reply.laterWhen.tomorrow' },
  { until: 'next_week', option: 'ui.InboxOverlay.reply.laterOption.nextWeek', when: 'ui.InboxOverlay.reply.laterWhen.nextWeek' }];

/** The rows this page puts first, for the overview's card too. */
export function useInboxItems() {
  const { gone } = useBots();
  const reply = useQuery(overlayQuery.inboxItems('reply', 'inbox'));
  const aware = useQuery(overlayQuery.inboxItems('aware', 'inbox'));
  const kept = (rows: ItemOut[] | undefined) => (rows ?? []).filter((x) => !gone.has(x.id));
  const replies = kept(reply.data);
  const others = kept(aware.data);
  return { reply, aware, replies, others, week: dueWithin(others, 'week') };
}

export function InboxPage({ bot, onConnect }: { bot?: BotDetail; onConnect: () => void }) {
  const { t } = useTranslation();
  const { picked, pick, hold, passOn, putAway, gone } = useBots();
  const { reply, aware, replies, others, week } = useInboxItems();
  const trend = useQuery(overlayQuery.inboxItems('trend', 'inbox'));
  const groups = useQuery(overlayQuery.inboxGroups('inbox'));
  const answered = useQuery(overlayQuery.inboxAnswered('inbox'));
  const counts = useQuery(overlayQuery.inboxCounts('inbox'));
  const sources = useQuery(overlayQuery.inboxSources());
  const auto = useAuto();
  const sendRef = useRef<() => void>(() => undefined);

  const current = replies.find((x) => x.id === picked.reply) ?? replies[0] ?? null;
  useEffect(() => { if (current) hold('reply', current.id); }, [current, hold]);
  /** The row that comes next, so a reply put away opens the one after it, not the first. */
  const after = (x: ItemOut) => {
    const i = replies.indexOf(x);
    return (replies[i + 1] ?? replies[i - 1])?.id ?? null;
  };
  const leave = (x: ItemOut, write: (asOf: string) => Promise<unknown>, said: string, also: string[] = []) => {
    passOn('reply', x.id, after(x));
    putAway({ ids: [x.id, ...also], write, said, at: { zone: 'reply', id: x.id }, counted: { bot: 'inbox', kind: 'reply', n: 1 + also.length } });
  };
  const done = (x: ItemOut) => leave(x, (asOf) => inboxService.action(x.id, 'dismiss', undefined, asOf), t('ui.Bots.done'));
  const later = (x: ItemOut, { until, when }: (typeof SNOOZE)[number]) => leave(x, (asOf) => inboxService.action(x.id, 'later', until, asOf),
    t('ui.InboxOverlay.reply.snoozedUntil', { when: t(when) }));
  const seen = (ids: string[], said: string, dueNow = false) => putAway({ ids, write: (asOf) => inboxService.actMany(ids, 'done', asOf), said,
    counted: dueNow ? { bot: 'inbox', kind: 'due' } : undefined });

  useItemKeys({ ids: replies.map((x) => x.id), current: current?.id ?? null, onPick: (id) => pick('reply', id),
    onDone: () => current && done(current), onLater: () => current && later(current, SNOOZE[0]), onSend: () => sendRef.current() });

  if (reply.isPending) return <OverlayLoading testid="inbox-reply-loading" />;
  if (reply.isError && !reply.data) {
    return <OverlayError testid="inbox-load-error" retryTestid="inbox-load-retry" message={t('ui.InboxOverlay.loadError')} onRetry={() => { void reply.refetch(); }} />;
  }
  const mine = (sources.data ?? []).filter((s) => s.bot === 'inbox' && s.enabled);
  if (sources.isSuccess && !mine.length && !replies.length && !others.length) {
    return (
      <Calm icon="add_link" title={t('ui.InboxOverlay.reply.noChannelsTitle')} sub={t('ui.Bots.noChannelsBody')}>
        <div className="bt-acts justify-center">
          <Act main icon="add_link" onClick={onConnect} data-testid="inbox-add-channels">{t('ui.InboxOverlay.reply.noChannelsAction')}</Act>
        </div>
      </Calm>
    );
  }

  const row = (zone: string, x: ItemOut, ids: string[], when: string, isLate = false) => (
    <LineRow key={x.id} zone={zone} id={x.id} who={x.author} what={x.ask} when={when} late={isLate}>
      <Said item={x} done={(
        <Act small icon="check" onClick={() => seen(ids, t('ui.Bots.done'))} data-testid="inbox-row-done">
          {x.needs_action ? t('ui.Bots.done') : t('ui.Bots.seen')}</Act>
      )} />
    </LineRow>
  );
  const dueGroup = (key: 'later' | 'late', label: string, icon: string, hue: Hue): RestGroup => {
    const list: Due[] = dueWithin(others, key);
    return { key, label, icon, hue, count: list.length, body: () => list.map((d) => row('inbox-later', d.item, d.ids,
      d.item.due ? t('ui.InboxOverlay.aware.due', { date: dueLabelShort(d.item.due) }) : relTime(d.item.received_at, t), key === 'late')) };
  };
  const know = [...others.filter((x) => !x.when), ...(trend.data ?? []).filter((x) => !gone.has(x.id))];
  const kept = bot ? loopsOf(bot, gone).length + trackedOf(bot, gone).length : 0;
  const already = answered.data ?? [];
  const rest: RestGroup[] = [
    ...autoGroups(auto.data, t),
    dueGroup('later', t('ui.Bots.restLater'), 'pending_actions', 0),
    dueGroup('late', t('ui.Bots.restLate'), 'event_busy', 'error'),
    { key: 'loops', icon: 'handshake', label: t('ui.Bots.restLoops'), count: kept, body: () => bot && (
      <div className="flex flex-col gap-4">
        <Loops bot={bot} />
        <Tracked bot={bot} />
      </div>
    ) },
    { key: 'know', icon: 'visibility', label: t('ui.Bots.restKnow'), count: know.length, body: () => know.map((x) => row('inbox-later', x, [x.id], relTime(x.received_at, t))),
      bulk: { label: t('ui.Bots.allSeen'), run: () => seen(know.map((x) => x.id), t('ui.Bots.seenMany', { count: know.length })) } },
    { key: 'answered', icon: 'mark_chat_read', label: t('ui.Bots.restAnswered'), count: already.length,
      body: () => already.map((x) => <AnsweredRow key={x.id} zone="inbox-later" item={x} />) },
  ];
  const channels = [...new Set(mine.map((s) => s.channel_label))].join(t('ui.Bots.listSep'));
  const at = clockTime(counts.data?.updated_at);

  return (
    <>
      <PageHead title={replies.length ? t('ui.Bots.long_reply', { count: replies.length })
        : week.length ? t('ui.Bots.long_due', { count: week.length }) : t('ui.Bots.nobodyWaits')}
        sub={[channels, at && t('ui.InboxOverlay.updatedAt', { time: at })].filter(Boolean).join(' · ')} />
      <UnsentLine count={counts.data?.sends_need_you} />
      <AutoWaiting replies={auto.data?.waiting ?? []} />
      {bot && <Decisions bot={bot} />}
      <div className="bt-two" data-even>
        {(current || !week.length) && <div className="min-w-0" data-testid="inbox-replies">
          {current ? (
            <Hero key={current.id} item={current} byItself={!!auto.data && auto.data.settings.mode !== 'off'} sendRef={sendRef} onDone={() => done(current)}
              onLater={(s) => later(current, s)}
              onKnow={() => leave(current, (asOf) => inboxService.action(current.id, 'to_aware', undefined, asOf), t('ui.InboxOverlay.reply.movedToAware'))}
              onMute={() => leave(current, (asOf) => inboxService.action(current.id, 'mute_sender', undefined, asOf),
                t('ui.InboxOverlay.reply.muted', { who: current.account_name || current.author }), sameSender(replies, current))}
              onSent={() => passOn('reply', current.id, after(current))} />
          ) : <Calm title={t('ui.InboxOverlay.reply.emptyTitle')} />}
          {replies.length > 1 && (
            <div className="lk-card mt-3">
              <div className="lk-rows">
                {replies.filter((x) => x !== current).map((x) => (
                  <button key={x.id} type="button" className="lk-row text-left" onClick={() => pick('reply', x.id)} data-testid="inbox-item" data-item-id={x.id}>
                    <Face name={x.author} badge={channelIcon(x.source_kind)} />
                    <span className="lk-say">
                      <span className="lk-cut"><b className="font-semibold">{x.author}</b><small className="ml-2">{[x.channel_label, relTime(x.received_at, t), checkedText(x, t)].join(' · ')}</small></span>
                      <span className="lk-cut2 text-[var(--color-text-secondary)]">{x.ask || x.excerpt}</span>
                    </span>
                    <Chevron />
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>}
        {week.length > 0 && (
          <aside className="min-w-0" aria-label={t('ui.Bots.thisWeek')} data-testid="inbox-week">
            <Section title={t('ui.Bots.thisWeek')} icon="event" hue="soon" count={week.length} />
            <div className="lk-card">
              <div className="lk-rows">
                {week.map((d) => <DueRow key={d.item.id} due={d} onDone={() => seen(d.ids, t('ui.Bots.done'), true)} />)}
              </div>
            </div>
          </aside>
        )}
      </div>
      {aware.isError && !aware.data && <OverlayError compact message={t('ui.InboxOverlay.loadError')} onRetry={() => { void aware.refetch(); }} />}
      <GroupsLately groups={(groups.data ?? []).filter((g) => !gone.has(g.id))} onSeen={(g) => seen([g.id], t('ui.Bots.seen'))} />
      <Rest zone="inbox-rest" groups={rest} />
    </>
  );
}

/** What an item of a quiet list says, once it is opened (the list was read without it), and
 *  what to do with it. */
function Said({ item, cut, done }: { item: ItemOut; cut?: number; done: ReactNode }) {
  const { t } = useTranslation();
  const { toChat } = useBots();
  const q = useQuery(overlayQuery.inboxItem(item.id));
  const whole = q.data ?? item;
  const has = !!q.data || !!whole.excerpt;      // read once, or the list had it (an older backend)
  return (
    <>
      {has ? <Quote text={whole.excerpt} cut={cut} small />
        : q.isPending ? <p className="bt-note" role="status">{t('ui.OverlayHost.loading')}</p>
          : <OverlayError compact message={t('ui.InboxOverlay.loadError')} onRetry={() => { void q.refetch(); }} />}
      {q.data && <p className="bt-note">{checkedText(q.data, t)}</p>}
      <div className="bt-acts">
        {done}
        <OpenLink small url={whole.url} label={t('ui.InboxOverlay.reply.openOriginal')} />
        <Act small icon="forum" disabled={!has} onClick={() => toChat(inboxChatPrompt(whole))}>{t('ui.InboxOverlay.toChat')}</Act>
      </div>
    </>
  );
}

/** One thing due within the week: its day, and in place what the message says. */
function DueRow({ due: { item, ids }, onDone }: { due: Due; onDone: () => void }) {
  const { t, i18n } = useTranslation();
  const { picked, pick } = useBots();
  const at = useArrive<HTMLButtonElement>(item.id);
  const open = picked.week === item.id;
  return (
    <Open open={open} onToggle={() => pick('week', open ? null : item.id)} buttonRef={at} data-testid="inbox-due" data-item-id={item.id}
      row={<>
        <DateTile {...dueTile(item, i18n.language, t)} />
        <span className="lk-say">
          <span className={open ? undefined : 'lk-cut2'}>{item.ask || item.excerpt}</span>
          <small className="lk-cut">{[item.author, ids.length > 1 && t('ui.Bots.merged', { count: ids.length })].filter(Boolean).join(' · ')}</small>
        </span>
      </>}>
      <Said item={item} cut={84} done={<Act small icon="check" onClick={onDone} data-testid="inbox-due-done">{t('ui.Bots.done')}</Act>} />
    </Open>
  );
}

const dueLabelShort = (due: string) => { const [, m, d] = due.split('-').map(Number); return `${m}/${d}`; };

function Hero({ item, byItself, sendRef, onDone, onLater, onKnow, onMute, onSent }: {
  item: ItemOut; byItself: boolean; sendRef: React.MutableRefObject<() => void>;
  onDone: () => void; onLater: (s: (typeof SNOOZE)[number]) => void; onKnow: () => void; onMute: () => void;
  onSent: () => void;
}) {
  const { t } = useTranslation();
  const discuss = useDiscuss(item);
  const reply = useReply(item, t('ui.Bots.sent', { who: item.author }), onSent);
  sendRef.current = reply.send;     // asked for only while an item is open (useItemKeys)
  const title = useArrive<HTMLHeadingElement>(item.id);
  const via = item.source_kind === 'mail' ? t('ui.Bots.sendMail') : t('ui.Bots.sendTo', { channel: item.channel_label });
  return (
    <article className="lk-focus" data-hue={0} data-testid="inbox-detail" data-item-id={item.id} data-large aria-label={item.author}>
      <div className="bt-from">
        <Face name={item.author} badge={channelIcon(item.source_kind)} />
        <div className="min-w-0 flex-1">
          <b className="truncate" title={item.author}>{item.author}</b>
          <span className="bt-from-meta">{[item.author_role, item.where || item.channel_label, relTime(item.received_at, t),
            item.thread_count > 1 && t('ui.InboxOverlay.threadMore', { count: item.thread_count - 1 }), checkedText(item, t)].filter(Boolean).join(' · ')}</span>
        </div>
        <OpenLink small url={item.url} label={t('ui.InboxOverlay.reply.openOriginal')} testid="inbox-open-original" />
      </div>
      <h3 className="bt-ask" ref={title} tabIndex={-1} data-testid="inbox-ask">{item.ask || item.excerpt}</h3>
      <div className="bt-said"><Quote text={item.excerpt} cut={96} testid="inbox-original" /></div>
      {byItself && <HeldNote item={item} />}
      <DraftBox reply={reply} title={t('ui.Bots.draft')} />
      <div className="lk-acts lk-foot">
        <SendButton reply={reply} label={via} />
        <Act icon="check" onClick={onDone} title={t('ui.Bots.doneHint')} data-testid="inbox-done">{t('ui.Bots.done')}</Act>
        <span className="lk-gap" />
        <Act icon="forum" onClick={discuss} data-testid="inbox-to-chat">{t('ui.Bots.discuss')}</Act>
        <MenuButton label={t('ui.Bots.more')} testid="inbox-more" items={[
          ...SNOOZE.map((s) => ({ key: s.until, testid: `inbox-later-${s.until}`, onSelect: () => onLater(s),
            label: t(s.option) })),
          { key: 'know', testid: 'inbox-to-aware', onSelect: onKnow, label: t('ui.Bots.onlyKnow') },
          ...(item.author_id ? [{ key: 'mute', testid: 'inbox-mute', onSelect: onMute, label: t('ui.InboxOverlay.reply.dismissMute') }] : []),
        ]} />
      </div>
    </article>
  );
}
