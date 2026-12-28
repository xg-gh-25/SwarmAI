/**
 * streams — the connections that stay open: a chat's answer while it is written (one per chat
 * that works) and the window's event stream (services/sessionEvents).
 *
 * A web view opens at most six connections to one host name over HTTP/1.1, and an open stream
 * keeps its own for as long as it runs: with five chats at work and the event stream none was
 * left for a read, and every page waited for a chat to finish. The limit is per name, and the
 * backend on this machine has two (`localhost`, `127.0.0.1`: backend middleware/loopback_host
 * takes both). So the chats' streams go to the name the reads do not use, up to
 * `APART_MAX` of them, and only what is more than that shares the reads' name. With six chats
 * at work the reads keep four connections.
 *
 * The other name is used only once a request to it was answered (`findOtherName`, at start, asked
 * again until it is) and no longer once a stream could not reach it: where it never answers (a
 * name that resolves elsewhere, a policy of the machine) everything stays on the one name. A page served by the backend's own site (a Hive) has no other name,
 * and needs none.
 *
 * @exports findOtherName, holdStream, streamsNow, APART_MAX
 */
import { getApiBaseUrl } from './tauri';

/** One less than the limit: a stream that ends frees its connection a moment after the next begins. */
export const APART_MAX = 5;

/** After these, the last of them again and again: a busy start answers late. */
const AGAIN_MS = [2_000, 5_000, 15_000, 60_000];

/** The name known to answer, and the one it stands beside (the port can change with a restart). */
let known: { base: string; other: string } | null = null;
let apart = 0;
let beside = 0;
let asking = 0;

/** The backend's address by its other loopback name; null when it has none. */
export function otherName(base: string): string | null {
  try {
    const u = new URL(base);
    if (u.protocol !== 'http:') return null;
    if (u.hostname === 'localhost') u.hostname = '127.0.0.1';
    else if (u.hostname === '127.0.0.1') u.hostname = 'localhost';
    else return null;
    return u.origin;
  } catch {
    return null;      // the same site: no name of its own
  }
}

/** Ask the backend by its other name; from an answer on, streams go there. Resolves with what
 *  the first try said; without an answer it goes on trying. Never throws. */
export function findOtherName(): Promise<boolean> {
  asking += 1;
  return tryOtherName(asking, 0);
}

async function tryOtherName(mine: number, tries: number): Promise<boolean> {
  const base = getApiBaseUrl();
  const other = otherName(base);
  if (!other) return false;
  let ok = false;
  try {
    ok = (await fetch(`${other}/health`, { signal: AbortSignal.timeout(5000) })).ok;
  } catch { /* not now */ }
  if (mine !== asking) return known?.base === base;       // asked anew since (another port)
  known = ok ? { base, other } : null;
  if (!ok) setTimeout(() => { if (mine === asking) void tryOtherName(mine, tries + 1); }, AGAIN_MS[Math.min(tries, AGAIN_MS.length - 1)]);
  return ok;
}

/** A stream begins: where it is asked, and what to call when it is over (once is enough).
 *  `unreached`: no connection was made, so the next one does not go there either. */
export function holdStream(): { base: string; release: (unreached?: boolean) => void } {
  const base = getApiBaseUrl();
  const other = known?.base === base && apart < APART_MAX ? known.other : null;
  if (other) apart += 1; else beside += 1;
  let held = true;
  return {
    base: other ?? base,
    release: (unreached = false) => {
      if (!held) return;
      held = false;
      if (other) apart -= 1; else beside -= 1;
      if (unreached && other && known?.other === other) { known = null; void findOtherName(); }
    },
  };
}

/** The streams open now: those on a name of their own, and those beside the reads. */
export const streamsNow = () => ({ apart, beside });

/** Tests start with nothing open and no other name. */
export function _resetStreams(): void { known = null; apart = 0; beside = 0; asking += 1; }
