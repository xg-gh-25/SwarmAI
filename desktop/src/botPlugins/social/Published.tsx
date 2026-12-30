/**
 * Published: how the posts did, a topic with its posts on every platform under it, each with its own
 * numbers and day; what nobody knows is a dash. Below, on the platform that is picked: comments worth
 * answering, what Swarm suggests, and what the review sent back or the person put away.
 *
 * @exports Published
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { LineRow, Rest, useArrive, useBots, type RestGroup } from '../../components/bots/kit';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { Act, Chevron, Go, Section } from '../../components/look';
import { clockTime } from '../../components/inbox/parts';
import { numberText, UNKNOWN } from '../publishing/model';
import { noteQuery } from '../publishing/queries';
import { socialService, type NoteRow } from '../publishing/social';
import { dateTime, dayText } from '../publishing/words';
import { OfChannel, useMake, useSocial } from './api';
import { CommentRows, groupsOf, useCommentCounts } from './Comments';
import { byTopic, running } from './model';
import { PostView } from './PostView';
import { channelQuery } from './queries';
import type { Channel, ChannelPage, Post, PostRow } from './routes';
import { Head } from './Head';
import { Suggestions } from './Suggestions';
import { WindowSays } from './WindowSays';
import { isForm, nameOf, problemOf } from './words';

const TOPICS = 8;
const COLUMNS = ['shown', 'views', 'likes', 'collects', 'comments', 'follows'] as const;

export function Published() {
  const { t, i18n } = useTranslation();
  const { bot } = useSocial();
  const { picked, hold } = useBots();
  const [more, setMore] = useState(false);
  const waiting = useCommentCounts();
  const topics = byTopic(bot.posts);
  const n = topics.reduce((sum, x) => sum + x.posts.length, 0);
  const channels = bot.channels.filter((c) => c.set_up || bot.posts.some((p) => p.channel === c.id));
  const at = channels.find((c) => c.id === picked['social-channel']) ?? channels[0];
  return (
    <>
      <Head view="published" title={t(n ? 'ui.Social.head_published' : 'ui.Social.nonePublished', { count: n })} sub={n ? t('ui.Social.publishedNote') : t('ui.Social.publishedNone')} />
      {n > 0 && (
        <section data-testid="social-published">
          <div className="lk-card so-table">
            <div className="so-cols" aria-hidden><span>{t('ui.Social.col_topic')}</span>{COLUMNS.map((c) => <span key={c} data-col={c}>{t(`ui.Publish.n_${c}`)}</span>)}<span /></div>
            {(more ? topics : topics.slice(0, TOPICS)).map((x) => (
              <div key={x.key} className="so-group" data-testid="social-published-topic" data-item-id={x.key}>
                <h4>{bot.topics.find((y) => y.id === x.key)?.title ?? x.posts[0].title}</h4>
                {x.posts.map((p) => <PostLine key={p.id} post={p} />)}
              </div>
            ))}
            {topics.length > TOPICS && <div className="bt-more"><Go down={!more} aria-expanded={more} onClick={() => setMore(!more)} data-testid="social-published-more">{more ? t('ui.Publish.fewer') : t('ui.Publish.moreTopics', { count: topics.length - TOPICS })}</Go></div>}
          </div>
        </section>
      )}
      {at && (
        <section className="bt-part" data-testid="social-one-platform" data-platform={at.id}>
          <Section title={t('ui.Social.onePlatform')} icon="travel_explore" hue={4}>
            <span className="lk-gap" />
            {channels.length > 1 && <div className="lk-seg" role="group" aria-label={t('ui.Social.onePlatform')}>{channels.map((c) => <button key={c.id} type="button" aria-pressed={c === at} onClick={() => hold('social-channel', c.id)} data-testid={`social-of-${c.id}`}>{nameOf(c, i18n.language)}{waiting[c.id] > 0 && <span className="lk-count" title={t('ui.Publish.head_comments', { count: waiting[c.id] })}>{waiting[c.id]}</span>}</button>)}</div>}
          </Section>
          <OfChannel key={at.id} id={at.id}><OnePlatform channel={at} /></OfChannel>
        </section>
      )}
    </>
  );
}

/** One post of a topic: which platform, when, and its last numbers. */
function PostLine({ post: p }: { post: PostRow }) {
  const { t, i18n } = useTranslation();
  const { name, openPost } = useSocial();
  const ref = useArrive<HTMLButtonElement>(`row-${p.id}`);
  const r = p.last_read;
  const lang = i18n.language;
  return (
    <button ref={ref} type="button" className="lk-row so-post text-left" onClick={() => openPost(p)} data-testid="social-published-post" data-item-id={p.id}>
      <span className="lk-say"><span><b className="font-semibold">{name(p.channel)}</b> · {isForm(p, t)}</span><small>{dateTime(p.published_at, lang)} · {r ? t('ui.Publish.numbersOf', { day: dayText(r.at, t, lang) }) : t('ui.Publish.notRead')}</small></span>
      {COLUMNS.map((c) => <span key={c} className="pb-num" data-col={c} title={r?.[c] == null ? t('ui.Publish.unknown') : undefined}><span className="sr-only">{t(`ui.Publish.n_${c}`)} </span>{r ? numberText(r[c], lang) : UNKNOWN}</span>)}
      <Chevron />
    </button>
  );
}

/** Everything of one platform that is not a published post's row. */
function OnePlatform({ channel: c }: { channel: Channel }) {
  const { t, i18n } = useTranslation();
  const { run, busy, bot } = useSocial();
  const { gone, notify } = useBots();
  const q = useQuery(channelQuery(c.id));
  if (!q.data) return q.isError ? <OverlayError compact testid="social-platform-error" message={t('ui.Social.loadError')} onRetry={() => { void q.refetch(); }} /> : <OverlayLoading />;
  const page: ChannelPage = { ...q.data, notes: q.data.notes.filter((n) => !gone.has(n.id)) };
  const comments = groupsOf(page.comments, gone);
  const nothing = !comments.length && !page.findings.some((f) => ['suggested', 'applied'].includes(f.state));
  const totals = (['views', 'likes', 'collects', 'comments', 'follows'] as const).filter((k) => page.totals?.[k] != null);
  return (
    <>
      <WindowSays />
      {totals.length > 0 && <p className="bt-note so-under" data-testid="social-totals">{t('ui.Publish.lastDays', { days: page.totals.days })}{t('ui.Bots.colon')}{totals.map((k) => `${t(`ui.Publish.n_${k}`)} ${numberText(page.totals[k], i18n.language)}`).join(' · ')}</p>}
      {c.way === 'window' && <div className="lk-acts"><Act small icon="refresh" disabled={!!busy || !bot.here} title={t('ui.Publish.updateHint')} data-testid="social-update"
        onClick={() => { void run('read', async () => { const w = await socialService.window(c.id, 'read'); if (!w.error && !(w.open && w.for === 'read')) notify(t('ui.Publish.readLately', { time: clockTime(w.last_read_at) })); }); }}>{t('ui.Publish.update')}</Act></div>}
      {nothing && <p className="pb-claim" data-testid="social-platform-quiet">{t('ui.Social.platformQuiet')}</p>}
      {comments.length > 0 && <div data-testid="social-comments"><h5 className="so-sub">{t('ui.Publish.comments')}</h5><CommentRows channel={c.id} zone={`social-comment-${c.id}`} groups={comments} notes={page.notes} /></div>}
      <Suggestions channel={c.id} page={page} />
      <Low channel={c} page={page} />
    </>
  );
}

/** What the review sent back and what the person put away. */
function Low({ channel: c, page }: { channel: Channel; page: ChannelPage }) {
  const { t, i18n } = useTranslation();
  const { bot, run, busy, show } = useSocial();
  const { pick } = useBots();
  const make = useMake();
  const off = !!busy || !bot.here;
  const of = (state: NoteRow['state']) => page.notes.filter((n) => n.state === state).sort((a, b) => Date.parse(b.made_at) - Date.parse(a.made_at));
  // a post taken back is the one Today shows then: a platform has one of a topic, so another that is ready
  // goes where this one was
  const back = (p: PostRow) => { void run('ready', async () => {
    const other = p.topic_id ? page.notes.find((n) => n.state === 'ready' && n.topic_id === p.topic_id) : undefined;
    if (other) await socialService.setState(c.id, other.id, 'dropped', other.state);
    await socialService.setState(c.id, p.id, 'ready', p.state);
  }, t('ui.Social.backOnToday')).then((ok) => { if (ok) { show('today'); pick('social-card', p.topic_id ?? p.id); pick(`social-row-${p.topic_id ?? p.id}`, c.id); } }); };
  const list = (rows: PostRow[], act: (p: PostRow) => React.ReactNode) => () => rows.map((p) => (
    <LineRow key={p.id} zone="social-low" id={p.id} who={isForm(p, t)} what={p.title} when={dayText(p.made_at, t, i18n.language)}>
      {(p.review.reason || p.problems.length > 0) && <p className="pb-claim" data-testid="social-why-back">{p.review.reason || p.problems.map((x) => problemOf(x, t)).join(t('ui.Publish.semicolon'))}</p>}
      <ReadPost channel={c} post={p} />
      <div className="bt-acts">{act(p)}</div>
    </LineRow>
  ));
  const groups: RestGroup[] = [
    { key: 'rejected', icon: 'undo', label: t('ui.Publish.restRejected'), count: of('rejected').length, body: list(of('rejected'), (p) => <>
      <Act small icon="publish" disabled={off} onClick={() => back(p)} data-testid="social-still">{t('ui.Publish.stillPublish')}</Act>
      {p.topic_id && <Act small icon="edit_note" disabled={off || running(bot.run)} onClick={() => { void make({ topic_id: p.topic_id!, channels: [c.id] }); }} data-testid="social-low-again">{t('ui.Social.writeAgain')}</Act>}
    </>) },
    { key: 'dropped', icon: 'block', label: t('ui.Social.restDropped'), count: of('dropped').length, body: list(of('dropped'), (p) => <Act small icon="undo" disabled={off} onClick={() => back(p)} data-testid="social-bring-back">{t('ui.Social.takeBack')}</Act>) },
  ];
  return <Rest zone={`social-rest-${c.id}`} groups={groups} />;
}

/** A post read in a list, as it would look. */
export function ReadPost({ channel: c, post: p }: { channel: Channel; post: PostRow }) {
  const { t } = useTranslation();
  const q = useQuery(noteQuery(c.id, p.id));
  if (!q.data) return q.isError ? <OverlayError compact message={t('ui.Social.postUnread')} onRetry={() => { void q.refetch(); }} /> : <OverlayLoading />;
  return <PostView post={{ ...p, ...q.data } as Post} channel={c} held />;
}
