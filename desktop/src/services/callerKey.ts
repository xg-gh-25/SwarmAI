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
 * sub-resource loads (`<img>`, `<iframe>`, `<video>`) are GETs too.
 *
 * The daemon makes a new key each time it starts; the shell claims it again and sends
 * `caller-key-changed`, and this module fetches it again. Off the desktop (a Hive in a
 * browser) there is no key: the person is the Hive web login.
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

/** ``{X-Swarm-Caller-Key: key}`` for a state-changing request to the daemon, else ``{}``. */
export function callerKeyHeader(method: string | undefined, url: string): Record<string, string> {
  if (!callerKey) return {};
  if (!UNSAFE_METHODS.has((method || 'GET').toUpperCase())) return {};
  return isDaemonUrl(url) ? { [CALLER_KEY_HEADER]: callerKey } : {};
}

function requestUrl(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input;
  if (input instanceof URL) return input.href;
  return input.url;
}

/** Wrap ``window.fetch`` once so every raw fetch to the daemon carries the key on writes. */
export function installCallerKeyFetch(): void {
  if (fetchInstalled || typeof window === 'undefined' || typeof window.fetch !== 'function') return;
  fetchInstalled = true;
  const original = window.fetch.bind(window);
  window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
    try {
      const isRequest = typeof Request !== 'undefined' && input instanceof Request;
      const method = init?.method ?? (isRequest ? (input as Request).method : 'GET');
      const extra = callerKeyHeader(method, requestUrl(input));
      if (extra[CALLER_KEY_HEADER]) {
        const headers = new Headers(init?.headers ?? (isRequest ? (input as Request).headers : undefined));
        if (!headers.has(CALLER_KEY_HEADER)) headers.set(CALLER_KEY_HEADER, extra[CALLER_KEY_HEADER]);
        return original(input, { ...init, headers });
      }
    } catch {
      // fall through: the request goes out as it was
    }
    return original(input, init);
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
