/**
 * GearPage — everything about a Bot that is not its work, one step away behind the gear: its
 * settings and channels, what went out in the person's name, its runs, its week. Work and
 * settings never share a page (docs/design/2026-12-27-bots-redesign.md).
 *
 * A Bot of the person's has the settings every Bot has, with what each plugin adds for what it
 * reads (`BotPlugin.adds`). A Bot that comes with its channels has no definition and no wakes: only
 * its channels (`channels`), and what they sent. A plugin may have a settings page of its own.
 *
 * @exports GearPage
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useInfiniteQuery } from '@tanstack/react-query';
import { ChannelSettings } from '../inbox/ChannelSettings';
import { SentLane } from '../inbox/SentLane';
import { BotReportPanel } from '../layout/BotReportPanel';
import { BotSettingsPanel } from '../layout/BotSettingsPanel';
import { fmtTs } from '../layout/overlayShell';
import { botsLoadError, statusReason, type T } from '../layout/botsText';
import { overlayQuery } from '../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../layout/OverlayState';
import { Act } from '../look';
import { ViewSwitch, StatusBadge } from '../overlay';
import type { BotDetail, WakeAction, WakeRecord, WorkRow } from '../../services/bots';
import { addsTo, plugins, type BotPlugin } from './botPlugin';
import { PluginPart } from './PluginPart';
import { useBots, type GearTab } from './kit';
import { useRun } from './decisions';

export function GearPage({ id, name, plugin, bot, tab, onTab, onGotoItem }: {
  id: string; name: string; plugin?: BotPlugin; bot?: BotDetail; tab: GearTab; onTab: (tab: GearTab) => void; onGotoItem: (item: string) => void;
}) {
  const { t } = useTranslation();
  const { notify } = useBots();
  const { run, busy, error } = useRun();
  const channels = plugin?.channels;
  const tabs: GearTab[] = ['settings', ...(channels?.sends ? ['sent' as const] : []), ...(bot ? ['runs' as const, 'report' as const] : [])];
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
      {!plugin?.Settings && <div className="bt-gear-head">
        <h2>{name}</h2>
        {tabs.length > 1 && <ViewSwitch label={t('ui.Bots.gear')} value={shown} onChange={onTab}
          items={tabs.map((k) => ({ key: k, label: t(`ui.Bots.gear_${k}`), testid: `bot-gear-${k}` }))} />}
      </div>}
      {error && <p className="bt-note" data-tone="error" role="alert" data-testid="bot-error">{error}</p>}
      {shown === 'settings' && (
        <>
          {plugin?.Settings && <PluginPart of={id}><plugin.Settings id={id} /></PluginPart>}
          {bot && <BotSettingsPanel bot={bot} busy={busy} run={run} goalRef={goalRef} canPause={!!bot.accepted.at && !bot.draft}
            t={t} verdict={statusReason(bot, t)
              || (bot.last_wake_at ? t('ui.BotsOverlay.workingSince', { time: fmtTs(bot.last_wake_at) }) : t('ui.BotsOverlay.workingNoWake'))} />}
          {bot && addsTo(bot).map(({ adds }, i) => adds?.Group && <PluginPart key={i} of={id}><adds.Group id={id} /></PluginPart>)}
          {channels && <ChannelSettings bot={id} byHand={channels.byHand} Instead={channels.Instead} notify={notify} />}
        </>
      )}
      {shown === 'sent' && <SentLane bot={id} notify={notify} onGotoItem={onGotoItem} onFixChannels={() => onTab('settings')} />}
      {shown === 'runs' && bot && <Runs bot={bot} />}
      {shown === 'report' && bot && <BotReportPanel bot={bot} t={t} onWriteGoal={() => { onTab('settings'); setGoalFocus((n) => n + 1); }} />}
    </div>
  );
}

const isAction = (a: WakeAction | WorkRow): a is WakeAction => !('kind' in a);
/** The rows of a wake a plugin's own work left, by plugin. */
const workOf = (w: WakeRecord) => plugins().flatMap(({ runs }) => {
  const rows = runs ? (w.actions ?? []).filter((a): a is WorkRow => !isAction(a) && runs.mine(a)) : [];
  return runs && rows.length ? [{ runs, rows }] : [];
});

/** A wake in one line: what a plugin's work did, then what its actions came to; a failed
 *  wake, or one that did nothing, says its reason. */
function wakeSummary(w: WakeRecord, t: T): string {
  const acts = (w.actions ?? []).filter(isAction);
  const work = workOf(w).map(({ runs, rows }) => runs.words(rows.length, t));
  if (w.outcome === 'failed' || (!acts.length && !work.length)) return w.reason ?? '';
  const n = (v: string) => acts.filter((a) => a.verdict === v).length;
  return [...work, n('allow') && t('ui.BotsOverlay.actionsDone', { count: n('allow') }),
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
      {plugins().map(({ runs }, i) => runs?.Head && <PluginPart key={i} of={bot.id} loading={null}><runs.Head bot={bot} /></PluginPart>)}
      {busy.length === 0 && !q.hasNextPage && <p className="bt-note">{t('ui.BotsOverlay.noWakes')}</p>}
      <ul className="flex flex-col gap-2.5">
        {busy.map((w) => (
          <li key={w.wake} className="flex flex-col gap-1" data-testid={`bot-wake-${w.wake}`}>
            <div className="flex items-baseline gap-3 text-body">
              <span className="w-32 shrink-0 text-small tabular-nums text-[var(--color-text-muted)]">{fmtTs(w.at)}</span>
              {w.outcome === 'failed' && <StatusBadge tone="error">{t('ui.BotsOverlay.outcome_failed')}</StatusBadge>}
              <span className="min-w-0">{wakeSummary(w, t)}</span>
            </div>
            {workOf(w).map(({ runs, rows }, i) => <PluginPart key={i} of={w.wake} loading={null}><runs.Rows wake={w.wake} rows={rows} /></PluginPart>)}
          </li>
        ))}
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
