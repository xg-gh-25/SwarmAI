/**
 * The person's caller key: who is calling the daemon (trust boundary step 1, log only).
 *
 * The Rust shell claims the key from the daemon (`POST /api/caller/claim`, handed only to
 * the installed app binary) and gives it to the main window over the `get_caller_key` IPC
 * command; this module keeps it in memory only (never storage, a URL, a cookie or a log)
 * and adds it as `X-Swarm-Caller-Key` to the webview's state-changing requests
 * (POST / PUT / PATCH / DELETE) to the daemon's own origin, through the axios instance
 * (`api.ts`) and a wrapper around `window.fetch` that every raw `fetch` goes through.
 *
 * GETs carry no key: the header is not CORS-safelisted and the webview is cross-origin to
 * the daemon, so a key on a GET would add a preflight to every poll and read. Browser
 * sub-resource loads (`<img>`, `<iframe>`, `<video>`) are GETs too. A read whose route
 * answers only the person or an agent session asks for the key itself: the axios request
 * option `callerKeyOnRead` (api.ts) passes `read` here. Only the ship loop's two status
 * reads do (`services/ship.ts`), a review Bot's reviewed changes (`botPlugins/review/api.ts`,
 * read with the person's own review-system logins) and the versions of a Canvas file
 * (`services/canvasVersions.ts`: whether the person may restore one), the store backups
 * (`services/storeBackup.ts`) and who gets no automatic reply (`botPlugins/inbox/auto.ts`);
 * they are read when a card, page or file opens, never polled. A Bot's page that holds
 * the person's drafts and what others wrote to them is asked again while it is open; the
 * browser keeps the preflight's answer, so that is one now and then, not one a read. A file read by its whole path
 * always carries it (`isWholePathRead`, asked by api.ts for every read): the daemon opens one
 * outside the home folder for the person only.
 *
 * The daemon makes a new key each time it starts; the shell claims it again and sends
 * `caller-key-changed`, and this module fetches it again. Off the desktop (a Hive in a
 * browser) there is no key: the person is the Hive web login.
 *
 * A write the daemon refuses for want of a valid key (401 whose detail names
 * X-Swarm-Caller-Key, backend middleware/caller_identity.py: it is answered before any
 * route runs, so nothing happened) is sent again once with a fresh key (`keyForRetry`):
 * the key may have changed under it (a daemon restart the event has not reached yet) or
 * not have arrived yet (a write at startup). A 401 a route answers itself (an AWS login
 * that expired) is not retried. The axios instance retries in `api.ts`; raw fetches here,
 * when their body can be sent twice (never a stream).
 */
import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import { getApiBaseUrl, isDesktop } from './tauri';

export const CALLER_KEY_HEADER = 'X-Swarm-Caller-Key';

const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]']);

let callerKey: string | null = null;
let fetchInstalled = false;
let listening = false;
let refreshing: Promise<void> | null = null;

/** Fetch the key from the shell (``refresh``: the shell claims it from the daemon first). */
export async function refreshCallerKey(refresh = false): Promise<void> {
  if (!isDesktop()) {
    callerKey = null;
    return;
  }
  try {
    const key = await invoke<string | null>('get_caller_key', { refresh });
    callerKey = typeof key === 'string' && key ? key : null;
  } catch {
    callerKey = null; // identification never breaks the app; nothing is logged
  }
}

/** Whether ``url`` is the daemon this webview talks to (same scheme, loopback, port). */
export function isDaemonUrl(url: string): boolean {
  const base = getApiBaseUrl();
  if (!base) return false;
  try {
    const target = new URL(url, window.location.href);
    const daemon = new URL(base);
    return (
      target.protocol === daemon.protocol &&
      target.port === daemon.port &&
      LOOPBACK_HOSTS.has(target.hostname) &&
      LOOPBACK_HOSTS.has(daemon.hostname)
    );
  } catch {
    return false;
  }
}

/** Whether ``method`` changes something (POST / PUT / PATCH / DELETE): only those carry the key. */
export function isUnsafeMethod(method: string | undefined): boolean {
  return UNSAFE_METHODS.has((method || 'GET').toUpperCase());
}

/** ``{X-Swarm-Caller-Key: key}`` for a state-changing request to the daemon, or for a read
 *  that asks for it (``read``: a route that answers only the person), else ``{}``. */
export function callerKeyHeader(method: string | undefined, url: string, read = false): Record<string, string> {
  if (!callerKey) return {};
  if (!isUnsafeMethod(method) && !read) return {};
  return isDaemonUrl(url) ? { [CALLER_KEY_HEADER]: callerKey } : {};
}

/** What the viewer reads a file with (backend routers/workspace_api `_elsewhere`). */
const FILE_READ = /^\/workspace\/(?:file(?:\/(?:raw|preview|meta|committed))?|content-url)$/;
/** From the root of a disk or of the home folder: every path in the workspace is relative. */
const WHOLE_PATH = /^(?:[/~\\]|[A-Za-z]:[\\/])/;

export const isWholePath = (path: string): boolean => WHOLE_PATH.test(path);

/** Whether an api read (`url` below /api, its `params`) names a file by its whole path. In one
 *  place, so that no view of a file can forget the key; the preflight it costs is one a file. */
export function isWholePathRead(url: string | undefined, params: unknown): boolean {
  const path = (params as { path?: unknown } | null | undefined)?.path;
  return typeof path === 'string' && isWholePath(path) && FILE_READ.test(url ?? '');
}

/** Whether a daemon answer is its refusal of a write without a valid key: 401 with a
 *  ``detail`` naming the header (not a 401 a route answers itself). */
export function isCallerKeyRefusal(status: number | undefined, body: unknown): boolean {
  if (status !== 401) return false;
  let data = body;
  if (typeof data === 'string') {
    try {
      data = JSON.parse(data);
    } catch {
      return false;
    }
  }
  const detail = data && typeof data === 'object' ? (data as { detail?: unknown }).detail : undefined;
  return typeof detail === 'string' && detail.toLowerCase().includes(CALLER_KEY_HEADER.toLowerCase());
}

/** The key to send a refused request again with, or null (do not retry). ``sentKey`` is the
 *  key the refused request carried (null: none). A key fetched since then is used as it is;
 *  else the shell claims it again, once for all that was refused at the same time. */
export async function keyForRetry(sentKey: string | null): Promise<string | null> {
  if (!isDesktop()) return null;
  if (callerKey && callerKey !== sentKey) return callerKey;
  if (!refreshing) {
    refreshing = refreshCallerKey(true).finally(() => {
      refreshing = null;
    });
  }
  await refreshing;
  return callerKey && callerKey !== sentKey ? callerKey : null;
}

/** Whether a fetch's body can be sent a second time: none, or one held in memory (never
 *  a stream, which the first send consumed). */
function canResend(input: RequestInfo | URL, init: RequestInit | undefined, isRequest: boolean): boolean {
  if (init?.body !== undefined && init.body !== null) {
    const b = init.body;
    return (
      typeof b === 'string' ||
      (typeof Blob !== 'undefined' && b instanceof Blob) ||
      (typeof FormData !== 'undefined' && b instanceof FormData) ||
      (typeof URLSearchParams !== 'undefined' && b instanceof URLSearchParams) ||
      b instanceof ArrayBuffer ||
      ArrayBuffer.isView(b)
    );
  }
  // a Request's own body is a stream the first send consumed
  return !isRequest || (input as Request).body === null;
}

function requestUrl(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input;
  if (input instanceof URL) return input.href;
  return input.url;
}

/** Wrap ``window.fetch`` once so every raw fetch to the daemon carries the key on writes,
 *  and a write the daemon refused for want of a valid key is sent again once. */
export function installCallerKeyFetch(): void {
  if (fetchInstalled || typeof window === 'undefined' || typeof window.fetch !== 'function') return;
  fetchInstalled = true;
  const original = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    let isRequest = false;
    try {
      isRequest = typeof Request !== 'undefined' && input instanceof Request;
      const method = init?.method ?? (isRequest ? (input as Request).method : 'GET');
      if (!isUnsafeMethod(method) || !isDaemonUrl(requestUrl(input))) return original(input, init);
    } catch {
      return original(input, init); // the request goes out as it was
    }
    const withKey = (key: string | null, replace: boolean): RequestInit | undefined => {
      if (!key) return init;
      const headers = new Headers(init?.headers ?? (isRequest ? (input as Request).headers : undefined));
      if (replace || !headers.has(CALLER_KEY_HEADER)) headers.set(CALLER_KEY_HEADER, key);
      return { ...init, headers };
    };
    const sentKey = callerKey;
    const resendable = canResend(input, init, isRequest);
    const first = await original(input, withKey(sentKey, false));
    if (first.status !== 401 || !resendable) return first;
    let refused = false;
    try {
      refused = isCallerKeyRefusal(first.status, await first.clone().json());
    } catch {
      refused = false;
    }
    if (!refused) return first;
    const key = await keyForRetry(sentKey);
    return key ? original(input, withKey(key, true)) : first;
  };
}

/** Start: wrap fetch, fetch the key, and fetch it again whenever the shell re-claimed it. */
export async function initCallerKey(): Promise<void> {
  installCallerKeyFetch();
  if (!isDesktop()) return;
  if (!listening) {
    listening = true;
    try {
      await listen('caller-key-changed', () => {
        void refreshCallerKey(false);
      });
    } catch {
      listening = false;
    }
  }
  await refreshCallerKey(false);
}

/** Tests only. */
export function _setCallerKeyForTest(key: string | null): void {
  callerKey = key;
}

/** Tests only: let ``installCallerKeyFetch`` wrap ``window.fetch`` again. */
export function _resetFetchForTest(): void {
  fetchInstalled = false;
}
