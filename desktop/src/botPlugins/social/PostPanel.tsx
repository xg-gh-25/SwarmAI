/**
 * PostPanel: the post of the row that is picked. First the steps by which it goes out, once they are
 * asked for; then the post as its readers will see it, changed in place; then what else can be done
 * with it: written another way, not for this platform, changed in a chat. What stops it is said here.
 *
 * @exports PostPanel
 */
import { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { useArrive, useBots } from '../../components/bots/kit';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { Act, Icon } from '../../components/look';
import { useHeld, useNote, useNoteEdit, type NoteEditing, type Shape } from '../publishing/api';
import { textOf as wordsOf, tagsOf, type Field } from '../publishing/model';
import { socialService, type NoteRow } from '../publishing/social';
import { WindowCard } from '../publishing/WindowCard';
import { useMake, useSocial } from './api';
import { GoOut } from './GoOut';
import { fillWindow, openNext, useGoing } from './going';
import { nextPart, outOf, partField, problemsLive, running, type Card, type Row } from './model';
import { PostView } from './PostView';
import { postChatPrompt } from './prompts';
import { BOT } from './queries';
import type { Post } from './routes';
import { problemOf, sourceName, named } from './words';

/** What of a post is typed into: its texts, or title, text and hashtags. */
export const SHAPE: Shape<string, Post> = {
  fields: (p) => (p.kind === 'posts' ? (p.posts ?? []).map((_, i) => partField(i)) : ['title', 'body', 'tags']),
  text: (p, f) => (p.kind === 'posts' ? p.posts?.[Number(f.slice(5))] ?? '' : wordsOf(p, f as Field)),
  same: (f, a, b) => (f === 'tags' ? tagsOf(a).join(' ') === tagsOf(b).join(' ') : a === b),
  values: (p, sent) => (p.kind === 'posts' ? { posts: (p.posts ?? []).map((x, i) => sent[partField(i)] ?? x) }
    : { ...(sent.title !== undefined && { title: sent.title }), ...(sent.body !== undefined && { body: sent.body }), ...(sent.tags !== undefined && { tags: tagsOf(sent.tags) }) }),
};

type Shown = Row & { post: NonNullable<Row['post']> };
/** `lead`: the next thing to do on the card is a step of this post. `start`: the row's button was
 *  pressed, and what it opens is opened here, where what is typed is known. */
interface Panel { card: Card; row: Shown; lead: boolean; start: boolean; onStarted: () => void }
export function PostPanel({ row, ...rest }: Panel) {
  const { t } = useTranslation();
  const { post } = row;
  // read again too when a text of it went out, or its evidence changed, somewhere else
  const q = useNote(post as NoteRow, JSON.stringify([post.sent, post.stale, post.alike, post.problems]));
  if (row.is === 'window') return <WindowCard note={row.post} />;
  if (!q.data) return q.isError ? <OverlayError compact message={t('ui.Social.postUnread')} onRetry={() => { void q.refetch(); }} /> : <OverlayLoading />;
  return <Whole {...rest} row={row} post={{ ...post, ...q.data, sent: post.sent, stale: post.stale, alike: post.alike } as Post} />;
}

function Whole({ card, row, lead, start, onStarted, post }: Panel & { post: Post }) {
  const { t } = useTranslation();
  const { bot, name, busy, run } = useSocial();
  const qc = useQueryClient();
  const c = row.channel;
  const typing = useNoteEdit(c.id, post, SHAPE);
  const [going, setGoing] = useGoing(post.id);
  // a text that was copied or opened and is changed after that has to be taken again
  const edit: NoteEditing<string> = { ...typing, set: (f, text) => {
    typing.set(f, text);
    const opened = c.way === 'intent' && going?.opened !== undefined && f === partField(going.opened);
    if (going?.copied?.includes(f) || opened) setGoing({ copied: going?.copied?.filter((x) => x !== f), ...(opened && { opened: undefined }) });
  } };
  const problems = problemsLive(post, edit.edited, c);
  const clash = Object.keys(edit.conflict).length > 0;
  const out = row.is === 'published';
  // opened once, with what is typed stored first
  const { save } = typing;
  useEffect(() => {
    if (!start) return;
    onStarted();
    if (c.way === 'window') void fillWindow({ post, channel: c, qc, run, save });
    else if (nextPart(post) === 0) void openNext({ post, channel: c, n: 0, qc, run, save, set: setGoing });
  // eslint-disable-next-line react-hooks/exhaustive-deps -- one press opens once, whatever is read again meanwhile
  }, [start]);
  const fix = useArrive<HTMLHeadingElement>(`fix-${post.id}`);
  return (
    <div data-testid="social-post" data-item-id={post.id} data-kind={post.kind}>
      {going?.on && !out && <GoOut post={post} channel={c} edit={edit} going={going} setGoing={setGoing} lead={lead} stopped={problems.length > 0 || clash} />}
      {problems.length > 0 && !out && (
        <div className="so-fix" data-testid="social-problems">
          <h4 ref={fix} tabIndex={-1}>{t('ui.Social.fixFirst')}</h4>
          <ul className="pb-problems">{problems.map((p, i) => <li key={i}><Icon n="error" size="xs" />{problemOf(p, t)}</li>)}</ul>
        </div>
      )}
      {post.stale && !out && <p className="so-say" role="note" data-testid="social-stale"><Icon n="update" size="xs" />{t('ui.Social.stale')}</p>}
      {post.alike && !out && <p className="so-say" role="note" data-testid="social-alike"><Icon n="content_copy" size="xs" />{named(t, 'ui.Social.alike', { name: name(post.alike) })}</p>}
      <PostView post={post} channel={c} edit={edit} held={!bot.here || out || busy === 'open' || busy === 'sent' || busy === 'upload'} />
      <Saving edit={edit} clash={clash} />
      <Rests post={post} />
      {!out && <After card={card} row={row} post={post} edit={edit} onAway={() => setGoing(null)} />}
    </div>
  );
}

/** What was typed and is not stored, and why. */
function Saving({ edit, clash }: { edit: NoteEditing<string>; clash: boolean }) {
  const { t } = useTranslation();
  if (clash) {
    return (
      <div className="pb-clash" role="alert" data-testid="social-conflict">
        <p>{t('ui.Publish.conflict')}</p>
        {Object.entries(edit.conflict).map(([f, text]) => <blockquote key={f}>{text}</blockquote>)}
        <div className="lk-acts">
          <Act small icon="edit_note" onClick={() => edit.settle('mine')} data-testid="social-keep-mine">{t('ui.Publish.keepMine')}</Act>
          <Act small icon="sync" onClick={() => edit.settle('theirs')} data-testid="social-take-theirs">{t('ui.Publish.takeTheirs')}</Act>
        </div>
      </div>
    );
  }
  if (edit.problem) return <p className="bt-note" data-tone="error" role="alert" data-testid="social-unsaved">{t('ui.Publish.unsaved')} {edit.problem} <button type="button" className="bt-link" onClick={() => { void edit.save(); }}>{t('ui.Bots.tryAgain')}</button></p>;
  return edit.saving ? <p className="bt-note" role="status">{t('ui.Publish.saving')}</p> : null;
}

/** What it rests on and what the review changed: asked for by a press, with the score beside it. */
function Rests({ post }: { post: Post }) {
  const { t } = useTranslation();
  const [shown, setShown] = useState<'blocks' | 'review' | null>(null);
  const blocks = post.blocks ?? [];
  // one made before has only the names of its documents
  const from = blocks.length ? blocks.map((b) => ({ key: b.id, text: b.text, own: b.own, from: b.from })) : post.sources.map((s) => ({ key: s.ref, text: s.title, own: false, from: s.ref }));
  const { changes } = post.review;
  const tab = (what: 'blocks' | 'review', icon: string, text: string) => <Act small icon={icon} aria-expanded={shown === what} onClick={() => setShown(shown === what ? null : what)} data-testid={`social-see-${what}`}>{text}</Act>;
  if (!from.length && !changes.length && post.score == null) return null;
  return (
    <div className="so-rests">
      <div className="lk-acts">
        {from.length > 0 && tab('blocks', 'fact_check', t(blocks.length ? 'ui.Social.restsOn' : 'ui.Publish.sources', { count: from.length }))}
        {changes.length > 0 && tab('review', 'rate_review', t('ui.Publish.reviewed', { count: changes.length }))}
        {post.score != null && <span className="so-beside">{t('ui.Publish.score', { n: post.score })}</span>}
      </div>
      {shown === 'blocks' && <ul className="pb-review" data-testid="social-blocks">{from.map((b) => { const s = sourceName(b.from, t); return <li key={b.key}><b>{b.text}</b><span className={s.path ? 'font-mono' : undefined}>{s.text}</span></li>; })}</ul>}
      {shown === 'review' && <ul className="pb-review" data-testid="social-review">{changes.map((c, i) => <li key={i}><b>{c.what}</b>{c.why && <span>{c.why}</span>}</li>)}</ul>}
    </div>
  );
}

/** What else can be done with a post that is not out. One of which a text is out already is only
 *  finished: nothing takes it back. */
function After({ card, row, post, edit, onAway }: { card: Card; row: Shown; post: Post; edit: NoteEditing<string>; onAway: () => void }) {
  const { t } = useTranslation();
  const id = useId();
  const { bot, busy, name, run } = useSocial();
  const { putAway, toChat } = useBots();
  const make = useMake();
  const c = row.channel;
  const [remark, setRemark] = useHeld<string>(`${BOT}/remark/${post.id}`);
  if (outOf(post).size) return <p className="bt-note" data-testid="social-half-note">{t('ui.Social.halfNote')}</p>;
  // the words stay until the new post stands here, so that a run that failed can be asked for again
  const again = () => { if (card.topic) void make({ topic_id: card.topic.id, channels: [c.id], remark: remark?.trim() }); };
  const off = !!busy || !bot.here;
  return (
    <>
      <div className="lk-acts so-after">
        {card.topic && <Act small icon="autorenew" aria-expanded={remark !== null} disabled={off || running(bot.run)} onClick={() => setRemark(remark === null ? '' : null)} data-testid="social-another">{t('ui.Social.another')}</Act>}
        <Act small icon="block" disabled={off} data-testid="social-not-for"
          onClick={(e) => { if (e.detail < 2) { onAway(); putAway({ ids: [post.id], bot: BOT, at: { zone: `social-row-${card.key}`, id: c.id }, said: named(t, 'ui.Social.droppedFor', { name: name(c.id) }), write: () => socialService.setState(c.id, post.id, 'dropped', post.state) }); } }}>{t('ui.Social.notForThis')}</Act>
        <Act small icon="forum" disabled={!bot.here} onClick={() => { void edit.save(); toChat(postChatPrompt({ ...post, channel: c.id }, name(c.id), 'change', t)); }} data-testid="social-chat">{t('ui.Publish.changeInChat')}</Act>
        {c.way === 'window' && <Act small icon="check" disabled={off} title={t('ui.Publish.iPublishedHint')} onClick={() => { void run('published', async () => { if (await edit.save()) await socialService.setState(c.id, post.id, 'published', post.state); }); }} data-testid="social-i-published">{t('ui.Publish.iPublished')}</Act>}
      </div>
      {remark !== null && !running(bot.run) && (
        <form className="so-again" onSubmit={(e) => { e.preventDefault(); again(); }} data-testid="social-another-form">
          <label htmlFor={id}>{t('ui.Social.anotherHow')}</label>
          <textarea id={id} className="pb-input" rows={2} value={remark} placeholder={t('ui.Social.anotherHint')} onChange={(e) => setRemark(e.target.value)} data-testid="social-remark" />
          <div className="lk-acts"><Act small submit icon="edit_note" disabled={off || running(bot.run) || !remark.trim()} data-testid="social-another-go">{t('ui.Social.writeAgain')}</Act><span className="so-beside">{t('ui.Social.anotherNote')}</span></div>
        </form>
      )}
    </>
  );
}
