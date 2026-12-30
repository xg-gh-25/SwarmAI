/**
 * PostPage: one published post: its numbers, a row a day they were read, and the way to read new ones
 * in; what Swarm makes of them; every comment on it; and the post itself as it went out. Escape or the
 * button at the top goes back.
 *
 * @exports PostPage
 */
import { useTranslation } from 'react-i18next';
import { useEscape } from '../../hooks/useLayer';
import { OpenLink, useArrive, useBots } from '../../components/bots/kit';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { Act, Section } from '../../components/look';
import { useNote } from '../publishing/api';
import { readsOf } from '../publishing/model';
import { Numbers } from '../publishing/Numbers';
import type { NoteRow } from '../publishing/social';
import { dateTime } from '../publishing/words';
import { OfChannel, useSocial } from './api';
import { CommentRows, groupsOf } from './Comments';
import { PostView } from './PostView';
import { postChatPrompt } from './prompts';
import type { Channel, Post, PostRow } from './routes';
import { isForm } from './words';

export function PostPage({ post: p, onBack }: { post: PostRow; onBack: () => void }) {
  const { channel } = useSocial();
  useEscape(true, onBack);
  const c = channel(p.channel);
  return c ? <OfChannel id={c.id}><OnePost channel={c} post={p} onBack={onBack} /></OfChannel> : null;
}

function OnePost({ channel: c, post: row, onBack }: { channel: Channel; post: PostRow; onBack: () => void }) {
  const { t, i18n } = useTranslation();
  const { name } = useSocial();
  const { toChat, gone } = useBots();
  const q = useNote(row as NoteRow);
  const title = useArrive<HTMLHeadingElement>(row.id);
  const reads = readsOf([...(q.data?.reads ?? []), ...(row.last_read ? [row.last_read] : [])]);
  const comments = groupsOf(q.data?.comments ?? [], gone, true);
  const link = row.sent?.find((s) => s.url)?.url;
  return (
    <div data-testid="social-post-page" data-item-id={row.id}>
      <header className="bt-head">
        <div>
          <h2 ref={title} tabIndex={-1} data-testid="bot-title">{row.title}</h2>
          <p>{[name(c.id), isForm(row, t), t('ui.Publish.publishedOn', { day: dateTime(row.published_at, i18n.language) })].join(' · ')}</p>
        </div>
        {link && <OpenLink url={link} label={t('ui.Social.seeIt')} testid="social-see-it" />}
        <Act icon="arrow_back" onClick={onBack} data-testid="social-back">{t('ui.Social.backToAll')}</Act>
      </header>
      <div className="pb-two">
        <div className="min-w-0">
          <Numbers note={row} reads={reads} readable={!!q.data} onBack={onBack} />
          <section className="bt-part">
            <Section title={t('ui.Publish.judgment')} icon="lightbulb" hue={4} />
            <div className="lk-card pb-next"><p>{row.judgment || t('ui.Publish.noJudgment')}</p>
              <div className="bt-acts"><Act small icon="forum" onClick={() => toChat(postChatPrompt(row, name(c.id), 'talk', t))} data-testid="social-talk">{t('ui.Publish.talk')}</Act></div></div>
          </section>
        </div>
        <section>
          <Section title={t('ui.Publish.itsComments')} icon="forum" hue={4} count={q.data ? comments.length : undefined} />
          {comments.length > 0 ? <CommentRows channel={c.id} zone={`social-comments-${row.id}`} groups={comments} notes={[]} ofPost /> : <p className="bt-note">{t('ui.Social.noComments')}</p>}
        </section>
      </div>
      <section className="bt-part">
        <Section title={t('ui.Social.itself')} icon="article" hue={4} />
        {q.data ? <PostView post={{ ...row, ...q.data } as Post} channel={c} held /> : q.isError ? <OverlayError compact message={t('ui.Social.postUnread')} onRetry={() => { void q.refetch(); }} /> : <OverlayLoading />}
      </section>
    </div>
  );
}
