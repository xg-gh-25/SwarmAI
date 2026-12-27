/**
 * InboxPage — the person's work messages: who waits for an answer, one of them large with the
 * draft ready to send, and beside it what must be done within the week, by day. The rest is
 * counted at the end and listed only once asked for: to do later, past its date, promised or
 * waited for, only to know. Messages of GitHub and the feeds are other Bots'
 * (docs/design/2026-12-27-bots-redesign.md).
 *
 * Replies keep the server's order (newest first); J / K or a click makes another one large.
 * What is open stays open when a new message comes. "Done" on a reply is "handled elsewhere"
 * (dismiss). Every way of putting something away has a way back for a few seconds.
 *
 * Data: /inbox/items per lane, read for this Bot alone. The page never waits on the Bots
 * list: the Inbox Bot's own questions and open loops are added when its page is read.
 */
import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../layout/OverlayState';
import { inboxService, type ItemOut, type SnoozeUntil } from '../../services/inbox';
import type { BotDetail } from '../../services/bots';
import { MenuButton, channelIcon, clockTime, relTime } from '../inbox/parts';
import { inboxChatPrompt } from '../inbox/chatPrompt';
import { dueLabel, dueWithin, type Due } from './agenda';
import { ArriveButton, Calm, Initial, LineRow, OpenLink, PageHead, Quote, Rest, UnsentLine, useArrive, useBots, type RestGroup } from './kit';
import { DraftBox, SendButton, sameSender, useItemKeys, useReply } from './reply';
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
  const { t, i18n } = useTranslation();
  const { picked, pick, hold, passOn, putAway, toChat, gone } = useBots();
  const { reply, aware, replies, others, week } = useInboxItems();
  const trend = useQuery(overlayQuery.inboxItems('trend', 'inbox'));
  const counts = useQuery(overlayQuery.inboxCounts('inbox'));
  const sources = useQuery(overlayQuery.inboxSources());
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
          <button type="button" className="btn-md btn-primary" onClick={onConnect} data-testid="inbox-add-channels">{t('ui.InboxOverlay.reply.noChannelsAction')}</button>
        </div>
      </Calm>
    );
  }

  const row = (zone: string, x: ItemOut, ids: string[], when: string, isLate = false) => (
    <LineRow key={x.id} zone={zone} id={x.id} who={x.author} what={x.ask || x.excerpt} when={when} late={isLate}>
      <Quote text={x.excerpt} small />
      <div className="bt-acts">
        <button type="button" className="btn-md btn-secondary" onClick={() => seen(ids, t('ui.Bots.done'))} data-testid="inbox-row-done">
          {x.needs_action ? t('ui.Bots.done') : t('ui.Bots.seen')}</button>
        <OpenLink url={x.url} label={t('ui.InboxOverlay.reply.openOriginal')} />
        <button type="button" className="btn-md btn-ghost" onClick={() => toChat(inboxChatPrompt(x))}>{t('ui.InboxOverlay.toChat')}</button>
      </div>
    </LineRow>
  );
  const dueGroup = (key: 'later' | 'late', label: string): RestGroup => {
    const list: Due[] = dueWithin(others, key);
    return { key, label, count: list.length, body: () => list.map((d) => row('inbox-later', d.item, d.ids,
      d.item.due ? t('ui.InboxOverlay.aware.due', { date: dueLabelShort(d.item.due) }) : relTime(d.item.received_at, t), key === 'late')) };
  };
  const know = [...others.filter((x) => !x.when), ...(trend.data ?? []).filter((x) => !gone.has(x.id))];
  const kept = bot ? loopsOf(bot, gone).length + trackedOf(bot, gone).length : 0;
  const groups: RestGroup[] = [
    dueGroup('later', t('ui.Bots.restLater')),
    dueGroup('late', t('ui.Bots.restLate')),
    { key: 'loops', label: t('ui.Bots.restLoops'), count: kept, body: () => bot && (
      <div className="flex flex-col gap-4">
        <Loops bot={bot} />
        <Tracked bot={bot} />
      </div>
    ) },
    { key: 'know', label: t('ui.Bots.restKnow'), count: know.length, body: () => know.map((x) => row('inbox-later', x, [x.id], relTime(x.received_at, t))),
      bulk: { label: t('ui.Bots.allSeen'), run: () => seen(know.map((x) => x.id), t('ui.Bots.seenMany', { count: know.length })) } },
  ];
  const channels = [...new Set(mine.map((s) => s.channel_label))].join(t('ui.Bots.listSep'));
  const at = clockTime(counts.data?.updated_at);

  return (
    <>
      <PageHead title={replies.length ? t('ui.Bots.long_reply', { count: replies.length })
        : week.length ? t('ui.Bots.long_due', { count: week.length }) : t('ui.Bots.nobodyWaits')}
        sub={[channels, at && t('ui.InboxOverlay.updatedAt', { time: at })].filter(Boolean).join(' · ')} />
      <UnsentLine count={counts.data?.sends_need_you} />
      {bot && <Decisions bot={bot} />}
      <div className="bt-two">
        {(current || !week.length) && <div className="min-w-0" data-testid="inbox-replies">
          {current ? (
            <Hero key={current.id} item={current} sendRef={sendRef} onDone={() => done(current)}
              onLater={(s) => later(current, s)}
              onKnow={() => leave(current, (asOf) => inboxService.action(current.id, 'to_aware', undefined, asOf), t('ui.InboxOverlay.reply.movedToAware'))}
              onMute={() => leave(current, (asOf) => inboxService.action(current.id, 'mute_sender', undefined, asOf),
                t('ui.InboxOverlay.reply.muted', { who: current.author }), sameSender(replies, current))}
              onSent={() => passOn('reply', current.id, after(current))} />
          ) : <Calm title={t('ui.InboxOverlay.reply.emptyTitle')} />}
          {replies.filter((x) => x !== current).map((x) => (
            <button key={x.id} type="button" className="bt-peek text-left" onClick={() => pick('reply', x.id)} data-testid="inbox-item" data-item-id={x.id}>
              <Initial name={x.author} />
              <span className="bt-peek-text">
                <span><b>{x.author}</b><span>{x.channel_label} · {relTime(x.received_at, t)}</span></span>
                <span className="bt-peek-ask">{x.ask || x.excerpt}</span>
              </span>
              <span className="material-symbols-outlined icon-md" aria-hidden>expand_more</span>
            </button>
          ))}
        </div>}
        {week.length > 0 && (
          <aside className="bt-side" aria-label={t('ui.Bots.thisWeek')} data-testid="inbox-week">
            {replies.length > 0 && <h4 className="bt-zone">{t('ui.Bots.thisWeek')}</h4>}
            {week.map((d, i) => {
              const day = dueLabel(d.item, i18n.language, t);
              const same = i > 0 && week[i - 1].item.due === d.item.due && !week[i - 1].item.due_passed === !d.item.due_passed;
              const isOpen = picked.week === d.item.id;
              return (
                <div key={d.item.id} className="bt-day" data-soon={day.soon || undefined} data-testid="inbox-due" data-item-id={d.item.id}>
                  <div className="bt-day-date">{!same && <><b>{day.big}</b><span>{day.small}</span></>}</div>
                  <div className="min-w-0">
                    <ArriveButton id={d.item.id} className="bt-link-row text-left" aria-expanded={isOpen} onClick={() => pick('week', isOpen ? null : d.item.id)}>
                      <span className="bt-link-text">{d.item.ask || d.item.excerpt}</span>
                      <small>{[d.item.author, d.ids.length > 1 && t('ui.Bots.merged', { count: d.ids.length })].filter(Boolean).join(' · ')}</small>
                    </ArriveButton>
                    {isOpen && (
                      <>
                        <Quote text={d.item.excerpt} cut={84} small />
                        <div className="bt-acts">
                          <button type="button" className="btn-md btn-secondary" onClick={() => seen(d.ids, t('ui.Bots.done'), true)} data-testid="inbox-due-done">{t('ui.Bots.done')}</button>
                          <OpenLink url={d.item.url} label={t('ui.InboxOverlay.reply.openOriginal')} />
                          <button type="button" className="btn-md btn-ghost" onClick={() => toChat(inboxChatPrompt(d.item))}>{t('ui.InboxOverlay.toChat')}</button>
                        </div>
                      </>
                    )}
                  </div>
                </div>
              );
            })}
          </aside>
        )}
      </div>
      {aware.isError && !aware.data && <OverlayError compact message={t('ui.InboxOverlay.loadError')} onRetry={() => { void aware.refetch(); }} />}
      <Rest zone="inbox-rest" groups={groups} />
    </>
  );
}

const dueLabelShort = (due: string) => { const [, m, d] = due.split('-').map(Number); return `${m}/${d}`; };

function Hero({ item, sendRef, onDone, onLater, onKnow, onMute, onSent }: {
  item: ItemOut; sendRef: React.MutableRefObject<() => void>;
  onDone: () => void; onLater: (s: (typeof SNOOZE)[number]) => void; onKnow: () => void; onMute: () => void;
  onSent: () => void;
}) {
  const { t } = useTranslation();
  const { toChat } = useBots();
  const reply = useReply(item, t('ui.Bots.sent', { who: item.author }), onSent);
  sendRef.current = reply.send;     // asked for only while an item is open (useItemKeys)
  const title = useArrive<HTMLHeadingElement>(item.id);
  const via = item.source_kind === 'mail' ? t('ui.Bots.sendMail') : t('ui.Bots.sendTo', { channel: item.channel_label });
  return (
    <article className="bt-hero" data-testid="inbox-detail" data-item-id={item.id} data-large aria-label={item.author}>
      <div className="bt-from">
        <Initial name={item.author} />
        <div className="min-w-0">
          <b className="truncate" title={item.author}>{item.author}</b>
          <span className="bt-from-meta">{[item.author_role, item.where || item.channel_label, relTime(item.received_at, t),
            item.thread_count > 1 && t('ui.InboxOverlay.threadMore', { count: item.thread_count - 1 })].filter(Boolean).join(' · ')}</span>
        </div>
        <span className="bt-gap" />
        <span className="material-symbols-outlined icon-md text-[var(--color-text-dim)]" aria-hidden>{channelIcon(item.source_kind)}</span>
      </div>
      <h3 ref={title} tabIndex={-1} data-testid="inbox-ask">{item.ask || item.excerpt}</h3>
      <Quote text={item.excerpt} cut={96} testid="inbox-original" />
      <DraftBox reply={reply} title={t('ui.Bots.draft')} />
      <div className="bt-acts">
        <SendButton reply={reply} label={via} />
        <button type="button" className="btn-md btn-secondary" onClick={onDone} title={t('ui.Bots.doneHint')} data-testid="inbox-done">{t('ui.Bots.done')}</button>
        <span className="bt-gap" />
        <OpenLink url={item.url} label={t('ui.InboxOverlay.reply.openOriginal')} testid="inbox-open-original" />
        <button type="button" className="btn-md btn-ghost" onClick={() => toChat(inboxChatPrompt(item))} data-testid="inbox-to-chat">{t('ui.Bots.askFirst')}</button>
        <MenuButton label={t('ui.Bots.more')} testid="inbox-more" items={[
          ...SNOOZE.map((s) => ({ key: s.until, testid: `inbox-later-${s.until}`, onSelect: () => onLater(s),
            label: t(s.option) })),
          { key: 'redraft', testid: 'inbox-redraft', onSelect: reply.redraft,
            label: reply.redrafting ? t('ui.InboxOverlay.reply.redrafting') : t('ui.InboxOverlay.reply.redraft') },
          { key: 'know', testid: 'inbox-to-aware', onSelect: onKnow, label: t('ui.Bots.onlyKnow') },
          ...(item.author_id ? [{ key: 'mute', testid: 'inbox-mute', onSelect: onMute, label: t('ui.InboxOverlay.reply.dismissMute') }] : []),
        ]} />
      </div>
    </article>
  );
}

