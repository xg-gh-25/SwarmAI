/**
 * The words of a task state (./taskState), one set for the line above the input and the
 * tab header's label, in the person's language (`chat.taskState`).
 *
 * @exports backgroundCount, taskStateLead, waitTitle, named, taskStateText
 */
import type { TFunction } from 'i18next';
import type { TaskItem, TaskState } from './taskState';
import { cutLine, splitLeft } from './turnView';
import { tf } from './tf';

/** An error's cause in plain words, by the error card's codes; any other is "an error". */
const ERROR_KEY = new Map([
  ['CREDENTIALS_EXPIRED', 'signIn'], ['ACCOUNT_NOT_CONNECTED', 'noAccount'], ['RATE_LIMIT_EXCEEDED', 'rateLimit'],
  ['SERVICE_UNAVAILABLE', 'unavailable'], ['AGENT_TIMEOUT', 'timeout'], ['SDK_SUBPROCESS_TIMEOUT', 'timeout'],
  ['QUEUE_TIMEOUT', 'slots'], ['CONTEXT_TOO_LARGE', 'tooLong'], ['MODEL_REGION_BLOCKED', 'unreachable'],
  ['MODEL_UNREACHABLE', 'unreachable'], ['MODEL_CREDENTIALS_MISSING', 'noSignIn'],
]);
const ERROR_TEXT: Record<string, string> = {
  signIn: 'the sign-in expired', noAccount: 'no account is connected', rateLimit: 'the model is limiting requests',
  unavailable: 'the AI service was unavailable', timeout: 'the AI took too long to answer',
  slots: 'too many chats were running', tooLong: 'the conversation got too long',
  unreachable: "the model can't be reached from this network", noSignIn: 'no working sign-in for the model was found',
};
const WHY_TEXT = {
  you: 'you stopped it', error: 'an error ended it', crashed: 'SwarmAI had an internal error',
  turn_limit: 'it reached the step limit', restarted: 'SwarmAI restarted', interrupted: 'it was interrupted',
} as const;

function why(t: TFunction, s: Extract<TaskState, { kind: 'stopped_early' }>): string {
  const key = s.why === 'error' ? ERROR_KEY.get(s.code ?? '') : undefined;
  return key ? tf(t, `chat.taskState.error.${key}`, ERROR_TEXT[key]) : tf(t, `chat.taskState.why.${s.why}`, WHY_TEXT[s.why]);
}

/** How much goes on: this machine's agents and commands are "in background", a Hive run is
 *  called one. The order is the items' own (./taskState). */
export function backgroundCount(t: TFunction, items: TaskItem[]): string {
  const runs = items.filter((i) => i.type === 'run').length;
  const here = items.length - runs;
  return [
    here > 0 && tf(t, 'chat.taskState.background', '{{count}} in background', { count: here }),
    runs > 0 && tf(t, 'chat.taskState.runs', '{{count}} Hive runs', { count: runs }),
  ].filter(Boolean).join(tf(t, 'chat.taskState.sep', ', '));
}

/** What the state says before the things it names; '' for a state with no words. */
export function taskStateLead(t: TFunction, s: TaskState): string {
  switch (s.kind) {
    case 'waits_for_you': return tf(t, 'chat.taskState.waits', 'Waiting for you');
    case 'waits_network': return s.why === 'credentials'
      ? tf(t, 'chat.taskState.waitsSignIn', 'Paused: continues by itself once the model sign-in works')
      : tf(t, 'chat.taskState.waitsNetwork', 'Paused: continues by itself when the model can be reached');
    case 'background': return backgroundCount(t, s.items);
    case 'stopped_early': return tf(t, 'chat.taskState.stopped', 'Stopped before finishing: {{why}}', { why: why(t, s) });
    case 'left': return tf(t, 'chat.taskState.left', '{{count}} still open', { count: s.items.length });
    case 'finished': return tf(t, 'chat.taskState.finished', 'Finished');
    default: return '';
  }
}

/** What the person is waited for: the question, "approve <tool>", or the run. */
export function waitTitle(t: TFunction, s: Extract<TaskState, { kind: 'waits_for_you' }>): string {
  const { type, title } = s.what;
  if (type === 'permission') {
    return title ? tf(t, 'chat.taskState.approve', 'approve {{tool}}', { tool: title })
      : tf(t, 'chat.taskState.approval', 'your approval');
  }
  return title || (type === 'question' ? tf(t, 'chat.taskState.answer', 'your answer') : tf(t, 'chat.taskState.run', 'a Hive run'));
}

/** The first two that have a title: the count says how many there are. */
export const named = (items: TaskItem[]): TaskItem[] => items.filter((i) => i.title).slice(0, 2);

/** The whole state in one sentence (a label, a hover: a tab says the first thing left, whose
 *  list is not on screen; the line above the input says how many). */
export function taskStateText(t: TFunction, s: TaskState): string {
  const lead = taskStateLead(t, s);
  const rest = s.kind === 'waits_for_you' ? [waitTitle(t, s)]
    : s.kind === 'background' ? named(s.items).map((i) => i.title) : s.kind === 'left' ? [cutLine(splitLeft(s.items[0]).what)] : [];
  return rest.length ? `${lead}${tf(t, 'chat.taskState.colon', ': ')}${rest.join(tf(t, 'chat.taskState.sep', ', '))}` : lead;
}
