/**
 * GithubPage — GitHub Community: the comments drafted for the person, one at a time beside the
 * post it answers, sent only by their click; then who wrote back. A draft its producer is less
 * than `SURE`/10 sure of is counted at the end, not shown first (one it gave no figure for is
 * shown). A thread closed meanwhile takes its draft away on the backend.
 *
 * Nothing here is counted on the Bots key or sent as a message to the person: it is read when
 * they come (docs/design/2026-12-27-bots-redesign.md).
 */
import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../../components/layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { inboxService, type ItemOut } from '../../services/inbox';
import { inboxChatPrompt } from '../../components/inbox/chatPrompt';
import { relTime } from '../../components/inbox/parts';
import { Act, Face, Open, Section, Tag } from '../../components/look';
import { Calm, LineRow, OpenLink, PageHead, Quote, Rest, UnsentLine, useArrive, useBots } from '../../components/bots/kit';
import { DraftBox, SendButton, useItemKeys, useReply, useDiscuss } from '../../components/bots/reply';
import { SURE } from './where';
import './github.css';

/** A producer's question ("Post this comment?") says nothing the page does not: the post's own
 *  first line is the headline when its title is not known. */
const titleOf = (x: ItemOut) => x.ask_sub || firstLine(x.excerpt) || x.ask;
/** The first line that says something: a template's headings ("### Description") do not. */
const firstLine = (text: string) => {
  const lines = text.split('\n').map((l) => l.trim()).filter(Boolean);
  return (lines.find((l) => !l.startsWith('#')) ?? lines[0] ?? '').replace(/^#+\s*/, '').slice(0, 160);
};
const plain = (text: string) => text.replace(/^#+\s*/gm, '');

export function GithubPage() {
  const { t } = useTranslation();
  const { picked, pick, hold, passOn, putAway, gone, toChat } = useBots();
  const proposed = useQuery(overlayQuery.inboxItems('proposed', 'github'));
  const reply = useQuery(overlayQuery.inboxItems('reply', 'github'));
  const aware = useQuery(overlayQuery.inboxItems('aware', 'github'));
  const sends = useQuery(overlayQuery.inboxSends('all', 'github'));
  const sendRef = useRef<() => void>(() => undefined);
  const kept = (rows: ItemOut[] | undefined) => (rows ?? []).filter((x) => !gone.has(x.id));
  const drafts = kept(proposed.data);
  const sure = drafts.filter((x) => (x.confidence ?? 10) >= SURE).sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0));
  const unsure = drafts.filter((x) => (x.confidence ?? 10) < SURE);
  const answers = [...kept(reply.data), ...kept(aware.data)];
  const current = sure.find((x) => x.id === picked.post) ?? sure[0] ?? null;

  useEffect(() => { if (current) hold('post', current.id); }, [current, hold]);
  const after = (x: ItemOut) => { const i = sure.indexOf(x); return (sure[i + 1] ?? sure[i - 1])?.id ?? null; };
  const drop = (x: ItemOut) => {
    passOn('post', x.id, after(x));
    putAway({ ids: [x.id], write: () => inboxService.action(x.id, 'dismiss'), said: t('ui.Bots.dropped'),
      at: { zone: sure.includes(x) ? 'post' : 'github-low', id: x.id }, counted: { bot: 'github', kind: sure.includes(x) ? 'post' : 'unsure' } });
  };
  const seen = (x: ItemOut) => putAway({ ids: [x.id], write: (asOf) => inboxService.action(x.id, 'done', undefined, asOf), said: t('ui.Bots.seen'), at: { zone: 'answer', id: x.id },
    counted: { bot: 'github', kind: 'answer' } });
  useItemKeys({ ids: sure.map((x) => x.id), current: current?.id ?? null, onPick: (id) => pick('post', id),
    onDone: () => current && drop(current), onSend: () => sendRef.current() });

  if (proposed.isPending || reply.isPending || aware.isPending) return <OverlayLoading />;
  const broken = [proposed, reply, aware].find((q) => q.isError && !q.data);
  if (broken) return <OverlayError testid="inbox-load-error" message={t('ui.InboxOverlay.loadError')} onRetry={() => { void broken.refetch(); }} />;

  const sent = sends.data?.sent.length;
  const openAnswer = answers.find((x) => x.id === picked.answer);
  return (
    <>
      <PageHead title={sure.length ? t('ui.Bots.long_post', { count: sure.length }) : answers.length ? t('ui.Bots.long_answer', { count: answers.length }) : t('ui.Bots.githubNothing')}
        sub={sent === undefined ? undefined : sent ? t('ui.Bots.githubSent', { count: sent }) : t('ui.Bots.githubSentNone')} />
      <UnsentLine count={sends.data?.need_you.length} />
      {!current && !answers.length && <Calm title={t('ui.Bots.githubCalm')} />}
      {sure.length > 1 && (
        <div className="bt-queue" data-hue={2}>
          {sure.map((x, i) => (
            <button key={x.id} type="button" className="text-left" aria-current={x === current || undefined} onClick={() => pick('post', x.id)}
              data-testid={x === current ? 'github-now' : 'github-next'} data-item-id={x.id} title={titleOf(x)}>
              <i>{i + 1}</i><span className="lk-say"><small className="lk-cut">{x.where}</small><span className="lk-cut">{titleOf(x)}</span></span>
            </button>
          ))}
        </div>
      )}
      {current && <Pair key={current.id} item={current} sendRef={sendRef} onDrop={() => drop(current)}
        onSent={() => passOn('post', current.id, after(current))} />}
      {answers.length > 0 && (
        <section className="mt-7">
          <Section title={t('ui.Bots.wroteBack')} icon="reply" hue={2} count={answers.length} />
          <div className="lk-card">
            <div className="lk-rows" data-testid="github-answers">
              {answers.map((x) => <AnswerRow key={x.id} item={x} open={x === openAnswer} onToggle={() => pick('answer', x === openAnswer ? null : x.id)} onSeen={() => seen(x)} />)}
            </div>
          </div>
        </section>
      )}
      <Rest zone="github-rest" groups={[{ key: 'unsure', icon: 'help', label: t('ui.Bots.restUnsure'), count: unsure.length,
        body: () => unsure.map((x) => (
          <LineRow key={x.id} zone="github-low" id={x.id} who={x.where} what={titleOf(x)} when={t('ui.Bots.sureOf', { n: x.confidence })}>
            <Unsure item={x} onDrop={() => drop(x)} onAsk={() => toChat(inboxChatPrompt(x))} />
          </LineRow>
        )),
        bulk: { label: t('ui.Bots.dropAll'), run: () => { const ids = unsure.map((x) => x.id);
          putAway({ ids, write: (asOf) => inboxService.actMany(ids, 'done', asOf), said: t('ui.Bots.droppedMany', { count: ids.length }), counted: { bot: 'github', kind: 'unsure', n: ids.length } }); } } }]} />
    </>
  );
}

function Pair({ item, sendRef, onDrop, onSent }: { item: ItemOut; sendRef: React.MutableRefObject<() => void>; onDrop: () => void; onSent: () => void }) {
  const { t } = useTranslation();
  const discuss = useDiscuss(item);
  const reply = useReply(item, t('ui.Bots.sentGithub'), onSent, 'opened');
  sendRef.current = reply.send;     // asked for only while an item is open (useItemKeys)
  const title = useArrive<HTMLHeadingElement>(item.id);
  return (
    <article className="lk-focus bt-pair" data-hue={2} data-testid="github-pair" data-item-id={item.id} data-large>
      <div className="bt-post">
        <div className="bt-from">
          <Face name={item.author || item.where} small />
          <span className="lk-cut min-w-0 flex-1 text-small text-[var(--color-text-muted)]">{[item.where, item.author, relTime(item.received_at, t)].filter(Boolean).join(' · ')}</span>
          <OpenLink small url={item.url} label={t('ui.Bots.openPost')} />
        </div>
        <h3 className="bt-ask" ref={title} tabIndex={-1}>{titleOf(item)}</h3>
        <Quote text={plain(item.excerpt)} cut={276} />
      </div>
      <div className="bt-ours">
        <DraftBox reply={reply} title={t('ui.Bots.yourComment')} aside={item.confidence != null ? <Sure n={item.confidence} /> : undefined} />
        <div className="lk-acts mt-3.5">
          <SendButton reply={reply} label={t('ui.Bots.sendTo', { channel: 'GitHub' })} />
          <Act icon="close" onClick={onDrop} data-testid="github-drop">{t('ui.Bots.drop')}</Act>
          <span className="lk-gap" />
          <Act icon="forum" onClick={discuss} data-testid="github-discuss">{t('ui.Bots.discuss')}</Act>
        </div>
      </div>
    </article>
  );
}

function Sure({ n }: { n: number }) {
  const { t } = useTranslation();
  return <Tag>{t('ui.Bots.sureOf', { n })}</Tag>;
}

function AnswerRow({ item: x, open, onToggle, onSeen }: { item: ItemOut; open: boolean; onToggle: () => void; onSeen: () => void }) {
  const { t } = useTranslation();
  const at = useArrive<HTMLButtonElement>(x.id);
  return (
    <Open open={open} onToggle={onToggle} buttonRef={at} data-item-id={x.id}
      row={<>
        <Face name={x.author} />
        <span className="lk-say">
          <b className="lk-cut font-semibold">{x.ask_sub || firstLine(x.excerpt) || x.ask}</b>
          <span className="lk-cut2 text-[var(--color-text-secondary)]">{x.author}: {x.ask}</span>
          <small className="lk-cut">{[x.where, relTime(x.received_at, t)].filter(Boolean).join(' · ')}</small>
        </span>
      </>}>
      <Answer item={x} onSeen={onSeen} />
    </Open>
  );
}

/** An answer, and our reply to it once the person asks for one (a draft is written then). */
function Answer({ item, onSeen }: { item: ItemOut; onSeen: () => void }) {
  const { t } = useTranslation();
  const { picked, pick } = useBots();
  const writing = picked['answer-draft'] === item.id;
  return (
    <>
      <Quote text={plain(item.excerpt)} cut={190} />
      {writing ? <AnswerReply item={item} onSeen={onSeen} /> : (
        <div className="bt-acts">
          <Act small main icon="edit_note" onClick={() => pick('answer-draft', item.id)} data-testid="github-answer-draft">{t('ui.Bots.draftReply')}</Act>
          <Act small icon="check" onClick={onSeen} data-testid="github-answer-seen">{t('ui.Bots.seen')}</Act>
          <OpenLink small url={item.url} label={t('ui.Bots.openPost')} />
        </div>
      )}
    </>
  );
}

function AnswerReply({ item, onSeen }: { item: ItemOut; onSeen: () => void }) {
  const { t } = useTranslation();
  const reply = useReply(item, t('ui.Bots.sentGithub'), () => undefined, 'opened');
  return (
    <>
      <DraftBox reply={reply} title={t('ui.Bots.draft')} />
      <div className="bt-acts">
        <SendButton reply={reply} label={t('ui.Bots.sendTo', { channel: 'GitHub' })} />
        <Act icon="check" onClick={onSeen}>{t('ui.Bots.seen')}</Act>
        <OpenLink url={item.url} label={t('ui.Bots.openPost')} />
      </div>
    </>
  );
}

function Unsure({ item, onDrop, onAsk }: { item: ItemOut; onDrop: () => void; onAsk: () => void }) {
  const { t } = useTranslation();
  const reply = useReply(item, t('ui.Bots.sentGithub'), () => undefined, 'opened');
  return (
    <>
      <Quote text={plain(item.excerpt)} small />
      <DraftBox reply={reply} title={t('ui.Bots.yourComment')} />
      <div className="bt-acts">
        <SendButton reply={reply} label={t('ui.Bots.sendTo', { channel: 'GitHub' })} />
        <Act icon="close" onClick={onDrop}>{t('ui.Bots.drop')}</Act>
        <OpenLink url={item.url} label={t('ui.Bots.openPost')} />
        <Act icon="forum" onClick={onAsk}>{t('ui.Bots.askFirst')}</Act>
      </div>
    </>
  );
}
