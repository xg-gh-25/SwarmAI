/**
 * Suggestions: what several readers asked and the one change Swarm proposes after a post. Nothing of
 * it is used before the person says yes, and what they said is never asked again.
 *
 * @exports Suggestions, SuggestionActs
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useBots } from '../../components/bots/kit';
import { Act, Chevron, Tag } from '../../components/look';
import { socialService, type Finding } from '../publishing/social';
import { findingHead, findingText } from '../publishing/words';
import { useSocial } from './api';
import { useMakeNext } from './Comments';
import { BOT } from './queries';
import type { ChannelPage } from './routes';

export function Suggestions({ channel, page }: { channel: string; page: ChannelPage }) {
  const { t, i18n } = useTranslation();
  const { gone } = useBots();
  const { openPost, bot } = useSocial();
  const [seen, setSeen] = useState<string | null>(null);
  const all = page.findings.filter((f) => ['suggested', 'applied'].includes(f.state) && !gone.has(f.id)).sort((a, b) => Number(b.state === 'suggested') - Number(a.state === 'suggested'));
  if (!all.length) return null;
  return (
    <div data-testid="social-suggestions">
      <h5 className="so-sub">{t('ui.Social.suggestions')}</h5>
      <div className="lk-card"><div className="lk-rows">
        {all.map((f) => (
          <div key={f.id} className="so-suggest" data-testid="social-suggestion" data-item-id={f.id}>
            <div className="lk-say"><b className="font-semibold">{findingHead(f, { settings: null }, t)}</b><small>{findingText(f, t, i18n.language)}</small></div>
            {(f.evidence.length > 0 || f.comment_ids.length > 0) && <Act small icon="fact_check" aria-expanded={seen === f.id} onClick={() => setSeen(seen === f.id ? null : f.id)} data-testid="social-suggestion-why">{t('ui.Publish.evidence')}</Act>}
            {f.state === 'applied' && <Tag hue="good" icon="check">{t('ui.Social.inUse')}</Tag>}
            <SuggestionActs channel={channel} finding={f} />
            {seen === f.id && (
              <div className="so-why" data-testid="social-suggestion-evidence">
                {page.comments.filter((c) => f.comment_ids.includes(c.id)).map((c) => <p key={c.id}>{c.text}</p>)}
                {f.evidence.flatMap((e) => bot.posts.find((p) => p.id === e.note_id && p.state === 'published') ?? []).map((p) => <button key={p.id} type="button" className="bt-src" onClick={() => openPost(p)}><span className="lk-cut min-w-0 flex-1">{p.title}</span><Chevron /></button>)}
              </div>
            )}
          </div>
        ))}
      </div></div>
    </div>
  );
}

export function SuggestionActs({ channel, finding: f }: { channel: string; finding: Finding }) {
  const { t } = useTranslation();
  const { run, busy, bot } = useSocial();
  const { putAway } = useBots();
  const makeNext = useMakeNext(channel);
  const off = !!busy || !bot.here;
  const away = (state: 'withdrawn' | 'declined') => putAway({ ids: [f.id], bot: BOT, said: t(`ui.Publish.finding_${state}`), write: () => socialService.finding(channel, f.id, state) });
  if (f.state === 'applied') return <Act small icon="undo" disabled={off} onClick={() => away('withdrawn')} data-testid="social-withdraw">{t('ui.Publish.withdraw')}</Act>;
  if (f.state !== 'suggested') return null;
  const asked = f.about === 'asked' && f.comment_ids[0];
  return (
    <div className="lk-acts">
      {asked ? <Act small icon="lightbulb" disabled={off} onClick={() => makeNext(asked)} data-testid="social-finding-topic">{t('ui.Social.makeTopic')}</Act>
        : <Act small icon="check" disabled={off} onClick={() => { void run('finding', () => socialService.finding(channel, f.id, 'applied'), t('ui.Publish.willUse')); }} data-testid="social-finding-yes">{t('ui.Publish.useIt')}</Act>}
      <Act small icon="close" disabled={off} onClick={() => away('declined')} data-testid="social-finding-no">{t('ui.Publish.dontUse')}</Act>
    </div>
  );
}
