/**
 * chatSummaries — asks where chats stopped and what they made, many in one request: what is
 * asked for within a moment (the rows that came on screen) goes out together.
 *
 * Nothing is kept here: the answers live in the query cache (overlayQueries `chatSummary`).
 *
 * @exports askSummary
 */
import { chatService, type ChatSummary } from './chat';

const ASK_MANY = 40;       // the backend takes no more at once
const ASK_AFTER_MS = 60;

interface Waiting { id: string; ok: (s: ChatSummary | null) => void; fail: (e: unknown) => void }
let waiting: Waiting[] = [];
let timer: ReturnType<typeof setTimeout> | null = null;

function ask(): void {
  timer = null;
  const all = waiting;
  waiting = [];
  const ids = [...new Set(all.map((w) => w.id))];
  for (let i = 0; i < ids.length; i += ASK_MANY) {
    const part = new Set(ids.slice(i, i + ASK_MANY));
    const its = all.filter((w) => part.has(w.id));
    chatService.summaries([...part]).then(
      (got) => its.forEach((w) => w.ok(got[w.id] ?? null)),
      (e: unknown) => its.forEach((w) => w.fail(e)));
  }
}

/** The chat's summary; null when the chat is not listed (any more). */
export function askSummary(id: string): Promise<ChatSummary | null> {
  return new Promise((ok, fail) => {
    waiting.push({ id, ok, fail });
    timer ??= setTimeout(ask, ASK_AFTER_MS);
  });
}
