// Draws the README pictures (assets/readme/<name>-<lang>.webp, architecture as .png).
//
//   PLAYWRIGHT=<folder with node_modules/playwright> node draw.mjs [names] [langs]
//   e.g. node draw.mjs hero,cdf en,zh        (default: every picture, both languages)
//
// Each <name>.mjs exports (lang) => html. Every movement is a CSS animation whose
// pattern repeats within LOOP seconds, so the frames are taken by setting the
// animation time, never by recording: the loop has no seam and a redraw is identical.
// Needs img2webp (libwebp). Colours: gold = people, graphite = agents, white = tasks,
// green = knowledge.
import { createRequire } from 'node:module'; import { execFileSync } from 'node:child_process';
import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'; import { fileURLToPath } from 'node:url';
const HERE = path.dirname(fileURLToPath(import.meta.url)), OUT = path.dirname(HERE), LOOP = 6, FPS = 12;
const { chromium } = createRequire(path.join(process.env.PLAYWRIGHT || HERE, 'package.json'))('playwright');
const [names = 'hero,loop,brain,pipeline,swarm-out,cdf,architecture', langs = 'en,zh'] = process.argv.slice(2);
const browser = await chromium.launch();
for (const name of names.split(',')) for (const lang of langs.split(',')) {
  const still = name === 'architecture', html = (await import(`./${name}.mjs`)).default(lang);
  const [, width, height] = html.match(/width="(\d+)" height="(\d+)" viewBox/).map(Number);
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: still ? 1.5 : 1 });
  await page.setContent(html, { waitUntil: 'networkidle' }); await page.evaluate(() => document.fonts.ready);
  const seek = (ms) => page.evaluate((t) => { for (const a of document.getAnimations()) { a.pause(); a.currentTime = t; } }, ms);
  if (still) { await seek(1500); await page.screenshot({ path: path.join(OUT, `${name}-${lang}.png`) }); await page.close(); continue; }
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'readme-')), frames = [];
  for (let i = 0; i < LOOP * FPS; i++) { await seek(i * 1000 / FPS); frames.push(path.join(dir, `${String(i).padStart(3, '0')}.png`)); await page.screenshot({ path: frames.at(-1) }); }
  execFileSync('img2webp', ['-loop', '0', '-min_size', '-kmax', '200', '-kmin', '100', '-lossy', '-q', '76', '-m', '4', '-d', String(Math.round(1000 / FPS)), ...frames, '-o', path.join(OUT, `${name}-${lang}.webp`)]);
  fs.rmSync(dir, { recursive: true }); await page.close(); console.log(name, lang);
}
await browser.close();
