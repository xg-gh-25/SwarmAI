/**
 * Comments: what readers wrote that is worth an answer. A comment is a stranger's text: shown as
 * text, never followed. Swarm writes no answer: it gives the points that could be made and where each
 * stands, the person answers in their own words, and then says so. One that asks for more becomes a
 * topic by their press.
 *
 * `ToComments`: the one line on Today that leads to them.
 *
 * @exports CommentRows, ToComments, useCommentCounts, groupsOf, useMakeNext
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueries } from '@tanstack/react-query';
import { OpenLink, useBots } from '../../components/bots/kit';
import { Act, Go, Open, Tag } from '../../components/look';
import { commentGroups, openComments } from '../publishing/model';
import { socialService, type SocialComment } from '../publishing/social';
import { useSocial } from './api';
import { BOT, channelQuery } from './queries';
import { social, type Comment, type PostRow } from './routes';
import { sourceName } from './words';

const ROWS = 3;
export interface Group { first: Comment; all: Comment[] }
/** Those that wait for an answer, the ones that say the same as one. `all`: also the others, of one post. */
export const groupsOf = (comments: Comment[], gone: ReadonlySet<string>, all = false): Group[] =>
  (all ? commentGroups(comments.filter((c) => !gone.has(c.id)) as SocialComment[]) : openComments(comments as SocialComment[], gone));

/** How many wait for an answer on each platform that has posts. */
export function useCommentCounts(): Record<string, number> {
  const { bot } = useSocial();
  const { gone } = useBots();
  const ids = bot.channels.filter((c) => c.set_up).map((c) => c.id);
  const all = useQueries({ queries: ids.map((id) => channelQuery(id)) });
  return Object.fromEntries(ids.map((id, i) => [id, groupsOf(all[i].data?.comments ?? [], gone).length]));
}

/** Nothing to publish hangs on them: a line, not a card. */
export function ToComments() {
  const { t } = useTranslation();
  const { show } = useSocial();
  const { hold } = useBots();
  const each = Object.entries(useCommentCounts()).filter(([, n]) => n > 0);
  if (!each.length) return null;
  return <div className="so-to"><Go onClick={() => { hold('social-channel', each[0][0]); show('published'); }} data-testid="social-to-comments">{t('ui.Publish.head_comments', { count: each.reduce((n, [, x]) => n + x, 0) })}</Go></div>;
}

/** "Make it a topic": the comment, with those like it, becomes the one that is written next. */
export function useMakeNext(channel: string): (comment: string) => void {
  const { t } = useTranslation();
  const { run } = useSocial();
  return (comment) => { void run('topic', async () => {
    const { id } = await socialService.commentTopic(channel, comment);
    await social.topic(id, { next: true });
  }, t('ui.Publish.madeNext')); };
}

export function CommentRows({ channel, zone, groups, notes, ofPost }: { channel: string; zone: string; groups: Group[]; notes: PostRow[]; /** on the post's own page: each says how it stands */ ofPost?: boolean }) {
  const { t } = useTranslation();
  const { picked, hold } = useBots();
  const [more, setMore] = useState(false);
  const chosen = picked[zone];
  // the first stands open until another is opened or it is closed
  const open = ofPost || chosen === null || groups.some((g) => g.first.id === chosen) ? chosen : groups[0]?.first.id;
  return (
    <div className="lk-card">
      <div className="lk-rows">
        {(more ? groups : groups.slice(0, ROWS)).map((g) => {
          const c = g.first;
          const under = [ofPost ? c.kind && t(`ui.Publish.kindOf_${c.kind}`) : notes.find((n) => n.id === c.note_id)?.title, g.all.length > 1 && t('ui.Publish.alike', { count: g.all.length - 1 })].filter(Boolean).join(' · ');
          return (
            <Open key={c.id} open={open === c.id} onToggle={() => hold(zone, open === c.id ? null : c.id)} data-testid="social-comment" data-item-id={c.id}
              row={<><span className="lk-say"><span className={`${open === c.id ? 'whitespace-pre-line' : 'lk-cut2'}${ofPost ? '' : ' font-semibold'}`}>{c.text}</span><small className="lk-cut">{under}</small></span>
                {ofPost && <Tag hue={c.state === 'open' ? 'soon' : undefined}>{t(`ui.Publish.comment_is_${c.state}`)}</Tag>}</>}>
              <Points channel={channel} group={g} />
            </Open>
          );
        })}
      </div>
      {groups.length > ROWS && <div className="bt-more"><Go down={!more} aria-expanded={more} onClick={() => setMore(!more)}>{more ? t('ui.Publish.fewer') : t('ui.Publish.moreComments', { count: groups.length - ROWS })}</Go></div>}
    </div>
  );
}

function Points({ channel, group: { first: c, all } }: { channel: string; group: Group }) {
  const { t } = useTranslation();
  const { busy, bot } = useSocial();
  const { putAway } = useBots();
  const makeNext = useMakeNext(channel);
  const off = !!busy || !bot.here;
  const close = (state: 'answered' | 'ignored') => putAway({ ids: all.map((x) => x.id), bot: BOT, said: t(`ui.Publish.comment_${state}`), write: () => Promise.all(all.map((x) => socialService.comment(channel, x.id, { state }))) });
  return (
    <>
      {all.length > 1 && <ul className="pb-alike">{all.filter((x) => x !== c).map((x) => <li key={x.id}>{x.text}</li>)}</ul>}
      {!!c.points?.length && (
        <div className="so-points" data-testid="social-points">
          <b>{t('ui.Social.points')}</b>
          <ul>{c.points.map((p, i) => { const s = sourceName(p.source, t); return <li key={i}><p>{p.text}</p><small>{s.url ? <OpenLink small url={s.url} label={s.text} /> : <span className={s.path ? 'font-mono' : undefined}>{s.text}</span>}</small></li>; })}</ul>
        </div>
      )}
      {c.state === 'open' && (
        <div className="bt-acts">
          <Act small icon="done_all" disabled={off} onClick={() => close('answered')} data-testid="social-comment-answered">{t('ui.Publish.answered')}</Act>
          <Act small icon="lightbulb" disabled={off} onClick={() => makeNext(c.id)} data-testid="social-comment-topic">{t('ui.Social.makeTopic')}</Act>
          <Act small icon="check" disabled={off} onClick={() => close('ignored')} data-testid="social-comment-ignore">{t('ui.Publish.noAnswer')}</Act>
        </div>
      )}
    </>
  );
}
