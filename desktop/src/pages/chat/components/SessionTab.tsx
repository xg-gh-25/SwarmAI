import { forwardRef } from 'react';
import type { OpenTab } from '../types';
import type { TabStatus } from '../../../hooks/useUnifiedTabState';
import { DoneMark, TabStatusIndicator } from './TabStatusIndicator';
import { TabNoticeDot } from './TabNoticeBar';
import { useTranslation } from 'react-i18next';
import { tf } from '../tf';
import type { TabTaskState } from '../useTaskStates';
import { useShortTitle } from '../shortTitle';

/** the agent's colour (Swarm Out's "agent holds it" pill) */
const AGENT = 'var(--line-judge)';

interface SessionTabProps {
  tab: OpenTab;
  index?: number;
  isActive: boolean;
  onSelect: (tabId: string) => void;
  onClose: (tabId: string) => void;
  /** Read for the unread mark only; everything else the tab says about its work is ``task``. */
  status?: TabStatus;
  /** The tab's task state (useTaskStates), the same answer the line above the input shows.
   *  Absent: not known. */
  task?: TabTaskState;
  onKeyDown?: (e: React.KeyboardEvent) => void;
  /** 'hive': a run's Hive session, shown in the Swarm Out bar (ChatHeader): the cloud icon,
   *  no shortcut hint, and "from Swarm Out" on its hover. */
  variant?: 'hive';
  /** A chat tab only. While a run its session dispatched is unsettled (``task.runs``), a
   *  hexagon chip before the title (whose end the close button covers on hover) with their number, in the agent's colour, amber when one
   *  waits on the person; a click on it selects the tab and opens its Canvas on Runs. */
  onOpenRuns?: () => void;
}

/** One sign per tab, the strongest first: its task state, else "finished, not read yet". */
type Sign = 'ask' | 'working' | 'done' | 'other' | null;
function signOf(task: TabTaskState | undefined, unread: boolean): Sign {
  switch (task?.state.kind) {
    case 'waits_for_you': return 'ask';
    case 'running': return 'working';
    case 'waits_network': case 'background': case 'stopped_early': case 'left': return 'other';
    default: return unread ? 'done' : null;
  }
}

/**
 * One chat in the tab strip (index.css .chat-tab).
 *
 * The current chat is the only tab with a box: a bordered, brighter pill with its close
 * button. The others are text, with a sign before the title that says how the chat is
 * without opening it (TabStatusIndicator, DoneMark); one that waits on the person is
 * tinted amber as well. It shows the chat's short title once there is one (shortTitle),
 * its first words on hover. The title takes the width it needs up to the tab's maximum and is
 * cut by the layout, never here, so the hover and a screen reader have all of it.
 *
 * `data-working` / `data-marked` are read by the light strand (SwarmFlow).
 */
export const SessionTab = forwardRef<HTMLDivElement, SessionTabProps>(function SessionTab(
  { tab, index, isActive, onSelect, onClose, status, task, onKeyDown, variant, onOpenRuns },
  ref
) {
  const hive = variant === 'hive';
  const { t } = useTranslation();
  const runsMark = task?.runs;
  const unread = !isActive && status === 'complete_unread';
  const sign = signOf(task, unread);
  // a run's Hive session is named by the run, already short
  const shortTitle = useShortTitle(hive ? undefined : tab.sessionId, sign === 'working');
  // Show shortcut hint for first 9 tabs (Cmd/Ctrl+1 through Cmd/Ctrl+9)
  const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);
  const shortcut = !hive && index != null && index < 9 ? `${isMac ? '\u2318' : 'Ctrl+'}${index + 1}` : null;
  const name = hive ? tf(t, 'chat.swarmOut.hiveTabFrom', 'From Swarm Out · {{title}}', { title: tab.title }) : tab.title;

  const select = () => { if (!isActive) onSelect(tab.id); };

  return (
    <div
      ref={ref}
      role="tab"
      aria-selected={isActive}
      tabIndex={0}
      onClick={select}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); select(); return; }
        onKeyDown?.(e);   // the arrows move along the strip (SessionTabBar)
      }}
      className={`chat-tab group/tab${hive ? ' chat-tab--hive' : ''}`}
      data-sign={sign ?? undefined}
      data-unread={unread || undefined}
      data-working={sign === 'working' || undefined}
      data-marked={sign ? true : undefined}
      title={shortcut ? `${name}  ${shortcut}` : name}
    >
      {hive && <span className="material-symbols-outlined icon-xs flex-shrink-0" data-testid="hive-tab-icon" aria-hidden>cloud</span>}
      {/* Where its work is: running, waiting for the person, going on after the turn,
          stopped early (nothing when finished and read) */}
      {task && <TabStatusIndicator state={task.state} />}
      {sign === 'done' && <DoneMark />}
      {/* Background tab with an in-tab warning/error notice */}
      <TabNoticeDot tabId={tab.id} sessionId={tab.sessionId} isActive={isActive} />

      {/* The runs this tab's session dispatched, still unsettled (the ring before
          the title counts what runs on this machine). */}
      {!hive && runsMark && runsMark.live > 0 && (
        <button
          type="button"
          data-testid="tab-runs-mark"
          data-waits={runsMark.waits || undefined}
          className="inline-flex items-center gap-0.5 flex-shrink-0 px-1.5 rounded-full text-meta font-semibold tabular-nums"
          style={runsMark.waits
            ? { background: 'var(--color-status-warning)', color: 'var(--color-bg)' }
            : { color: AGENT, background: `color-mix(in srgb, ${AGENT} 14%, transparent)` }}
          aria-label={runsMark.waits
            ? tf(t, 'sessionRuns.markWaits', '{{count}} runs from this session, one needs you · open in Canvas', { count: runsMark.live })
            : tf(t, 'sessionRuns.mark', '{{count}} runs from this session, Swarm follows them · open in Canvas', { count: runsMark.live })}
          title={runsMark.waits
            ? tf(t, 'sessionRuns.markWaits', '{{count}} runs from this session, one needs you · open in Canvas', { count: runsMark.live })
            : tf(t, 'sessionRuns.mark', '{{count}} runs from this session, Swarm follows them · open in Canvas', { count: runsMark.live })}
          // the tab's own click selects it; this one also opens its Canvas on Runs (Enter
          // and Space are the button's, not the tab's: its keydown would cancel the click)
          onClick={() => onOpenRuns?.()}
          onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') e.stopPropagation(); }}
        >
          <span aria-hidden="true">⬡</span>{runsMark.live}
        </button>
      )}

      <span className="chat-tab-title">{shortTitle ?? tab.title}</span>

      {/* Always shown on the current tab; on the others it comes over the title's end on
          hover, so a tab does not change size under the pointer. */}
      <button
        type="button"
        onClick={(e) => { e.stopPropagation(); onClose(tab.id); }}
        aria-label={t('ui.SessionTab.close', { title: tab.title })}
        className="chat-tab-close"
      >
        <span className="material-symbols-outlined icon-xs" aria-hidden>close</span>
      </button>
    </div>
  );
});
