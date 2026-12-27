/**
 * item — what the Needs You page and the Welcome card read of one attention item: its
 * decision data, whether the page decides it itself, and which of its texts says what it is
 * about. Pure, and in the app's first bundle through NeedsYouRow, so it imports types only.
 *
 * An item's decision data comes from `dispatch.context`, never from its prompt. Everything in
 * an item is untrusted text: shown as plain text, never as markdown.
 *
 * @exports ctxOf, str, list, kindOf, promptOf, stagedIds, decides, keyOf, faceOf, contextFile
 */
import type { AttentionEntry } from '../../../services/attention';

/** The item's structured decision data, or an empty record. */
export function ctxOf(it: AttentionEntry): Record<string, unknown> {
  const ctx = it.dispatch?.context;
  return ctx && typeof ctx === 'object' ? ctx : {};
}

export const str = (v: unknown): string => (typeof v === 'string' ? v : '');
export const list = (v: unknown): Array<Record<string, unknown>> =>
  (Array.isArray(v) ? v.filter((x): x is Record<string, unknown> => !!x && typeof x === 'object') : []);

export const kindOf = (it: AttentionEntry): string => str(ctxOf(it).kind);

/** What is sent to a chat, or put in its input: written in the person's voice by the backend. */
export const promptOf = (it: AttentionEntry): string => it.dispatch?.message || it.title;

/** The staged changes an item is about, or null when it is about none. */
export function stagedIds(it: AttentionEntry): string[] | null {
  const c = ctxOf(it);
  if (c.kind !== 'context_staged' || !Array.isArray(c.ids)) return null;
  return c.ids.filter((x): x is string => typeof x === 'string' && !!x);
}

/** Whether the page has the item's own verbs (its kind, with the context they need). Any
 *  other item is handled in a chat or where it lives. */
export function decides(it: AttentionEntry): boolean {
  const c = ctxOf(it);
  switch (c.kind) {
    case 'context_staged': return stagedIds(it) !== null;
    case 'escalation': return !!str(c.project) && !!str(c.escalation_id) && list(c.options).length > 0;
    case 'governance': return !!str(c.proposal_id);
    case 'ship_hold': return !!str(c.repo) && !!str(c.landing);
    case 'todo_confirm': return !!str(c.todo_id);
    // a copy whose origin is unknown is compared in a chat
    case 'template_drift': return !!str(c.file) && c.drift === 'edited';
    // a file left where it was is repaired in a chat
    case 'db_recovery': return !!str(c.isolated_path) && (c.variant === 'db' || c.variant === 'file');
    default: return false;
  }
}

/** Which item it is, while it is being decided: the id of staged changes names the newest one
 *  left, so it changes with each decision; the file they are for does not. */
export const keyOf = (it: AttentionEntry): string =>
  (kindOf(it) === 'context_staged' ? `context_staged:${str(ctxOf(it).file)}` : it.id);

/** Kinds whose title says what is asked, and whose summary only adds to it. */
const TITLE_SAYS = new Set(['governance', 'context_staged', 'template_drift', 'db_recovery', 'ship_hold', 'ship',
  'aws_account', 'swarm_out', 'inbox_auth', 'bot_input_health', 'needs_account']);

/** Longer than this it is a paragraph, not a heading. */
const HEAD_MAX = 160;

/** `head`: what it is about, in one line. `more`: the other of title and summary, when it says
 *  something new. `why`: the reason, when it repeats neither. */
export function faceOf(it: AttentionEntry): { head: string; more: string; why: string } {
  // a held push asks its own question, in the words of the agent that held it; every one has the
  // same title
  if (kindOf(it) === 'ship_hold' && it.detail && it.detail.length <= HEAD_MAX) return { head: it.detail, more: it.summary, why: '' };
  // a ToDo by its own name; why it waits is its kind (Hero) and its reason
  if (kindOf(it) === 'todo_confirm') return { head: str(ctxOf(it).name) || it.title, more: '', why: it.detail };
  const titled = TITLE_SAYS.has(kindOf(it)) || !it.summary || it.summary === it.detail;
  const head = titled ? it.title : it.summary;
  const other = titled ? it.summary : it.title;
  const more = other !== head && other !== it.detail ? other : '';
  return { head, more, why: it.detail !== head ? it.detail : '' };
}

/** A context file of the workspace, as GET /workspace/file takes it. */
export const contextFile = (name: string) => ({ path: `.context/${name}`, title: name });
