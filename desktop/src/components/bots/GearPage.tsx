/**
 * GearPage — everything about a Bot that is not its work, one step away behind the gear: its
 * settings (for the Inbox Bot also whether it answers by itself) and channels, what went out in the person's name, its runs, its week. Work and
 * settings never share a page (docs/design/2026-12-27-bots-redesign.md).
 *
 * A channel Bot (GitHub Community, External Signals) has no definition and no wakes: only its
 * channels, and for GitHub what was sent. A Bot that publishes has settings of its own.
 *
 * @exports GearPage, gearTabs
 */
import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useInfiniteQuery } from '@tanstack/react-query';
import { ChannelSettings } from '../inbox/ChannelSettings';
import { SentLane } from '../inbox/SentLane';
import { BotReportPanel } from '../layout/BotReportPanel';
import { BotSettingsPanel } from '../layout/BotSettingsPanel';
import { ReviewBarLine, ReviewRows, isReviewBot } from '../layout/BotsReview';
import { ReviewSourcesGroup } from '../layout/BotReviewSources';
import { fmtTs } from '../layout/overlayShell';
import { botsLoadError, statusReason, type T } from '../layout/botsText';
import { overlayQuery } from '../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../layout/OverlayState';
import { Act } from '../look';
import { ViewSwitch, StatusBadge } from '../overlay';
import { isReviewRow, type BotDetail, type WakeAction, type WakeRecord } from '../../services/bots';
import type { InboxBot } from '../../services/inbox';
import { AutoReplySettings } from './AutoReplySettings';
import { INBOX_BOT } from './roster';
import { useBots, type GearTab } from './kit';
import { isPublisher } from '../../services/social';
import { useRun } from './decisions';

const PublishSettings = lazy(() => import('./publish/Settings').then((m) => ({ default: m.PublishSettings })));

/** The Inbox sources' owner this Bot is, when it is one. */
const ownerOf = (id: string): InboxBot | null => (id === INBOX_BOT || id === 'github' || id === 'signals' ? id : null);

export function gearTabs(id: string, isBot: boolean): GearTab[] {
  const sends = id === INBOX_BOT || id === 'github';
  return ['settings', ...(sends ? ['sent' as const] : []), ...(isBot ? ['runs' as const, 'report' as const] : [])];
}

export function GearPage({ id, name, bot, tab, onTab, onGotoItem }: {
  id: string; name: string; bot?: BotDetail; tab: GearTab; onTab: (tab: GearTab) => void; onGotoItem: (item: string) => void;
}) {
  const { t } = useTranslation();
  const { notify } = useBots();
  const { run, busy, error } = useRun();
  const owner = ownerOf(id);
  const tabs = gearTabs(id, !!bot);
  const shown = tabs.includes(tab) ? tab : 'settings';
  // "write your own goal" on the report lands in the goal box
  const goalRef = useRef<HTMLTextAreaElement | null>(null);
  const [goalFocus, setGoalFocus] = useState(0);
  useEffect(() => {
    if (!goalFocus || shown !== 'settings') return;
    goalRef.current?.focus();
    goalRef.current?.scrollIntoView?.({ block: 'center' });
  }, [goalFocus, shown]);

  return (
    <div data-testid="bot-gear" data-tab={shown}>
      {!isPublisher(id) && <div className="bt-gear-head">
        <h2>{name}</h2>
        {tabs.length > 1 && <ViewSwitch label={t('ui.Bots.gear')} value={shown} onChange={onTab}
          items={tabs.map((k) => ({ key: k, label: t(`ui.Bots.gear_${k}`), testid: `bot-gear-${k}` }))} />}
      </div>}
      {error && <p className="bt-note" data-tone="error" role="alert" data-testid="bot-error">{error}</p>}
      {shown === 'settings' && (
        <>
          {isPublisher(id) && <Suspense fallback={<OverlayLoading />}><PublishSettings platform={id} /></Suspense>}
          {bot && <BotSettingsPanel bot={bot} busy={busy} run={run} goalRef={goalRef} canPause={!!bot.accepted.at && !bot.draft}
            isInbox={id === INBOX_BOT} t={t} verdict={statusReason(bot, t)
              || (bot.last_wake_at ? t('ui.BotsOverlay.workingSince', { time: fmtTs(bot.last_wake_at) }) : t('ui.BotsOverlay.workingNoWake'))} />}
          {bot && id === INBOX_BOT && <AutoReplySettings />}
          {owner && <ChannelSettings bot={owner} notify={notify} />}
          {bot && isReviewBot(bot) && <ReviewSourcesGroup />}
        </>
      )}
      {shown === 'sent' && owner && <SentLane bot={owner} notify={notify} onGotoItem={onGotoItem} onFixChannels={() => onTab('settings')} />}
      {shown === 'runs' && bot && <Runs bot={bot} />}
      {shown === 'report' && bot && <BotReportPanel bot={bot} t={t} onWriteGoal={() => { onTab('settings'); setGoalFocus((n) => n + 1); }} />}
    </div>
  );
}

/** A wake in one line: how many changes it reviewed, then what its actions came to; a failed
 *  wake, or one that did nothing, says its reason. */
function wakeSummary(w: WakeRecord, t: T): string {
  const all = w.actions ?? [];
  const reviewed = all.filter(isReviewRow).length;
  const acts = all.filter((a): a is WakeAction => !isReviewRow(a));
  if (w.outcome === 'failed' || (!acts.length && !reviewed)) return w.reason ?? '';
  const n = (v: string) => acts.filter((a) => a.verdict === v).length;
  return [reviewed && t('ui.BotsReview.reviewed', { count: reviewed }), n('allow') && t('ui.BotsOverlay.actionsDone', { count: n('allow') }),
    n('hold') && t('ui.BotsOverlay.actionsHeld', { count: n('hold') }), n('refuse') && t('ui.BotsOverlay.actionsRefused', { count: n('refuse') })]
    .filter(Boolean).join(' · ');
}

/** Its wakes that did something, a page at a time, newest first; the quiet ones among them
 *  are counted. */
function Runs({ bot }: { bot: BotDetail }) {
  const { t } = useTranslation();
  const q = useInfiniteQuery(overlayQuery.botWakes(bot.id));
  if (q.isPending) return <OverlayLoading />;
  if (!q.data) return <OverlayError testid="bot-wakes-error" message={botsLoadError(q.error, 'bot', t)} onRetry={() => { void q.refetch(); }} />;
  const wakes = q.data.pages.flatMap((p) => p.wakes);
  const busy = wakes.filter((w) => w.outcome !== 'quiet');
  const quiet = wakes.length - busy.length;
  return (
    <section className="flex flex-col gap-4" data-testid="bot-wakes">
      {bot.review && <ReviewBarLine bar={bot.review} t={t} />}
      {busy.length === 0 && !q.hasNextPage && <p className="bt-note">{t('ui.BotsOverlay.noWakes')}</p>}
      <ul className="flex flex-col gap-2.5">
        {busy.map((w) => {
          const reviews = (w.actions ?? []).filter(isReviewRow);
          return (
            <li key={w.wake} className="flex flex-col gap-1" data-testid={`bot-wake-${w.wake}`}>
              <div className="flex items-baseline gap-3 text-body">
                <span className="w-32 shrink-0 text-small tabular-nums text-[var(--color-text-muted)]">{fmtTs(w.at)}</span>
                {w.outcome === 'failed' && <StatusBadge tone="error">{t('ui.BotsOverlay.outcome_failed')}</StatusBadge>}
                <span className="min-w-0">{wakeSummary(w, t)}</span>
              </div>
              {reviews.length > 0 && <ReviewRows wake={w.wake} rows={reviews} t={t} />}
            </li>
          );
        })}
      </ul>
      {quiet > 0 && <p className="bt-note">{t('ui.BotsOverlay.quietCount', { count: quiet })}</p>}
      {q.isFetchNextPageError && (
        <OverlayError compact message={botsLoadError(q.error, 'bot', t)} onRetry={() => { void q.fetchNextPage(); }} />
      )}
      {q.hasNextPage && !q.isFetchNextPageError && (
        <div><Act small icon="expand_more" disabled={q.isFetchingNextPage} onClick={() => { void q.fetchNextPage(); }} data-testid="bot-wakes-earlier">
          {t('ui.Bots.earlierRuns')}</Act></div>
      )}
    </section>
  );
}
