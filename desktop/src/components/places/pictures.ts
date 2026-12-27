/**
 * pictures — the pictures of files on a page's cards and rows (GET /artifacts/thumb), asked for
 * while their card is on screen and kept while the app runs.
 *
 * 200: a picture. 202: it is being made, asked again after a second, then less and less often,
 * for about a minute (many are made one after the other) or until the card leaves the screen.
 * 404: there is none, not asked again. Any other failure is asked again the next time the card
 * is seen. A few at a time; one whose card left the screen before its turn is dropped, and one
 * already asked for is not asked twice. A picture belongs to one version of a file (its path
 * and when it last changed).
 *
 * Read through the app's own client, so it has the address and the sign-in every other read
 * has; shown as an object URL, which is let go once many newer ones came.
 *
 * @exports useFilePicture, useOnScreen, forgetPictures
 */
import { useEffect, useState, useSyncExternalStore, type RefObject } from 'react';
import api, { isApiError } from '../../services/api';

const AT_ONCE = 4;
/** How long after each "being made" it is asked again; after the last one no more. */
const AGAIN_MS = [1000, 1000, 2000, 3000, 5000, 8000, 10_000, 10_000, 10_000, 10_000];
const KEEP = 300;

interface Wish { path: string; wanted: number; tries: number; busy: boolean }

/** a URL, or null: there is none */
const known = new Map<string, string | null>();
const wishes = new Map<string, Wish>();
let queue: string[] = [];
let running = 0;
const listeners = new Set<() => void>();
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
const keyOf = (path: string, stamp: string) => `${stamp} ${path}`;

function keep(key: string, url: string | null): void {
  known.set(key, url);
  for (const [k, u] of known) {
    if (known.size <= KEEP) break;
    if (wishes.has(k)) continue;
    known.delete(k);
    if (u) URL.revokeObjectURL(u);
  }
  listeners.forEach((l) => l());
}

function line(key: string): void {
  if (!queue.includes(key)) queue.push(key);
  while (running < AT_ONCE && queue.length) {
    const next = queue.shift()!;
    const w = wishes.get(next);
    if (!w || w.busy || known.has(next)) continue;
    running += 1;
    w.busy = true;
    void ask(next, w).finally(() => {
      running = Math.max(0, running - 1);
      w.busy = false;
      if (!w.wanted && wishes.get(next) === w) wishes.delete(next);
      if (queue.length) line(queue[0]);
    });
  }
}

async function ask(key: string, w: Wish): Promise<void> {
  try {
    const { status, data } = await api.get<Blob>('/artifacts/thumb', { params: { path: w.path }, responseType: 'blob' });
    if (status === 202) {
      const wait = AGAIN_MS[w.tries];
      w.tries += 1;
      if (wait) setTimeout(() => { if (wishes.get(key) === w) line(key); }, wait);
    } else if (data instanceof Blob && data.size) {
      keep(key, URL.createObjectURL(data));
    }
  } catch (err) {
    if (isApiError(err) && err.statusCode === 404) keep(key, null);
  }
}

function want(path: string, stamp: string): () => void {
  const key = keyOf(path, stamp);
  const w = wishes.get(key) ?? { path, wanted: 0, tries: 0, busy: false };
  w.wanted += 1;
  wishes.set(key, w);
  if (!known.has(key)) line(key);
  return () => {
    w.wanted -= 1;
    if (w.wanted > 0) return;
    // one that is being asked for is kept: the card may be back before the answer
    if (wishes.get(key) === w && !w.busy) wishes.delete(key);
    queue = queue.filter((k) => k !== key);
  };
}

/** The picture of a file, null until it is there (and when there is none). */
export function useFilePicture(path: string | null, stamp: string, onScreen: boolean): string | null {
  useEffect(() => (path && onScreen ? want(path, stamp) : undefined), [path, stamp, onScreen]);
  return useSyncExternalStore(subscribe, () => (path ? known.get(keyOf(path, stamp)) ?? null : null));
}

export function useOnScreen(ref: RefObject<Element | null>): boolean {
  const [on, setOn] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === 'undefined') return undefined;
    const io = new IntersectionObserver((all) => setOn(all[all.length - 1].isIntersecting));
    io.observe(el);
    return () => io.disconnect();
  }, [ref]);
  return on;
}

/** Tests start with none. */
export function forgetPictures(): void {
  known.clear(); wishes.clear(); queue = []; running = 0;
}
