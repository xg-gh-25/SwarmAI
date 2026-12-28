/** Why a page did not answer, in the client log (services/pageWatch).
 *
 *  Questions: is a script that blocked the page for more than a second one line, with the page,
 *  how long and what came just before; is a hidden window or a machine that slept none; are the
 *  page's reads that take more than five seconds one line, naming what is out and the
 *  connections, and none when they came in time or are not the page's; is the log bounded? */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const log = vi.hoisted(() => vi.fn());
vi.mock('../logForwarder', () => ({ clientLog: log }));
// the test setup has loaded the app's own client already: these are loaded with the mock
vi.resetModules();
const { _resetPageWatch, AGAIN_MS, answered, BEAT_MS, LINES_MAX, startPageWatch } = await import('../pageWatch');
const { _resetReads, enter, showPage, showPart } = await import('../reads');

let stop: () => void;
let visible: DocumentVisibilityState;
beforeEach(() => {
  vi.useFakeTimers();
  log.mockReset();
  visible = 'visible';
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visible);
  ahead = 0;
  const now = performance.now.bind(performance);
  vi.spyOn(performance, 'now').mockImplementation(() => now() + ahead);
  _resetReads();
  _resetPageWatch();
  stop = startPageWatch();
  showPage('bots');
  showPart('inbox');
});
afterEach(() => { stop(); vi.restoreAllMocks(); vi.useRealTimers(); });
const said = () => log.mock.calls.map((c) => c[1] as string);
/** The script runs for `ms` and no timer comes in between: the clock moves on, the timers do not. */
let ahead = 0;
const block = (ms: number) => { ahead += ms; vi.advanceTimersByTime(BEAT_MS); };

it('a blocked script is one line: the page, how long, and what came just before', () => {
  vi.advanceTimersByTime(BEAT_MS * 4);
  answered('GET /swarm-out/runs', 3_700_000);
  document.body.innerHTML = '<button data-testid="nav-bots"><i>x</i></button>';
  document.querySelector('i')!.dispatchEvent(new Event('pointerdown', { bubbles: true }));
  block(1800);
  expect(said()).toHaveLength(1);
  expect(said()[0]).toMatch(/^\[page\] blocked on bots\/inbox: .*did not run for 1\.[5-8] s/);
  expect(said()[0]).toContain('answer of GET /swarm-out/runs (3613 KB), pressed nav-bots');
});

it('less than a second, a hidden window and a machine that slept are no freeze', () => {
  block(900);
  visible = 'hidden';
  document.dispatchEvent(new Event('visibilitychange'));
  block(30_000);
  visible = 'visible';
  vi.advanceTimersByTime(BEAT_MS);
  block(3_600_000);
  expect(said()).toEqual([]);
});

it('reads of the page that take more than five seconds are one line, with the connections', async () => {
  const done = [await enter('GET /bots/roster', {}), await enter('GET /inbox/items', {})];
  await enter('GET /swarm-out/runs', { background: ['swarm-out'], signal: AbortSignal.abort() });
  vi.advanceTimersByTime(4900);
  done[1]();
  expect(said()).toEqual([]);
  vi.advanceTimersByTime(600);
  expect(said()).toEqual(['[page] slow reads on bots/inbox: not answered yet: GET /bots/roster 5.5 s; '
    + 'connections: 1 page, 0 background (0 waiting), 0 streams beside them, 0 streams apart']);
  vi.advanceTimersByTime(20_000);
  done[0]();
  expect(said()).toHaveLength(1);
});

it('reads that came in time, a slow one by nature and the background are no line', async () => {
  (await enter('GET /bots/roster', {}))();
  await enter('GET /inbox/items/:id/draft', { slow: true });
  vi.advanceTimersByTime(200);
  await enter('GET /swarm-out/runs', { background: true });
  vi.advanceTimersByTime(20_000);
  expect(said()).toEqual([]);
});

it('a read of the page that was left says nothing of the next one, and hides nothing of it', async () => {
  await enter('GET /bots/roster', {});            // never answered
  vi.advanceTimersByTime(3000);
  showPage('history');
  await enter('GET /chat/sessions', {});
  vi.advanceTimersByTime(4000);
  expect(said()).toEqual([]);
  vi.advanceTimersByTime(2000);
  expect(said()).toHaveLength(1);
  expect(said()[0]).toMatch(/^\[page\] slow reads on history: not answered yet: GET \/chat\/sessions [\d.]+ s; connections: 2 page/);
});

it('what is being read while the machine sleeps counts from when it woke', async () => {
  await enter('GET /bots/roster', {});
  vi.advanceTimersByTime(3000);
  block(130_000);
  vi.advanceTimersByTime(3000);
  expect(said()).toEqual([]);
});

it('names what was pressed by its kind, not by whom or what it is about', () => {
  document.body.innerHTML = '<button data-testid="bot-watch-remove-people-maria">x</button>';
  document.querySelector('button')!.dispatchEvent(new Event('pointerdown', { bubbles: true }));
  block(1500);
  expect(said()[0]).toContain('pressed bot-watch;');
  document.body.innerHTML = '';
});

it('one line of a kind for a page in a minute, and a bound on all of them', () => {
  for (let i = 0; i < 5; i += 1) block(1500);
  expect(said()).toHaveLength(1);
  vi.advanceTimersByTime(AGAIN_MS);
  block(1500);
  expect(said()).toHaveLength(2);
  for (let i = 0; i < LINES_MAX + 20; i += 1) { showPart(`p${i}`); block(1500); }
  expect(said()).toHaveLength(LINES_MAX);
});
