// One Chrome window of the person's, driven for one platform. bot_plugins/publishing/window.py starts it.
//
// argv[2]: how to start (JSON). stdin: one JSON command a line: `home`, `read`, `upload`, `stop`,
// `front`. stdout: one JSON event a line, each with the `job` its command had.
//
// The window is the person's: it ends when no page is left, or when stdin ends (the backend is
// gone), never because a job is done. A newer job ends the one that runs. Only a filled form that
// waits for the person's publish is kept: what comes meanwhile opens in a tab beside it.
import cp from 'node:child_process';
import readline from 'node:readline';

const ask = JSON.parse(process.argv[2]);
const POLL_MS = 300;
const SETTLE_MS = 4_000;        // a page that wants a sign-in moves there after it has loaded
const GOTO_MS = 60_000;         // not scaled by the tempo: a hang guard
const PRESS_MS = 8_000;         // nor this: how long a control may take to become usable
const READ_MS = 55_000;
const QUIET_MS = 6_000;         // no new data for so long: the page has what it loads by itself
const ONE_BODY = 2_000_000;
const ALL_BODIES = 8_000_000;

const platform = await import(new URL(ask.driver, import.meta.url));
const { chromium } = await import(ask.playwright);

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms * ask.tempo));
process.stdout.on('error', () => {});     // nobody reads any more; stdin ends too, and that ends this
const emit = (event) => new Promise((resolve) => process.stdout.write(`${JSON.stringify(event)}\n`, resolve));
// an address goes without its query: a sign-in may carry its ticket there
const firstLine = (err) => String(err?.message ?? err).split('\n')[0]
  .replace(/(https?:\/\/[^\s"'?#]+)[?#][^\s"']*/g, '$1').slice(0, 300);

// Playwright starts the browser as the leader of a process group of its own; it stays in this
// one, which window.py ends as a whole.
const spawn = cp.spawn;
cp.spawn = (file, args, options) => spawn(file, args, { ...options, detached: false });

const lines = readline.createInterface({ input: process.stdin })[Symbol.asyncIterator]();
let ctx;
try {
  ctx = await chromium.launchPersistentContext(ask.profile, {
    channel: 'chrome', executablePath: ask.executable, headless: ask.headless,
    chromiumSandbox: true, viewport: null, locale: platform.locale,
    handleSIGINT: false, handleSIGTERM: false, handleSIGHUP: false,
    args: ['--start-maximized', ...ask.args],
  });
} catch (err) {
  const text = String(err?.message ?? err);
  const taken = /ProcessSingleton|existing browser session|profile is already in use/i.test(text);
  await emit({ event: 'failed', code: taken ? 'profile_in_use' : 'start_failed', detail: firstLine(err) });
  process.exit(3);
}
let gone = false;
ctx.on('close', () => { gone = true; });
const counted = (page) => {     // how often it was loaded: `until` sees by it that a page began anew
  page.loads = 0;
  page.on('domcontentloaded', () => { page.loads += 1; });
};
ctx.pages().forEach(counted);
ctx.on('page', counted);

const shut = async () => {
  await emit({ event: 'closed' });
  await Promise.race([ctx.close().catch(() => {}), new Promise((resolve) => setTimeout(resolve, 5_000))]);
  process.exit(0);
};

let current = null;     // the job that runs or ran last
let waiting = null;     // {id, page}: the filled form that waits for the person's publish
let used = null;        // the tab the last job used

const show = async (page) => {
  await page.bringToFront();
  const cdp = await ctx.newCDPSession(page);
  const { windowId, bounds } = await cdp.send('Browser.getWindowForTarget');
  if (bounds.windowState === 'minimized') {
    await cdp.send('Browser.setWindowBounds', { windowId, bounds: { windowState: 'normal' } });
  }
  await cdp.detach();
};

// What a platform's steps work with. Each looks before and after it acts whether the job was
// replaced or its tab closed, and ends it then: the page is the person's from that moment.
const toolsOf = (job) => {
  const { page } = job;
  const left = [];
  const t = {
    page,
    left,
    check() {
      if (job.over || page.isClosed()) throw new Error('over');
    },
    async sleep(ms) {
      await sleep(ms);
      t.check();
    },
    step(id, state, what) { emit({ event: 'step', job: job.id, id, state, what }); },
    async open(url, before = () => {}) {
      const load = async () => {
        t.check();
        before();
        await page.goto(url, { waitUntil: 'domcontentloaded', timeout: GOTO_MS });
        await t.sleep(SETTLE_MS);
      };
      t.signedIn = async () => {
        while (platform.atSignIn(page.url())) {
          t.step('sign_in', 'now');
          while (platform.atSignIn(page.url())) await t.sleep(POLL_MS);
          await t.sleep(SETTLE_MS);
          await load();
        }
        t.step('sign_in', 'done');
      };
      await load();
      await t.signedIn();
    },
    // true when it is there; false when the page began anew (a sign-in, a reload)
    async until(there) {
      const { loads } = page;
      while (!(await there().catch(() => false))) {
        await t.sleep(POLL_MS);
        if (platform.atSignIn(page.url())) {
          await t.signedIn();
          return false;
        }
        if (page.loads !== loads) {
          await t.sleep(SETTLE_MS);
          return false;
        }
      }
      t.check();
      return true;
    },
    // exactly one match, or the control is the person's
    async only(found, waitMs = 5_000) {
      const end = Date.now() + waitMs * ask.tempo;
      let n = await found.count();
      while (n === 0 && Date.now() < end) {
        await t.sleep(POLL_MS);
        n = await found.count();
      }
      t.check();
      if (n !== 1) throw new Error(`${n} matches`);
      return found;
    },
    // a click that waits in short tries for the control to be usable: one long wait would still
    // click after the person said to stop
    async press(found) {
      const end = Date.now() + PRESS_MS;
      for (;;) {
        t.check();
        try {
          await found.click({ trial: true, timeout: 500 });
          break;
        } catch (err) {
          if (Date.now() > end) throw err;
        }
      }
      t.check();
      await found.click({ timeout: 1_000 });
      t.check();
    },
    // true when it is there within the time
    async comes(found, waitMs) {
      const there = await found.waitFor({ timeout: waitMs * ask.tempo }).then(() => true, () => false);
      t.check();
      return there;
    },
    // true when it was done; else `label` is left to the person
    async control(label, act) {
      const done = await act().then(() => true, () => false);
      t.check();
      if (!done) left.push(label);
      return done;
    },
  };
  return t;
};

// The account's own data page: the JSON it loads by itself from the platform's hosts. The
// address goes without its query and nothing of the headers is passed on.
const read = async (t, job) => {
  let got = [];
  let size = 0;
  let last = 0;
  const hear = async (response) => {
    try {
      const into = got;
      if (platform.atSignIn(t.page.url())) return;
      const url = new URL(response.url());
      const headers = response.headers();
      if (!ask.hosts.some((host) => url.hostname === host || url.hostname.endsWith(`.${host}`))
          || !response.ok() || !/json/i.test(headers['content-type'] ?? '')
          || Number(headers['content-length'] ?? 0) > ONE_BODY) return;
      const body = await response.body();
      if (into !== got || body.length > ONE_BODY || size + body.length > ALL_BODIES) return;
      got.push({ url: url.origin + url.pathname, body: JSON.parse(body.toString('utf8')) });
      size += body.length;
      last = Date.now();
    } catch { /* no JSON, or the page moved on */ }
  };
  t.page.on('response', hear);
  try {
    // what a sign-in page loads is about the sign-in: it is dropped with each new load
    await t.open(ask.data_url, () => { got = []; size = 0; last = 0; });
    let end = Date.now() + READ_MS * ask.tempo;
    while (Date.now() < end && !(last && Date.now() - last > QUIET_MS * ask.tempo)) {
      await t.sleep(POLL_MS);
      if (platform.atSignIn(t.page.url())) {      // it went there late
        await t.signedIn();
        end = Date.now() + READ_MS * ask.tempo;
      }
    }
  } finally {
    t.page.off('response', hear);
  }
  for (const one of got) emit({ event: 'payload', job: job.id, ...one });
  emit({ event: 'read', job: job.id });
};

const run = async (job, cmd) => {
  const beside = waiting !== null && !waiting.page.isClosed();
  try {
    if (beside) job.page = await ctx.newPage();
    else job.page = used && !used.isClosed() ? used : ctx.pages()[0] ?? await ctx.newPage();
    if (!beside) used = job.page;
    const t = toolsOf(job);
    await show(job.page).catch(() => {});
    t.check();
    if (cmd.do === 'home') await t.open(ask.home_url);
    if (cmd.do === 'read') await read(t, job);
    if (cmd.do === 'upload') {
      if (cmd.read) await read(t, job).catch(() => t.check());   // numbers never stop an upload
      await platform.upload(t, cmd.note, ask.publish_url);
      t.check();
      waiting = { id: job.id, page: job.page };
      emit({ event: 'filled', job: job.id });
    }
  } catch (err) {
    if (!job.over) {
      const closed = gone || (job.page?.isClosed() ?? true);
      emit({ event: 'error', job: job.id, code: closed ? 'closed_early' : 'start_failed',
             detail: closed ? '' : firstLine(err) });
    }
  }
  // not when it is the last tab: that would close the window
  if (beside && cmd.do === 'read' && ctx.pages().length > 1) await job.page?.close().catch(() => {});
  emit({ event: 'done', job: job.id });
};

const start = (cmd) => {
  const before = current;
  if (before) before.over = true;
  const job = { id: cmd.job, over: false, page: null };
  current = job;
  // one at a time: the ended job may still be inside a click or a line it types
  job.ended = Promise.resolve(before?.ended).then(() => (job.over ? undefined : run(job, cmd)));
};

const COMMANDS = {
  home: start,
  read: start,
  upload: (cmd) => { waiting = null; start(cmd); },
  stop: ({ job }) => {                       // that job and its form; a read beside it goes on
    if (waiting?.id === job) waiting = null;
    if (current?.id === job) current.over = true;
  },
  front: () => {
    // the tab that asks for a sign-in comes before the form that waits
    const asks = current?.page && !current.over && !current.page.isClosed() && platform.atSignIn(current.page.url());
    const page = [asks ? current.page : null, waiting?.page, current?.page, ...ctx.pages()].find((one) => one && !one.isClosed());
    if (page) show(page).catch(() => {});
  },
};

const watch = async () => {
  for (let empty = 0; empty < 2 && !gone;) {
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    if (waiting) {
      const { id, page } = waiting;
      if (platform.published(page.url())) {
        waiting = null;
        emit({ event: 'published', job: id });
      } else if (page.isClosed()) {
        waiting = null;
        emit({ event: 'error', job: id, code: 'closed_early', detail: '' });
      }
    }
    // on macOS Chrome goes on running without a window; twice, since a tab may just be replaced
    empty = ctx.pages().length ? 0 : empty + 1;
  }
  await shut();
};
watch();

for await (const line of lines) {
  const cmd = JSON.parse(line);
  COMMANDS[cmd.do]?.(cmd);
}
await shut();
