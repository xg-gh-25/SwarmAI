/**
 * The mark of a chat's task state (pages/chat/taskState): in the tab header, and before
 * the words of the line above the input, so the two show one sign for one state.
 *
 * Nothing for a finished turn, for no state, and for a wait on a Hive run (the tab's runs
 * mark next to it is amber then).
 *
 * - ``TabStatusIndicator`` — the mark
 * - ``DoneMark`` — a turn that finished while the person was elsewhere, not read yet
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

/** Text in the warning colour: mixed 60/40 with --color-text so it is >= 4.5:1 on the tab
 *  in both themes (the plain colour is 2.8:1 on the light chrome). */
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
  // One shape per state, so they are told apart without their colour: a turning ring (a
  // turn runs), a still ring (work goes on), a disc with its sign (it needs the person,
  // or it stopped). The discs are index.css .state-disc.
  switch (state.kind) {
    case 'running':
      return glyph('state-spin', null);
    case 'waits_for_you':
      // the runs mark is the amber sign; what goes on here meanwhile keeps its ring
      if (state.what.type === 'run' && !decorative) return state.also ? ring(state.also) : null;
      return glyph('state-disc state-disc--ask', '?');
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
        : glyph('state-disc state-disc--stop', '!');
    default:
      return null;
  }
}

/** The turn finished and the person has not looked yet. It turns no more: done is a check,
 *  not one more pulsing dot beside the working ones. */
export function DoneMark() {
  const { t } = useTranslation();
  return (
    <span className="state-disc state-disc--done leading-none flex-shrink-0" role="img" data-task-mark="done"
      aria-label={tf(t, 'chat.tabStatus.unread', 'Unread messages')} title={tf(t, 'chat.tabStatus.unread', 'Unread messages')}>
      <svg viewBox="0 0 12 12" width="9" height="9" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        <path d="M2.5 6.3 5 8.7 9.5 3.6" />
      </svg>
    </span>
  );
}
