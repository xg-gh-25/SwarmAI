/**
 * measure — how long the Canvas holds up the page with a large file: opening it, scrolling,
 * going to a heading, finding a word, dragging the divider, copying and typing, per kind of file,
 * in WebKit (the desktop app's engine) and Chromium, on a production build.
 *
 * What is measured is the time between two animation frames (WebKit reports no long tasks):
 * `max` is the longest one of a step, `over` how many were longer than 100 ms. `first` is the
 * time from asking for the file to its first screen.
 *
 * It needs a backend of its own, never the one in use: it writes files into its workspace. And
 * Playwright, which is no dependency of the app:
 *
 *   npm i --prefix /tmp/pw playwright && npx --prefix /tmp/pw playwright install webkit chromium
 *   VITE_API_URL=http://127.0.0.1:18990 npx vite build --outDir /tmp/canvas-dist
 *   (backend/) CORS_ORIGINS='["http://127.0.0.1:18995"]' SWARM_DATA_DIR=/tmp/canvas-data \
 *     SWARMAI_MODE=subprocess python -m uvicorn main:app --port 18990
 *   PLAYWRIGHT=/tmp/pw/node_modules/playwright/index.mjs node scripts/canvas-large-files/measure.mjs \
 *     --dist /tmp/canvas-dist --data /tmp/canvas-data [--only large.md,rows.csv] [--engine webkit] [--no-edit] [--json out.json]
 *
 * Other work on the machine shows as frames of 100 to 500 ms anywhere, in one run and not in the
 * next: `CPU busy` is the share of the time something waited for a processor (Linux). Over about
 * 5 % the row says nothing; run it again.
 *
 * A new data folder shows the setup first: `PUT /api/system/onboarding-complete` ends it.
 *
 * `copyAll` and `copyFormatted` are what a browser does. `…InApp` are the same with the desktop
 * shell's clipboard command stood in for: what the page has to do for it, not the shell's part.
 *
 * WEBKIT_BIN / CHROMIUM_BIN name another browser program than Playwright's own. `--shots <dir>`
 * keeps a picture of each file after it opened.
 */
import { execFileSync } from 'node:child_process';
import { createReadStream, existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { extname, join, normalize, resolve } from 'node:path';
import { FOUND_ONCE, NEAR_THE_END, files } from './fixtures.mjs';

const arg = (name, or) => { const i = process.argv.indexOf(`--${name}`); return i < 0 ? or : process.argv[i + 1]; };
const dist = resolve(arg('dist', 'dist'));
const data = resolve(arg('data', ''));
const port = Number(arg('port', 18995)); // (the backend takes the one after its own too)
const only = arg('only', '').split(',').filter(Boolean);
const engines = arg('engine', 'webkit,chromium').split(',');
const shots = arg('shots', '');
const theme = arg('theme', '');
if (!arg('data')) throw new Error('--data: the data folder of a backend of its own');
const pw = await import(process.env.PLAYWRIGHT ?? 'playwright');

/** Microseconds in which something waited for a processor, since the machine started; null: not told. */
const waited = () => { try { return Number(/total=(\d+)/.exec(readFileSync('/proc/pressure/cpu', 'utf8'))[1]); } catch { return null; } };

/* ---- the files ---- */
const home = join(data, 'SwarmWS', 'Knowledge', '00 large files');
rmSync(home, { recursive: true, force: true });
mkdirSync(home, { recursive: true });
const git = (...a) => execFileSync('git', ['-c', 'user.name=measure', '-c', 'user.email=measure@localhost', '-c', 'core.hooksPath=/dev/null', ...a], { cwd: home });
const all = files();
git('init', '-q');
for (const [name, { before }] of Object.entries(all)) if (before) writeFileSync(join(home, name), before);
git('add', '.');
git('commit', '-qm', 'before');
for (const [name, { text }] of Object.entries(all)) writeFileSync(join(home, name), text);
writeFileSync(join(home, 'first.md'), '# First\n\nThe Canvas opens with this one.\n\n- a\n- b\n');

/* ---- the built app ---- */
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.json': 'application/json' };
const server = createServer((q, a) => {
  let path = join(dist, normalize(decodeURIComponent(new URL(q.url, 'http://x').pathname)));
  if (!path.startsWith(dist) || !existsSync(path) || statSync(path).isDirectory()) path = join(dist, 'index.html');
  a.writeHead(200, { 'content-type': TYPES[extname(path)] ?? 'application/octet-stream' });
  createReadStream(path).pipe(a);
}).listen(port, '127.0.0.1');

/* ---- one step ---- */
/** The frames' times while *run* goes on and until *settle* ms after it. */
async function step(page, run, settle = 600) {
  await page.evaluate(() => {
    const at = [performance.now()];
    window.__frames = at;
    const tick = (now) => { if (window.__frames !== at) return; at.push(performance.now()); void now; requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  });
  let first;
  let failed;
  try { first = await run(); } catch (e) { failed = String(e.message ?? e).split('\n')[0].slice(0, 90); }
  await page.waitForTimeout(settle);
  const gaps = await page.evaluate(() => {
    const at = window.__frames;
    window.__frames = null;
    at.push(performance.now());
    return at.slice(1).map((t, i) => t - at[i]);
  });
  const max = Math.round(Math.max(...gaps));
  return { max, over: gaps.filter((g) => g > 100).length, ...(typeof first === 'number' && { first: Math.round(first) }), ...(failed && { failed }) };
}

/** Ask for the file as a link in the chat does, and wait until *ready* (in the page). */
const open = (page, name, ready) => page.evaluate(({ path, source }) => new Promise((done, fail) => {
  const isReady = new Function(`return (${source})`)();
  const from = performance.now();
  document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path } }));
  const look = () => {
    if (isReady()) { requestAnimationFrame(() => done(performance.now() - from)); return; }
    if (performance.now() - from > 60_000) { fail(new Error('never ready')); return; }
    requestAnimationFrame(look);
  };
  look();
}), { path: join(home, name), source: ready.toString() });

const wheel = async (page, box, times, by) => {
  const b = await box.boundingBox();
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
  for (let i = 0; i < times; i++) { await page.mouse.wheel(0, by); await page.waitForTimeout(16); }
};
/** The scroll bar dragged to a part of the whole. */
const dragBar = (box) => box.evaluate(async (el) => {
  for (const part of [0.2, 0.5, 0.9, 0.35, 0.36, 0.37]) {
    el.scrollTop = (el.scrollHeight - el.clientHeight) * part;
    await new Promise((r) => setTimeout(r, 120));
  }
});
/** What is in the middle and near both ends of a view: a view that is quick because nothing is
 *  drawn there is no result. */
const drawn = async (page, box, what) => {
  await page.waitForTimeout(150);
  const b = await box.boundingBox();
  const has = await box.evaluate((el, { x, ys }) => {
    if (el.tagName === 'TEXTAREA') return true;
    const texts = ys.map((y) => { const r = document.caretRangeFromPoint?.(x, y) ?? null; const n = r?.startContainer; return !!n && el.contains(n) && n.nodeType === 3 && n.data.trim().length > 0; });
    return el.scrollTop > 0 && texts.filter(Boolean).length >= 2;
  }, { x: b.x + b.width / 2, ys: [0.2, 0.35, 0.5, 0.65, 0.8].map((p) => b.y + b.height * p) });
  if (!has) throw new Error(`nothing drawn after ${what}`);
};
const divider = async (page) => {
  const g = await page.getByTestId('panel-resize-handle').boundingBox();
  const y = g.y + g.height / 2;
  await page.mouse.move(g.x + g.width / 2, y);
  await page.mouse.down();
  for (let i = 1; i <= 24; i++) { await page.mouse.move(g.x + (i <= 12 ? -i : i - 24) * 14, y); await page.waitForTimeout(16); }
  await page.mouse.up();
};

/* ---- what is on screen, asked in the page ---- */
const seen = {
  preview0: () => !!document.querySelector('[data-testid="markdown-preview-box"] h1'),
  // Preview pressed on a file too large for it showed its source under a notice
  anyPreview: () => !!(document.querySelector('[data-testid="markdown-preview-box"] h1') ?? document.querySelector('[data-testid="large-preview-fallback"] pre')),
  text: () => {
    const t = document.querySelector('[data-testid="file-editor-textarea"]');
    return (t?.value.length ?? 0) > 200 || document.querySelectorAll('.cm-line').length > 5 || (document.querySelector('.cm-line')?.textContent.length ?? 0) > 200;
  },
  html: () => !!document.querySelector('iframe'),
  csv: () => document.querySelectorAll('[data-testid="file-viewer-panel"] tbody tr, [data-testid="file-viewer-panel"] [role="row"]').length > 5,
  diff: () => (document.querySelector('[data-testid="diff-view"]')?.textContent.length ?? 0) > 50,
  markdown: () => !!document.querySelector('.cm-line') || [...document.querySelectorAll('[data-testid="markdown-preview-box"] h1')].some((h) => h.textContent !== 'First')
    || !!document.querySelector('[data-testid="file-editor-textarea"]'),
};

async function markdown(page, name, row) {
  row.open = await step(page, () => open(page, name, seen.markdown), 3500);
  row.opensIn = await page.getByTestId('markdown-preview-box').count() ? 'Preview' : 'Edit';
  if (shots) await page.screenshot({ path: join(shots, `${row.engine}-${name}${theme && `-${theme}`}.png`) });
  if (row.opensIn === 'Preview') {
    const box = page.getByTestId('markdown-preview-box');
    row.scroll = await step(page, async () => { await wheel(page, box, 40, 700); await drawn(page, box, 'the wheel'); });
    row.scrollBar = await step(page, async () => { await dragBar(box); await drawn(page, box, 'the scroll bar'); });
    if (name !== 'list.md') row.outline = await step(page, async () => {
      await page.getByTestId('preview-outline-button').click();
      await page.getByTestId('preview-outline-row').last().waitFor();
      await page.waitForTimeout(200);
      await page.keyboard.press('End');
      await page.keyboard.press('Enter');
      if (name !== 'list.md' && name !== 'small.md') await page.getByRole('heading', { name: NEAR_THE_END }).waitFor({ timeout: 8000 });
      if (name !== 'small.md') await drawn(page, box, 'the jump');
    });
    const word = name === 'list.md' ? 'value' : FOUND_ONCE;
    row.find = await step(page, async () => {
      await page.keyboard.press('ControlOrMeta+f');
      for (const c of word) await page.keyboard.type(c);
      await page.getByTestId('search-bar').getByText(/^[1-9]\d* of [1-9]/).waitFor({ timeout: 8000 });
    });
    row.findMany = await step(page, async () => {
      await page.getByTestId('search-input').fill('decision');
      await page.waitForTimeout(1200);
      for (let i = 0; i < 5; i++) { await page.keyboard.press('Enter'); await page.waitForTimeout(80); }
    });
    await page.keyboard.press('Escape');
    row.width = await step(page, async () => { await divider(page); await drawn(page, box, 'the divider'); }, 900);
    await copies(page, box, row);
  } else {
    await edit(page, row);
    row.pressPreview = await step(page, async () => {
      const from = Date.now();
      await page.getByTestId('editor-view-preview').click();
      await page.waitForFunction(seen.anyPreview, null, { timeout: 60_000 });
      return Date.now() - from;
    }, 1500);
  }
}

/** What was copied, by pasting it where nothing takes it. */
async function pasted(page) {
  await page.evaluate(() => {
    window.__pasted = null;
    document.addEventListener('paste', (e) => {
      window.__pasted = { text: e.clipboardData.getData('text/plain'), html: e.clipboardData.getData('text/html').length };
      e.preventDefault();
      e.stopImmediatePropagation();
    }, { capture: true, once: true });
  });
  await page.getByTestId('chat-input').focus();
  await page.keyboard.press('ControlOrMeta+v');
  await page.waitForFunction(() => window.__pasted, null, { timeout: 8000 });
  const { text, html } = await page.evaluate(() => window.__pasted);
  return `${text.length} characters, ${html} of HTML, ends "${text.slice(-20).replace(/\s+/g, ' ')}"`;
}

/** Select all and copy, and the send-out menu's "Copy with formatting". */
async function copies(page, box, row) {
  for (const inApp of ['', 'InApp']) {
    if (inApp) {
      await page.evaluate(() => {
        window.__shell = null;
        window.__TAURI_INTERNALS__ = { invoke: async (command, args) => {
          if (command !== 'copy_rich_to_clipboard') throw new Error('not here');
          window.__shell = JSON.stringify(args).length; // as it is handed over
        } };
      });
    }
    await box.evaluate((el) => { el.scrollTop = 0; });
    await box.locator('h1').first().click();
    row[`selectAll${inApp}`] = await step(page, () => page.keyboard.press('ControlOrMeta+a'));
    row[`copyAll${inApp}`] = await step(page, () => page.keyboard.press('ControlOrMeta+c'), 1500);
    if (!inApp) row.copied = await pasted(page);
    row[`copyFormatted${inApp}`] = await step(page, async () => {
      const from = Date.now();
      await page.getByTestId('send-out').click();
      await page.getByTestId('send-out-copy').click();
      await page.getByText('Copied with its formatting').waitFor({ timeout: 30_000 });
      return Date.now() - from;
    }, 1500);
    if (!inApp) row.copiedFormatted = await pasted(page);
    // the answer goes away by itself; the next one is another
    await page.getByText('Copied with its formatting').waitFor({ state: 'detached', timeout: 12_000 });
  }
  await page.evaluate(() => { delete window.__TAURI_INTERNALS__; });
}

async function edit(page, row) {
  const box = page.getByTestId('long-text').or(page.getByTestId('file-editor-textarea'));
  row.editScroll = await step(page, async () => { await wheel(page, box, 40, 700); await drawn(page, box, 'the wheel'); });
  row.editScrollBar = await step(page, async () => { await dragBar(box); await drawn(page, box, 'the scroll bar'); });
  row.editWidth = await step(page, async () => { await divider(page); await drawn(page, box, 'the divider'); }, 900);
  const b = await box.boundingBox();
  row.editType = await step(page, async () => {
    await page.mouse.click(b.x + b.width / 2, b.y + b.height / 3);
    await page.waitForTimeout(200);
    for (const c of 'typed here') { await page.keyboard.type(c); await page.waitForTimeout(40); }
  });
  row.editEnter = await step(page, async () => {
    for (let i = 0; i < 3; i++) { await page.keyboard.press('Enter'); await page.waitForTimeout(80); }
  });
  row.editFind = await step(page, async () => {
    await page.keyboard.press('ControlOrMeta+f');
    for (const c of 'value') await page.keyboard.type(c);
    await page.waitForTimeout(400);
    for (let i = 0; i < 4; i++) { await page.keyboard.press('Enter'); await page.waitForTimeout(80); }
  });
  row.editFound = (await page.getByTestId('search-bar').getByRole('status').textContent()) ?? '';
}

const rows = [];
for (const engine of engines) {
  const executablePath = process.env[`${engine.toUpperCase()}_BIN`];
  for (const name of Object.keys(all)) {
    if (only.length && !only.includes(name)) continue;
    const browser = await pw[engine].launch(executablePath ? { executablePath } : {});
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, ...(theme && { colorScheme: theme }) });
    const errors = [];
    page.on('pageerror', (e) => errors.push(String(e.message)));
    const row = { engine, name };
    const [before, began] = [waited(), Date.now()];
    try {
      await page.goto(`http://127.0.0.1:${port}/`);
      await page.getByTestId('chat-input').waitFor({ timeout: 30_000 });
      await page.waitForTimeout(3500); // the start's own work is over
      // the first file of a session also opens the Canvas and loads its code: not what is asked here
      await open(page, 'first.md', seen.preview0);
      await page.waitForTimeout(1200);
      row.idle = await step(page, async () => {}, 500);
      if (name.startsWith('changed')) {
        row.open = await step(page, () => open(page, name, seen.markdown), 3500);
        row.changes = await step(page, async () => {
          const from = Date.now();
          await page.getByTestId('editor-view-changes').click({ timeout: 8000 });
          await page.waitForFunction(seen.diff, null, { timeout: 20_000 });
          return Date.now() - from;
        }, 1500);
        const box = page.getByTestId('diff-view');
        if (!row.changes.failed) {
          row.scroll = await step(page, async () => { await wheel(page, box, 40, 700); await drawn(page, box, 'the wheel'); });
          row.scrollBar = await step(page, async () => { await dragBar(box); await drawn(page, box, 'the scroll bar'); });
          row.width = await step(page, () => divider(page), 900);
        }
        if (shots) await page.screenshot({ path: join(shots, `${engine}-${name}${theme && `-${theme}`}.png`) });
      } else if (name.endsWith('.md')) {
        await markdown(page, name, row);
        if (row.opensIn === 'Preview' && !process.argv.includes('--no-edit')) {
          row.toEdit = await step(page, async () => {
            await page.getByTestId('editor-view-source').click();
            await page.waitForFunction(seen.text, null, { timeout: 20_000 });
          }, 1500);
          if (shots) await page.screenshot({ path: join(shots, `${engine}-${name}-edit${theme && `-${theme}`}.png`) });
          await edit(page, row);
        }
      } else if (name.endsWith('.html')) {
        row.open = await step(page, () => open(page, name, seen.html), 3500);
        row.width = await step(page, () => divider(page), 900);
      } else if (name.endsWith('.csv')) {
        row.open = await step(page, () => open(page, name, seen.csv), 2500);
        row.width = await step(page, () => divider(page), 900);
        row.rawText = await step(page, async () => {
          await page.getByRole('button', { name: /raw/i }).first().click();
          await page.waitForTimeout(500);
        }, 1500);
      } else {
        row.open = await step(page, () => open(page, name, seen.text), 2500);
        if (shots) await page.screenshot({ path: join(shots, `${engine}-${name}${theme && `-${theme}`}.png`) });
        await edit(page, row);
      }
    } catch (e) { row.stopped = String(e.message ?? e).split('\n')[0]; }
    if (errors.length) row.errors = [...new Set(errors)].slice(0, 3);
    if (before !== null) row.busy = Math.round((waited() - before) / (Date.now() - began)) / 10;
    rows.push(row);
    await browser.close();
    const cells = Object.entries(row).filter(([, v]) => v && typeof v === 'object' && !Array.isArray(v))
      .map(([k, v]) => `${k} ${v.failed ? `FAILED (${v.failed})` : ''}${v.max}${v.over ? ` (${v.over} over)` : ''}${v.first !== undefined ? ` first ${v.first}` : ''}`);
    console.log(`${engine} ${name}${row.opensIn ? ` [${row.opensIn}]` : ''}${row.editFound ? ` {find in Edit: ${row.editFound}}` : ''}: ${cells.join(' · ')}${row.busy !== undefined ? ` · CPU busy ${row.busy} %` : ''}${row.copied ? ` · copied: ${row.copied}; with formatting: ${row.copiedFormatted}` : ''}${row.stopped ? ` · STOPPED ${row.stopped}` : ''}${row.errors ? ` · ERRORS ${row.errors.join(' | ')}` : ''}`);
  }
}
if (arg('json')) writeFileSync(arg('json'), JSON.stringify(rows, null, 1));
server.close();
