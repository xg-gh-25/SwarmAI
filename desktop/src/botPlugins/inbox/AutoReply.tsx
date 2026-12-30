/**
 * AutoReply — what the Inbox Bot answers by itself, on the Inbox page
 * (docs/design/2026-12-28-inbox-auto-reply.md):
 *
 *   `AutoWaiting`   replies about to go out: the whole of each with its countdown, Stop and Send
 *                   now. At zero the program checks once more, so the card says so until the
 *                   list is read again
 *   `autoGroups`    what was answered for the person, and what the trial would have sent, as
 *                   lists at the end of the page: right or wrong, the sources, take back
 *   `HeldNote`      why an open reply was not answered by itself
 *
 * `useAuto` is the one read of it all; while automatic replies are on it is read again by itself.
 *
 * @exports useAuto, AutoWaiting, autoGroups, HeldNote, whyHeld
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { invalidateOverlay } from '../../components/layout/overlayQueries';
import { autoQuery } from './queries';
import { inboxAutoService, type AutoOut, type AutoReplyOut, type TakeBackOut } from './auto';
import type { ItemOut } from '../../services/inbox';
import { channelIcon, relTime } from '../../components/inbox/parts';
import { Act, Face, Section, Tag } from '../../components/look';
import { LineRow, OpenLink, Quote, reasonOf, useBots, type RestGroup } from '../../components/bots/kit';

export const useAuto = () => useQuery(autoQuery());

/** One thing asked of the backend at a time; its answer is the page's, its refusal is said. */
export function useAutoAct() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { notify } = useBots();
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const act = async <R,>(ask: () => Promise<R>, said?: (r: R) => string | undefined): Promise<R | null> => {
    if (inFlight.current) return null;
    inFlight.current = true;
    setBusy(true);
    try {
      const got = await ask();
      const line = said?.(got);
      if (line) notify(line);
      return got;
    } catch (e) {
      notify(`${t('ui.InboxOverlay.actionError')} ${reasonOf(e)}`.trim());
      return null;
    } finally {
      await invalidateOverlay(qc, 'messages');
      inFlight.current = false;
      setBusy(false);
    }
  };
  return { act, busy };
}

/** Said when a press here set the mode back: from On to Trial, whichever list it was in. */
function useSetBack() {
  const { t } = useTranslation();
  const was = useAuto().data?.settings.mode;
  return (now: AutoOut) => (was === 'on' && now.settings.mode === 'trial' ? t('ui.AutoReply.backToTrial') : undefined);
}

/** The reason in words. */
export function whyHeld(auto: { reason: string; params: Record<string, string | number> }, who: string, t: TFunction): string {
  const { reason, params } = auto;
  const height = Number(params.height ?? 0);
  const part = reason === 'chain' ? `chain_${height > 2 ? 'up' : height || 'up'}`
    : reason === 'subject' ? `subject_${params.subject}` : reason === 'asks' ? `asks_${params.asks}` : reason;
  return t(`ui.AutoReply.why_${part}`, { ...params, who, defaultValue: t('ui.AutoReply.why_other') });
}

export function HeldNote({ item }: { item: ItemOut }) {
  const { t } = useTranslation();
  const auto = item.auto;
  if (!auto?.reason || (auto.state !== 'held' && auto.state !== 'stopped')) return null;
  return <p className="bt-note" data-testid="inbox-auto-held">{t('ui.AutoReply.notByItself', { why: whyHeld(auto, item.account_name || item.author, t) })}</p>;
}

function useNow(every: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), every);
    return () => clearInterval(timer);
  }, [every]);
  return now;
}

const clock = (ms: number) => { const s = Math.max(0, Math.ceil(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };

export function AutoWaiting({ replies }: { replies: AutoReplyOut[] }) {
  const { t } = useTranslation();
  if (!replies.length) return null;
  return (
    <section className="bt-part bt-auto-part" data-testid="inbox-auto-waiting">
      <Section title={t('ui.AutoReply.aboutToGo')} icon="timer" hue="soon" count={replies.length} />
      <div className="flex flex-col gap-3">
        {replies.map((r) => <Waiting key={r.id} reply={r} />)}
      </div>
    </section>
  );
}

function Waiting({ reply: r }: { reply: AutoReplyOut }) {
  const { t } = useTranslation();
  const { act, busy } = useAutoAct();
  const left = Date.parse(r.due_at ?? '') - useNow(500);
  const going = r.state === 'sending' || !(left > 0);
  return (
    <article className="lk-card bt-auto" data-testid="inbox-auto-card" data-item-id={r.item_id} aria-label={r.author}>
      <div className="bt-from">
        <Face name={r.author} badge={channelIcon('slack')} />
        <div className="min-w-0 flex-1">
          <b className="truncate" title={r.author}>{r.author}</b>
          <span className="bt-from-meta">{[r.where, relTime(r.at, t)].filter(Boolean).join(' · ')}</span>
        </div>
        <Tag icon="timer" hue="soon" data-testid="inbox-auto-left" role="timer">
          {going ? t('ui.AutoReply.checkingAgain') : t('ui.AutoReply.goesIn', { time: clock(left) })}</Tag>
      </div>
      <div className="bt-said"><Quote text={r.message} cut={96} /></div>
      <Said reply={r} title={t('ui.AutoReply.willSay')} />
      <Sources reply={r} />
      <div className="bt-acts">
        <Act main icon="front_hand" disabled={busy || r.state === 'sending'} data-testid="inbox-auto-stop"
          onClick={() => { void act(() => inboxAutoService.stop(r.id), () => t('ui.AutoReply.stopped')); }}>{t('ui.AutoReply.stop')}</Act>
        <Act icon="send" disabled={busy || going} data-testid="inbox-auto-now"
          onClick={() => { void act(() => inboxAutoService.now(r.id)); }}>{t('ui.AutoReply.sendNow')}</Act>
        <OpenLink url={r.message_url} label={t('ui.InboxOverlay.reply.openOriginal')} />
      </div>
    </article>
  );
}

function Said({ reply: r, title }: { reply: AutoReplyOut; title: string }) {
  return (
    <div className="mt-3">
      <p className="bt-note">{title}</p>
      <div data-testid="inbox-auto-text"><Quote text={r.text} cut={200} /></div>
    </div>
  );
}

/** What it rests on, and who the writer was taken for. */
function Sources({ reply: r }: { reply: AutoReplyOut }) {
  const { t } = useTranslation();
  const { act, busy } = useAutoAct();
  const setBack = useSetBack();
  const [open, setOpen] = useState(false);
  const w = r.writer;
  const who = r.account_name || r.author;      // the colleague, whoever wrote it
  const byName = w?.why === 'marked' || w?.why === 'unmarked';      // decided by code: no later check asks
  const other = w && (w.corrected ?? w.who) === 'assistant' ? 'colleague' : 'assistant';
  return (
    <>
      {w && (
        <div className="bt-beside" data-testid="inbox-auto-writer">
          <span className="bt-note">{w.corrected ? t(`ui.AutoReply.corrected_${w.corrected}`, { name: w.name, who })
            : t(`ui.AutoReply.writer_${w.why}`, { name: w.name, who })}</span>
          <Act small icon="person_edit" disabled={busy} data-testid="inbox-auto-correct"
            onClick={() => { void act(() => inboxAutoService.writer(r.id, other), (now) => setBack(now) ?? t(byName ? 'ui.AutoReply.notedByName' : 'ui.AutoReply.noted', { name: w.name })); }}>
            {t(`ui.AutoReply.itWas_${other}`, { name: w.name, who })}</Act>
        </div>
      )}
      <div className="mt-2">
        <Act small icon={open ? 'expand_less' : 'expand_more'} aria-expanded={open} onClick={() => setOpen(!open)} data-testid="inbox-auto-sources">
          {t('ui.AutoReply.sources', { count: r.sources.length })}</Act>
        {open && (
          <ul className="mt-2 flex flex-col gap-2">
            {r.why && <li className="bt-note">{r.why}</li>}
            {r.sources.map((s, i) => (
              <li key={i} data-testid="inbox-auto-source">
                <div className="bt-beside">
                  <span className="bt-note">{t(`ui.AutoReply.from_${s.kind}`, { where: s.label || t('ui.AutoReply.thisChat') })}</span>
                  <OpenLink small url={s.url} label={t('ui.AutoReply.openSource')} />
                </div>
                <Quote text={s.text} cut={96} small />
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}

/** Its lists at the end of the page. */
export function autoGroups(auto: AutoOut | undefined, t: TFunction): RestGroup[] {
  if (!auto) return [];
  return [
    { key: 'auto-answered', icon: 'smart_toy', hue: 'good', label: t('ui.AutoReply.answeredForYou'), count: auto.answered.length,
      body: () => auto.answered.map((r) => <Row key={r.id} reply={r} />) },
    { key: 'auto-trial', icon: 'experiment', label: t('ui.AutoReply.wouldHave'), count: auto.trial.length,
      body: () => auto.trial.map((r) => <Row key={r.id} reply={r} />) }];
}

const TROUBLE = ['unknown', 'failed', 'taken_back', 'sending'];

function Row({ reply: r }: { reply: AutoReplyOut }) {
  const { t } = useTranslation();
  const { act, busy } = useAutoAct();
  const setBack = useSetBack();
  const [asked, setAsked] = useState<TakeBackOut | null>(null);
  const trial = r.state === 'would_send';
  const judge = (mark: 'right' | 'wrong') => {
    void act(() => inboxAutoService.mark(r.id, r.mark === mark ? null : mark), setBack);
  };
  return (
    <LineRow zone="inbox-later" id={r.id} who={r.author} what={r.message} when={relTime(r.at, t)}>
      {TROUBLE.includes(r.state) && <Tag hue={r.state === 'taken_back' ? 'off' : 'error'}>{t(`ui.AutoReply.state_${r.state}`)}</Tag>}
      {(r.message.length > 80 || r.message.includes('\n')) && <Quote text={r.message} small />}
      <Said reply={r} title={t(trial ? 'ui.AutoReply.wouldSay' : 'ui.AutoReply.said')} />
      <Sources reply={r} />
      {asked && (
        <div className="mt-3" data-testid="inbox-auto-taking-back">
          <p className="bt-note">{t('ui.AutoReply.willDelete', { to: asked.to || r.author })}</p>
          {asked.preview && <Quote text={asked.preview} small />}
          <div className="bt-acts">
            <Act small danger icon="delete" disabled={busy} data-testid="inbox-auto-delete"
              onClick={() => { void act(() => inboxAutoService.takeBack(r.id, true), () => t('ui.AutoReply.takenBack')).then(() => setAsked(null)); }}>
              {t('ui.AutoReply.deleteIt')}</Act>
            <Act small icon="close" onClick={() => setAsked(null)}>{t('ui.AutoReply.leaveIt')}</Act>
          </div>
        </div>
      )}
      <div className="bt-acts">
        <Act small icon="thumb_up" aria-pressed={r.mark === 'right'} disabled={busy} onClick={() => judge('right')} data-testid="inbox-auto-right">{t('ui.AutoReply.right')}</Act>
        <Act small icon="thumb_down" aria-pressed={r.mark === 'wrong'} disabled={busy} onClick={() => judge('wrong')} data-testid="inbox-auto-wrong">{t('ui.AutoReply.wrong')}</Act>
        <OpenLink small url={r.url || r.message_url} label={t(r.url ? 'ui.AutoReply.openReply' : 'ui.InboxOverlay.reply.openOriginal')} />
        {r.can_take_back && !asked && (
          <Act small icon="undo" disabled={busy} data-testid="inbox-auto-take-back"
            onClick={() => { void act(() => inboxAutoService.takeBack(r.id)).then(setAsked); }}>{t('ui.AutoReply.takeBack')}</Act>
        )}
      </div>
    </LineRow>
  );
}
