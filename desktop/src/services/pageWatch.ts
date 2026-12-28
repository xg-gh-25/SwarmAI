/**
 * pageWatch — why a page did not answer, in one line of the client log
 * (`<app data>/logs/frontend.log`, services/logForwarder).
 *
 * Two things a person calls "it froze", told apart:
 * - the page's script was blocked for more than `BLOCKED_MS`: a beat that should come every
 *   `BEAT_MS` came late. The line says on which page, for how long, and what came just before
 *   (the last answers with their size, the last thing pressed; where the web view can name the
 *   script, that too);
 * - the page on screen was reading for more than `READS_MS` without a pause: which of its reads
 *   are still out and since when, and how many connections are in use, by the page, in the
 *   background and by streams. A read of a page that was left counts for no other.
 *
 * Bounded: one line of each kind per page in `AGAIN_MS`, `LINES_MAX` for as long as the app
 * runs. A beat that is late because the window was hidden or the machine slept is no freeze, and
 * what was being read meanwhile counts from then on. What was pressed is named by the front of
 * its test id, a read by its route: neither says whom or what it was about.
 *
 * @exports startPageWatch, answered
 */
import { clientLog } from './logForwarder';
import { readsNow, shownPage } from './reads';
import { streamsNow } from './streams';

export const BEAT_MS = 250;
export const BLOCKED_MS = 1000;
export const READS_MS = 5000;
export const AGAIN_MS = 60_000;
export const LINES_MAX = 100;
/** Longer than this and the machine slept. */
const ASLEEP_MS = 120_000;
/** What came at most this long before a block may be its reason. */
const JUST_MS = 1500;

const said = new Map<string, number>();
let lines = 0;
let answers: Array<{ name: string; kb: number; at: number }> = [];
let pressed: { what: string; at: number } | null = null;
let script: { what: string; at: number } | null = null;

const secs = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

function say(kind: 'blocked' | 'slow reads', page: string, text: string): void {
  const now = performance.now();
  const key = `${kind} ${page}`;
  const last = said.get(key);
  if (lines >= LINES_MAX || (last !== undefined && now - last < AGAIN_MS)) return;
  said.set(key, now);
  lines += 1;
  clientLog('warn', `[page] ${kind} on ${page}: ${text}`);
}

/** A read was answered: what the page works on next (services/api). */
export function answered(name: string, bytes: number): void {
  answers = [...answers.slice(-2), { name, kb: Math.round(bytes / 1024), at: performance.now() }];
}

function connections(): string {
  const { page, slow, background, waiting } = readsNow();
  const { apart, beside } = streamsNow();
  return `connections: ${page.length + slow} page, ${background} background (${waiting} waiting), ${beside} streams beside them, ${apart} streams apart`;
}

function blocked(from: number, ms: number): void {
  const recent = <T extends { at: number }>(x: T | null): x is T => !!x && x.at > from - JUST_MS;
  const before = [
    ...answers.filter(recent).map((a) => `answer of ${a.name} (${a.kb} KB)`),
    ...(recent(pressed) ? [`pressed ${pressed.what}`] : []),
    ...(recent(script) ? [`script ${script.what}`] : []),
  ];
  say('blocked', shownPage(), `the page's script did not run for ${secs(ms)}; just before: ${before.join(', ') || 'nothing known'}; ${connections()}`);
}

/** Start watching (once, at the app's start). Returns what ends it. */
export function startPageWatch(): () => void {
  let last = performance.now();
  // hidden at any time since the last beat: its timers are held back then
  let seen = document.visibilityState === 'visible';
  let page = '';
  let readingFrom = last;       // the page on screen reads without a pause since then
  let told = false;
  const beat = window.setInterval(() => {
    const now = performance.now();
    const late = now - last - BEAT_MS;
    const awake = seen && late < ASLEEP_MS;
    if (awake && late > BLOCKED_MS) blocked(last, late);
    const at = shownPage().split('/')[0];
    const out = readsNow().page.filter((r) => r.page === at);
    if (at !== page || !out.length || !awake) { page = at; readingFrom = now; told = false; }
    if (!told && now - readingFrom > READS_MS) {
      told = true;
      const reads = out.map((r) => `${r.name} ${secs(now - r.at)}`);
      say('slow reads', shownPage(), `not answered yet: ${reads.slice(0, 8).join(', ')}${reads.length > 8 ? ` and ${reads.length - 8} more` : ''}; ${connections()}`);
    }
    last = now;
    seen = document.visibilityState === 'visible';
  }, BEAT_MS);
  const onVisible = () => { if (document.visibilityState !== 'visible') seen = false; };
  const onPress = (e: Event) => {
    const el = e.target instanceof Element ? e.target.closest('[data-testid]') : null;
    pressed = { what: el?.getAttribute('data-testid')?.match(/^[a-z]+(-[a-z]+)?/)?.[0] ?? 'something', at: performance.now() };
  };
  document.addEventListener('visibilitychange', onVisible);
  document.addEventListener('pointerdown', onPress, true);
  document.addEventListener('keydown', onPress, true);

  // which script it was, where the web view tells (Chromium; WebKit does not)
  let frames: PerformanceObserver | null = null;
  if (typeof PerformanceObserver !== 'undefined' && PerformanceObserver.supportedEntryTypes?.includes('long-animation-frame')) {
    frames = new PerformanceObserver((list) => {
      for (const e of list.getEntries() as Array<PerformanceEntry & { scripts?: Array<{ duration: number; invoker?: string; sourceURL?: string }> }>) {
        const longest = [...(e.scripts ?? [])].sort((a, b) => b.duration - a.duration)[0];
        if (longest) script = { what: `${longest.invoker ?? '?'} in ${(longest.sourceURL ?? '').split('/').pop()}`, at: e.startTime + e.duration };
      }
    });
    frames.observe({ type: 'long-animation-frame' });
  }

  return () => {
    window.clearInterval(beat);
    frames?.disconnect();
    document.removeEventListener('visibilitychange', onVisible);
    document.removeEventListener('pointerdown', onPress, true);
    document.removeEventListener('keydown', onPress, true);
  };
}

/** Tests start with nothing said. */
export function _resetPageWatch(): void { said.clear(); lines = 0; answers = []; pressed = null; script = null; }
