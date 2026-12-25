/**
 * The mark of a chat's task state (pages/chat/taskState): in the tab header, and before
 * the words of the line above the input, so the two show one sign for one state.
 *
 * Nothing for a finished turn, for no state, and for a wait on a Hive run (the tab's runs
 * mark next to it is amber then).
 *
 * - ``TabStatusIndicator`` — the mark
 *
 * Accessibility: it is labelled with the state's sentence, unless ``decorative`` (the line
 * says the words itself).
 */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { TaskItem, TaskState } from '../taskState';
import { taskStateText } from '../taskStateText';
import { tf } from '../tf';
import { LeftMark } from './LeftList';

interface TabStatusIndicatorProps {
  state: TaskState;
  decorative?: boolean;
}

/** Glyph colour: the status colour mixed 60/40 with --color-text, so the 12px glyph
 *  is >= 4.5:1 on the tab in both themes (the plain warning colour is 2.8:1 on the
 *  light chrome). Dots use the plain theme colour. Theme variables only (index.css). */
const ERROR_TEXT = 'text-[color-mix(in_srgb,var(--color-status-error)_60%,var(--color-text))]';
export const WARNING_TEXT = 'text-[color-mix(in_srgb,var(--color-status-warning)_60%,var(--color-text))]';
/** work that goes on: the fixed running colour, never the accent the person picks */
export const RUNNING_TEXT = 'text-[color-mix(in_srgb,var(--color-status-running)_80%,var(--color-text))]';

export function TabStatusIndicator({ state, decorative }: TabStatusIndicatorProps) {
  const { t } = useTranslation();
  const label = decorative ? { 'aria-hidden': true as const }
    : { role: 'img', 'aria-label': state.kind === 'running' ? tf(t, 'chat.tabStatus.streaming', 'Streaming') : taskStateText(t, state),
        title: state.kind === 'running' ? undefined : taskStateText(t, state) };
  const glyph = (cls: string, body: ReactNode) => (
    <span className={`${cls} leading-none flex-shrink-0`} data-task-mark={state.kind} {...label}>{body}</span>
  );
  /** A hollow working ring: the tab is free for the next message. The number is this
   *  machine's agents and commands; the Hive runs have their own (the runs mark). */
  const ring = (items: TaskItem[]) => {
    const local = items.filter((i) => i.type !== 'run').length;
    return glyph(`inline-flex items-center gap-1 ${RUNNING_TEXT}`, (
      <>
        <span className="w-2 h-2 rounded-full border-2 border-[var(--color-status-running)] animate-pulse" />
        {!decorative && local > 0 && <span className="text-meta leading-none tabular-nums">{local}</span>}
      </>
    ));
  };
  switch (state.kind) {
    case 'running':
      return glyph('w-2 h-2 rounded-full bg-[var(--color-primary)] animate-pulse inline-block', null);
    case 'waits_for_you':
      // the runs mark is the amber sign; what goes on here meanwhile keeps its ring
      if (state.what.type === 'run' && !decorative) return state.also ? ring(state.also) : null;
      return state.what.type === 'permission'
        ? glyph(`material-symbols-outlined icon-xs ${WARNING_TEXT}`, 'warning')
        : glyph(`${WARNING_TEXT} text-small font-semibold`, '?');
    case 'waits_network':
      return glyph('material-symbols-outlined icon-xs text-[var(--color-text-muted)]', 'cloud_off');
    case 'background':
      return ring(state.items);
    case 'left':
      // part of the work is done: no alarm, but never the bare tab of a finished turn
      return glyph('inline-flex text-[var(--color-text-muted)]', <LeftMark />);
    case 'stopped_early':
      // the person's own Stop is no alarm
      return state.why === 'you'
        ? glyph('material-symbols-outlined icon-xs text-[var(--color-text-muted)]', 'stop')
        : glyph(`${ERROR_TEXT} text-small font-semibold`, '!');
    default:
      return null;
  }
}
