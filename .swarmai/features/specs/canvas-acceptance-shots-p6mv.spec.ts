import { test, expect, type Page } from '@playwright/test';
import { createHash } from 'node:crypto';
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { freshTab, tabList } from './chat-helpers';

// Two Hive runs came back to the chat that sent them, each with files: one changed code (its
// record holds a bundle of commits), one made what it was asked for. The sandbox has no Hive,
// so the walk writes what a pull leaves on this machine: the files in the Brain, the run's
// record, its line in the dispatch log, and the rows of the chat's own record, in the shape
// they had before the app told these pictures apart. Everything after that is the product
// (design docs/design/2026-10-26-artifacts-one-rule.md §2c).
const CODE = 'so_0a1b2c3d4e5f';
const DECK = 'so_5f4e3d2c1b0a';
const TASK = 'Canvas: show what is not merged yet';

async function runsCameBack(page: Page, sid: string) {
  const data = process.env.SWARM_DATA_DIR;
  expect(data, 'the app target sets SWARM_DATA_DIR').toBeTruthy();
  const ws = join(data!, 'SwarmWS');
  const state = join(data!, 'state', 'swarm-out');
  const at = new Date().toISOString();
  const picture = await page.screenshot();
  const rows: Record<string, unknown> = {};
  const back = (run: string, name: string, body: Buffer | string) => {
    const rel = `Projects/Atlas/deliverables/hive/2026-12-29-${run}/Outputs/${run}/${name}`;
    const abs = join(ws, rel);
    mkdirSync(join(abs, '..'), { recursive: true });
    writeFileSync(abs, body);
    rows[abs] = { path: rel, absolutePath: abs, kind: 'content', firstAt: at, lastAt: at, writes: 1, deleted: false };
  };
  back(CODE, 'after/changes-regular.png', picture);
  back(CODE, 'before/changes-regular.png', picture);
  back(CODE, 'report.html', '<!doctype html><title>What was built</title><h1>What was built</h1>');
  back(DECK, 'cover-idea.png', picture);
  const record = (run: string, entries: object[]) => {
    mkdirSync(join(state, 'records', run), { recursive: true });
    writeFileSync(join(state, 'records', run, 'manifest.jsonl'), entries.map((e) => JSON.stringify(e)).join('\n') + '\n');
  };
  record(CODE, [{ seq: 1, kind: 'bundle', key: '0123456789abcdef', at }, { seq: 2, kind: 'turn', at }]);
  record(DECK, [{ seq: 1, kind: 'turn', at }]);
  const sent = (run: string, title: string) => JSON.stringify({ dispatch_id: run, title, hive_id: 'walk', hive: 'walk',
    session_id: `walk-${run}`, sent_at: '2026-12-29T03:00:00Z', dispatched_from: sid, project_agent: { brain: 'Atlas' } });
  writeFileSync(join(state, 'dispatches.jsonl'), `${sent(CODE, TASK)}\n${sent(DECK, 'Ideas for a cover')}\n`);
  mkdirSync(join(state, 'settle'), { recursive: true });
  for (const run of [CODE, DECK]) {
    writeFileSync(join(state, 'settle', `${run}.json`), JSON.stringify({ settled: { outcome: 'passed', at },
      ...(run === CODE && { code_landed_at: at }) }));
  }
  mkdirSync(join(data!, 'state', 'canvas_sessions'), { recursive: true });
  writeFileSync(join(data!, 'state', 'canvas_sessions', `${sid}.json`), JSON.stringify({ version: 1, rows, backfilled: true }));
}

/** The chat also checked features in eight repositories (as canvas-feature-checks-w3nq writes
 *  it): enough above the screenshots that they start below the visible part of the list. */
function checkedElsewhere(sid: string) {
  const session = createHash('sha256').update(sid).digest('hex').slice(0, 12);
  for (let i = 1; i <= 8; i++) {
    const dir = join(process.env.SWARM_DATA_DIR!, 'feature_map', 'SwarmAI', `repo${i}`);
    mkdirSync(dir, { recursive: true });
    writeFileSync(join(dir, 'ledger.jsonl'), `${JSON.stringify({ at: new Date().toISOString(), feature: 'home-opens-a1b2', walk: 'opens',
      project: 'regular', key: 'home-opens-a1b2::opens::regular', hash: 'h1', commit: 'abcdef0123456789', clean: true, code_tree: null,
      checkout: `/checkouts/repo${i}`, trigger: 'replay', run: null, result: 'pass', reason: '', duration_s: 1, evidence: '', evidence_files: [], session })}\n`);
  }
}

/** What the cleanup leaves 7 days after the change was accepted, and the run's record gone as it
 *  is after 30: the pictures removed, the note beside the report that says what they were, and in
 *  the settle record that they were cleared (backend/core/hive_evidence; its own tests run the
 *  cleanup itself). */
function cleared() {
  const data = process.env.SWARM_DATA_DIR!;
  const folder = join(data, 'SwarmWS', 'Projects', 'Atlas', 'deliverables', 'hive', `2026-12-29-${CODE}`);
  for (const when of ['after', 'before']) rmSync(join(folder, 'Outputs', CODE, when), { recursive: true });
  rmSync(join(data, 'state', 'swarm-out', 'records', CODE), { recursive: true });
  const pictures = ['after', 'before'].map((when) => `Outputs/${CODE}/${when}/changes-regular.png`);
  writeFileSync(join(folder, '.acceptance.json'), JSON.stringify({ run: CODE, title: TASK,
    pictures: Object.fromEntries(pictures.map((p) => [p, '0'.repeat(64)])) }));
  const settle = join(data, 'state', 'swarm-out', 'settle', `${CODE}.json`);
  writeFileSync(settle, JSON.stringify({ ...JSON.parse(readFileSync(settle, 'utf8')), cleared_screenshots: pictures }));
}

test('pictures that came back with a code change are its acceptance screenshots, under Changes', { tag: '@start:chat' }, async ({ page, request }) => {
  test.setTimeout(150_000);
  const { input } = await freshTab(page);
  await input.fill('acceptance pictures walk [fm:hello]');
  await input.press('Enter');
  await expect(page.getByTestId('turn-answer').filter({ visible: true }).last())
    .toContainText('Hello from the scripted model.', { timeout: 60_000 });
  const sessions = await (await request.get(`${process.env.VITE_API_URL}/api/chat/sessions?limit=20`)).json() as { id: string; title?: string }[];
  const sid = sessions.find((s) => (s.title ?? '').includes('acceptance pictures walk'))?.id;
  expect(sid).toBeTruthy();
  await runsCameBack(page, sid!);
  checkedElsewhere(sid!);

  await page.reload();                                          // the app starts again
  const mine = tabList(page).filter({ hasText: 'acceptance pictures walk' }).last();
  await mine.click();
  await expect(mine).toHaveAttribute('aria-selected', 'true');
  const rail = page.getByTestId('canvas-resident-rail');
  if (await rail.isVisible()) await rail.click();

  // Artifacts: the report, and the picture that was asked for
  const rows = page.getByTestId('canvas-output-row').filter({ visible: true });
  await expect(rows).toHaveCount(2);
  await expect(rows.filter({ hasText: 'What was built' })).toHaveCount(1);
  await expect(rows.filter({ hasText: /cover idea/i })).toHaveCount(1);

  await page.getByTestId('canvas-tab-changes').click();
  const nav = page.getByTestId('changes-nav');
  await expect(nav.getByTestId('changes-acceptance-section')).toHaveText('Acceptance screenshots 2');
  await expect(nav.getByTestId('changes-acceptance-note')).toContainText('evidence, not finished work');
  const run = nav.getByTestId('changes-acceptance-run');
  await expect(run).toHaveCount(1);
  // a long list above them: the top line has their count and goes to them
  await expect(run).not.toBeInViewport();
  const jump = nav.getByTestId('changes-to-acceptance');
  await expect(jump).toBeInViewport({ ratio: 1 });
  await jump.click();
  await expect(run.getByTestId('changes-acceptance-picture').first()).toBeInViewport({ ratio: 1 });
  await expect(run).toContainText(TASK);
  await expect(run.getByTestId('changes-acceptance-merged')).toHaveText('merged');
  await expect(run).not.toContainText('so_');
  await expect(page.getByTestId('changes-count')).toHaveCount(0);        // no changed file

  await run.getByTestId('changes-acceptance-picture').filter({ hasText: 'before' }).click();
  const detail = page.getByTestId('changes-detail');
  await expect(detail.getByTestId('changes-detail-title')).toContainText('before/changes-regular.png');
  await expect(detail.getByTestId('changes-detail-title')).toContainText(TASK);
  const picture = detail.getByTestId('changes-picture');
  await expect.poll(() => picture.evaluate((e) => (e as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
  const [shown, room] = [await picture.boundingBox(), await detail.boundingBox()];
  expect(shown!.width).toBeLessThanOrEqual(room!.width);
  expect(shown!.width).toBeGreaterThan(room!.width * 0.9);

  // a click opens it in the viewer, to zoom; it is only looked at, never an output of the chat
  await detail.getByTestId('changes-picture-open').click();
  await expect(page.getByTestId('image-stage').filter({ visible: true })).toBeVisible();
  await expect(page.getByTestId('canvas-tab-artifacts')).toContainText('2');

  // later they are cleared: the run stays under Changes and says so, the report is untouched
  cleared();
  await page.getByTestId('canvas-tab-changes').click();
  await page.getByTestId('canvas-changes-refresh').click();
  await expect(run.getByTestId('changes-acceptance-cleared')).toHaveText('Screenshots cleared');
  await expect(run).toContainText(TASK);
  await expect(run.getByTestId('changes-acceptance-picture')).toHaveCount(0);
  await page.getByTestId('canvas-tab-artifacts').click();
  await expect(rows).toHaveCount(2);
  await expect(rows.filter({ hasText: 'What was built' })).toHaveCount(1);
});
