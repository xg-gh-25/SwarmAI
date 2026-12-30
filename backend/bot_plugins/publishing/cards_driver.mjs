// Draws a note's pages (bot_plugins/publishing/cards.py). argv: the pinned Playwright's address. stdin: JSON
// {pages: [html], width, height, scale, sizes}. Writes 01.png, 02.png, … into its own folder and
// {"problem", "card"} to stdout. Exit 0: drawn, or a card is refused; 1: it failed (stderr).
import cp from 'node:child_process';
import fs from 'node:fs/promises';

// Playwright starts Chromium as the leader of a process group of its own; it stays in this one,
// which the caller ends as a whole.
const spawn = cp.spawn;
cp.spawn = (file, args, options) => spawn(file, args, { ...options, detached: false });

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const { pages, width, height, scale, sizes } = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const PAGE = 'http://page.invalid/';
const POLICY = "default-src 'none'; style-src 'unsafe-inline'; form-action 'none'";

// Whether a character has no font here: it is then drawn as the same box as a code point that can
// have none (both as nothing at all where the machine has no font).
const missing = () => {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 64;
  const g = canvas.getContext('2d', { willReadFrequently: true });
  g.font = `700 32px ${getComputedStyle(document.body).fontFamily}`;
  g.textBaseline = 'middle';
  const ink = (ch) => {
    g.clearRect(0, 0, 64, 64);
    g.fillText(ch, 8, 32);
    return g.getImageData(0, 0, 64, 64).data.filter((_, i) => i % 4 === 3).join('');
  };
  const box = ink('\u{10FFFF}');
  return [...new Set(document.querySelector('.c').textContent)].some((ch) =>
    !/[\p{White_Space}\p{Default_Ignorable_Code_Point}]/u.test(ch) && ink(ch) === box);
};
// Whether everything stands above the foot and inside the right edge at type size k.
const fits = (k) => {
  document.documentElement.style.setProperty('--k', k);
  const page = document.querySelector('.c').getBoundingClientRect();
  return [...document.querySelectorAll('#b *')].every((el) => {
    const r = el.getBoundingClientRect();
    return r.bottom <= page.bottom - 46 && r.right <= page.right - 20
      && !(el.clientWidth && el.scrollWidth > el.clientWidth + 2);
  });
};

let browser;
let code = 1;
try {
  const { chromium } = await import(process.argv[2]);
  browser = await chromium.launch({
    timeout: 60_000,
    handleSIGINT: false, handleSIGTERM: false, handleSIGHUP: false,
    chromiumSandbox: true,
    proxy: { server: 'http://page.invalid:1', bypass: '<-loopback>' },
    args: ['--host-resolver-rules=MAP * ~NOTFOUND',
           '--force-webrtc-ip-handling-policy=disable_non_proxied_udp'],
  });
  const context = await browser.newContext({
    viewport: { width, height }, deviceScaleFactor: scale, serviceWorkers: 'block',
    acceptDownloads: false, permissions: [], colorScheme: 'light',
  });
  let body = null;
  await context.route(() => true, (route) => {
    if (body === null || route.request().url() !== PAGE) return route.abort('aborted');
    const html = body;
    body = null;
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: html,
                           headers: { 'Content-Security-Policy': POLICY } });
  });
  const page = await context.newPage();
  let refused = { problem: '', card: 0 };
  for (const [i, html] of pages.entries()) {
    body = html;
    await page.goto(PAGE, { waitUntil: 'load', timeout: 15_000 });
    let problem = await page.evaluate(missing) ? 'glyph_missing' : 'card_too_long';
    for (const k of problem === 'glyph_missing' ? [] : sizes) {
      if (await page.evaluate(fits, k)) { problem = ''; break; }
    }
    if (problem) { refused = { problem, card: i + 1 }; break; }
    await fs.writeFile(`${String(i + 1).padStart(2, '0')}.png`,
                       await page.screenshot({ animations: 'disabled', timeout: 15_000 }));
  }
  await new Promise((resolve) => process.stdout.write(JSON.stringify(refused), resolve));
  code = 0;
} catch (err) {
  console.error(String((err && err.message) || err));
}
if (browser) {
  await Promise.race([browser.close().catch(() => {}), new Promise((resolve) => setTimeout(resolve, 3000))]);
}
process.exit(code);
