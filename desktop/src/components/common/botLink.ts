/**
 * botLink — the one parser of a `swarmai://bots/...` link (design
 * docs/design/2026-12-01-bots-entry-closeout.md §5.1, §5.2, §6.1, §7.1).
 *
 * A Bot's Slack message carries such a link (backend core/bots/dm.open_link /
 * report_link); the desktop shell hands a clicked one to the app (deepLinkHandler), which
 * opens it through `openBotTarget`. The link is untrusted input from any app on the
 * machine, so the parser takes exactly these forms and nothing else:
 *
 *   swarmai://bots/<bot>?page=report
 *   swarmai://bots/<bot>?page=work&item=<inbox item id>&thread=<bot thread id>
 *   swarmai://bots/<bot>?page=settings
 *   swarmai://bots/<bot>?channel=<one of the channels the Bot has a part for>
 *
 * and the old `?tab=<page>` and `?thread=<id>` forms (read, never written). Anything else
 * is refused whole (null): another scheme or host, a Bot id that is not one, more path,
 * an unknown page, an unknown or repeated query key, an empty or over-long value, bad
 * percent encoding, a fragment. `item` and `thread` only point at something; `item` is
 * used when both are there; `channel` opens the work page at that channel (docs/design/
 * 2026-12-31-social-bot.md), and a page that has none of that name shows itself as always. Nothing here calls the backend.
 *
 * @exports parseBotLink, BotOpenTarget, BotPage, BOT_LINK_MAX
 */

export type BotPage = 'work' | 'report' | 'settings';

/** What opening a Bot means: the Bot, its page, and what on it (closeout §6.1). */
export interface BotOpenTarget {
  bot: string;
  page?: BotPage;
  /** an Inbox item id (`it_` + hex today) */
  item?: string;
  /** a Bot thread id: kept for an old link that has no item */
  thread?: string;
  /** a channel of the Bot's: its page opens there */
  channel?: string;
}

/** The longest link parsed; a value is at most VALUE_MAX characters. */
export const BOT_LINK_MAX = 1024;
const VALUE_MAX = 128;
const PREFIX = 'swarmai://bots/';
// a Bot id (backend core/bots/definition _ID_RE, never one of RESERVED_IDS)
const BOT_ID = /^[a-z0-9][a-z0-9-]{0,40}$/;
const RESERVED = new Set(['inputs', 'templates', 'review-sources']);
const PAGES: readonly BotPage[] = ['work', 'report', 'settings'];
const ITEM = /^[A-Za-z0-9_-]+$/;
// a thread id: printable, no spaces (an old one may be `<source>:<thread>`)
const THREAD = /^[\x21-\x7e]+$/;
const KEYS = new Set(['page', 'tab', 'item', 'thread', 'channel']);

function decode(value: string): string | null {
  try {
    return decodeURIComponent(value);
  } catch {
    return null;
  }
}

/** The target *raw* names, or null when it is not exactly one of the forms above. */
export function parseBotLink(raw: unknown): BotOpenTarget | null {
  if (typeof raw !== 'string' || raw.length > BOT_LINK_MAX) return null;
  if (raw.slice(0, PREFIX.length).toLowerCase() !== PREFIX) return null;
  const rest = raw.slice(PREFIX.length);
  if (rest.includes('#')) return null;
  const q = rest.indexOf('?');
  let path = q < 0 ? rest : rest.slice(0, q);
  const query = q < 0 ? '' : rest.slice(q + 1);
  // one trailing slash after the id is how some systems hand a link on
  if (path.endsWith('/')) path = path.slice(0, -1);
  const bot = decode(path);
  if (bot === null || !BOT_ID.test(bot) || RESERVED.has(bot)) return null;

  const found: Record<string, string> = {};
  if (query) {
    for (const part of query.split('&')) {
      const eq = part.indexOf('=');
      if (eq <= 0) return null;
      const key = part.slice(0, eq);
      const value = decode(part.slice(eq + 1));
      if (!KEYS.has(key) || key in found) return null;
      if (value === null || !value || value.length > VALUE_MAX) return null;
      found[key] = value;
    }
  }
  if (found.page !== undefined && found.tab !== undefined) return null;
  const pageText = found.page ?? found.tab;
  if (pageText !== undefined && !(PAGES as readonly string[]).includes(pageText)) return null;
  if (found.item !== undefined && !ITEM.test(found.item)) return null;
  if (found.thread !== undefined && !THREAD.test(found.thread)) return null;
  if (found.channel !== undefined && !BOT_ID.test(found.channel)) return null;
  // an item, a thread or a channel is on the work page: another page with one is not a link we write
  const points = found.item !== undefined || found.thread !== undefined || found.channel !== undefined;
  if (points && pageText !== undefined && pageText !== 'work') return null;

  const target: BotOpenTarget = { bot };
  const page = (pageText as BotPage | undefined) ?? (points ? 'work' : undefined);
  if (page) target.page = page;
  if (found.item !== undefined) target.item = found.item;
  if (found.thread !== undefined) target.thread = found.thread;
  if (found.channel !== undefined) target.channel = found.channel;
  return target;
}
