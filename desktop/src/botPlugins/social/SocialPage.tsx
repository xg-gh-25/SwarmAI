/**
 * SocialPage: the Social Bot (docs/design/2026-12-31-social-bot.md, "The page"), for someone who
 * publishes on two or more platforms once a day, with ten minutes. Three views: Today (what can go out
 * now, what Swarm needs from them), Topics (the pool), Published (how the posts did). One topic is one
 * card with a row a platform. The person publishes, everywhere.
 *
 * Before it is set up, while what an older Bot kept is brought over, and when that failed, the page is
 * only that. `channel`: what a link asked for; its row is the one shown.
 *
 * @exports SocialPage
 */
import '../publishing/publish.css';
import './social.css';
import { useCallback, useEffect, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { Calm, useBots } from '../../components/bots/kit';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { Act } from '../../components/look';
import { ELSEWHERE, useDo } from '../publishing/api';
import { SocialContext, useSocial, VIEWS, type SocialApi, type View } from './api';
import { needsWatching } from './model';
import { PostPage } from './PostPage';
import { Published } from './Published';
import { botQuery } from './queries';
import { social, type PostRow } from './routes';
import { SetUp } from './SetUp';
import { Today } from './Today';
import { Topics } from './Topics';
import { nameOf, refusal } from './words';

const WATCH_MS = 3000;
/** The timer, a chat or the model coming back can start something while the page stands open. */
const LOOK_MS = 60_000;

export function SocialPage({ channel }: { id: string; channel?: string }) {
  const { t, i18n } = useTranslation();
  const { picked, pick, hold, gone } = useBots();
  const q = useQuery({ ...botQuery(), refetchInterval: (x) => (needsWatching(x.state.data) ? WATCH_MS : LOOK_MS) });
  const { run, busy } = useDo(refusal);
  // what was just put away is in no list and on no card
  const bot = useMemo(() => q.data && { ...q.data, posts: q.data.posts.filter((p) => !gone.has(p.id)) }, [q.data, gone]);
  // a link to a platform: today's row of it, before any row picked earlier, and the one Published shows
  useEffect(() => { if (channel) { hold('social-view', 'today'); hold('social-linked', channel); hold('social-channel', channel); hold('social-post', null); } }, [channel, hold]);
  const openPost = useCallback((p: PostRow) => pick('social-post', p.id), [pick]);
  const show = useCallback((view: View) => { hold('social-post', null); hold('social-view', view); }, [hold]);
  const api = useMemo<SocialApi | null>(() => {
    if (!bot) return null;
    const of = (id: string | null | undefined) => bot.channels.find((c) => c.id === id);
    return { bot, run, busy: busy ?? (bot.here ? null : ELSEWHERE), channel: of, name: (id) => nameOf(of(id), i18n.language), openPost, show };
  }, [bot, run, busy, i18n.language, openPost, show]);
  if (!bot || !api) return q.isError ? <OverlayError testid="social-load-error" message={t('ui.Social.loadError')} onRetry={() => { void q.refetch(); }} /> : <OverlayLoading />;
  const view = VIEWS.find((v) => v === picked['social-view']) ?? 'today';
  const post = bot.posts.find((p) => p.id === picked['social-post'] && p.state === 'published');
  return (
    <SocialContext.Provider value={api}>
      {bot.moved ? <Moving failed={bot.moved === 'failed'} />
        : !bot.set_up ? <SetUp />
          : post ? <PostPage key={post.id} post={post} onBack={() => { hold('social-post', null); pick('row', `row-${post.id}`); }} />
            : view === 'today' ? <Today /> : view === 'topics' ? <Topics /> : <Published />}
      {busy && bot.here && <span className="sr-only" role="status">{t('ui.Publish.working')}</span>}
    </SocialContext.Provider>
  );
}

/** What an older Bot kept is being brought over, or could not be: nothing is made until it is. */
function Moving({ failed }: { failed: boolean }) {
  const { t } = useTranslation();
  const { run, busy } = useSocial();
  return (
    <div data-testid={failed ? 'social-move-failed' : 'social-moving'}>
      <Calm icon={failed ? 'error' : 'pending'} tone={failed ? 'error' : undefined} title={t(failed ? 'ui.Social.moveFailed' : 'ui.Social.moving')} sub={t(failed ? 'ui.Social.moveFailedNote' : 'ui.Social.movingNote')} />
      {failed && <div className="lk-acts so-again-move"><Act main icon="refresh" disabled={!!busy} onClick={() => { void run('move', () => social.move()); }} data-testid="social-move">{t('ui.Bots.tryAgain')}</Act></div>}
    </div>
  );
}
