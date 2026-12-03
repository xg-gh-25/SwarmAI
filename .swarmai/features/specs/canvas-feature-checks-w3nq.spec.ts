import { test, expect } from '@playwright/test';
import { createHash } from 'node:crypto';
import { appendFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { freshTab, tabList } from './chat-helpers';

// A native session's Feature Map replay, as `scripts.feature_map replay` records it: a
// ledger line under the app data folder carrying the session's 12-hex key (sha256 of its
// id; a ledger never holds the raw id) and its end screenshot in the ledger's evidence
// folder. The sandbox cannot replay inside a replay, so the walk writes that record
// itself; everything after it is the product: the backend's session view, the Changes
// payload, the Canvas Changes tab (design
// docs/design/2026-12-03-feature-map-evidence-retention-and-native-review.md §5.2-§5.3).
const PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
const FEATURE = 'home-opens-a1b2';

function recordReplay(sid: string) {
  const dataDir = process.env.SWARM_DATA_DIR;
  expect(dataDir, 'the app target sets SWARM_DATA_DIR').toBeTruthy();
  const repoDir = join(dataDir!, 'feature_map', 'SwarmAI', 'walkrepo');
  const shot = join(repoDir, 'evidence', 'walk-l1', '0-test-finished-1.png');
  mkdirSync(join(repoDir, 'evidence', 'walk-l1'), { recursive: true });
  writeFileSync(shot, Buffer.from(PNG, 'base64'));
  const line = (session: string, project: string, result: string, files: string[]) => JSON.stringify({
    at: new Date().toISOString(), feature: FEATURE, walk: 'opens', project,
    key: `${FEATURE}::opens::${project}`, hash: 'h1', commit: 'abcdef0123456789', clean: false,
    code_tree: null, checkout: '/checkouts/walkrepo', trigger: 'replay', run: null, result,
    reason: '', duration_s: 1.0, evidence: files.length ? join(repoDir, 'evidence', 'walk-l1') : '',
    evidence_files: files, session,
  });
  const key = createHash('sha256').update(sid).digest('hex').slice(0, 12);
  appendFileSync(join(repoDir, 'ledger.jsonl'), [
    line(key, 'regular', 'pass', [shot]),
    line(key, 'compact', 'fail', []),
    line('0123456789ab', 'regular', 'fail', []),          // another session's: not shown here
  ].join('\n') + '\n');
}

test('a native session\'s replay shows in its Canvas Changes tab', { tag: '@start:chat' }, async ({ page, request }) => {
  test.setTimeout(150_000);
  const { input } = await freshTab(page);
  await input.fill('feature checks walk [fm:hello]');
  await input.press('Enter');
  await expect(page.getByTestId('turn-answer').filter({ visible: true }).last())
    .toContainText('Hello from the scripted model.', { timeout: 60_000 });
  const sessions = await (await request.get(`${process.env.VITE_API_URL}/api/chat/sessions?limit=20`)).json();
  const sid = (sessions as { id: string; title?: string }[]).find((s) => (s.title ?? '').includes('feature checks walk'))?.id
    ?? (sessions as { id: string }[])[0].id;
  expect(sid).toBeTruthy();
  recordReplay(sid);

  const mine = tabList(page).filter({ hasText: 'feature checks walk' }).last();
  await mine.click();
  await expect(mine).toHaveAttribute('aria-selected', 'true');
  const rail = page.getByTestId('canvas-resident-rail');
  if (await rail.isVisible()) await rail.click();
  await page.getByTestId('canvas-tab-changes').click();        // opening the tab reads Changes again

  const nav = page.getByTestId('changes-nav');
  await expect(nav.getByTestId('changes-feature-section')).toHaveText('Feature checks');
  const repo = nav.getByTestId('changes-feature-repo');
  await expect(repo).toHaveCount(1);
  await expect(repo).toContainText('walkrepo');
  await expect(repo.getByTestId('changes-feature-counts')).toHaveText('✓ 1✗ 1~ 0');
  // the session was created in this app run and committed nothing: nothing is left to
  // replay, and that is known (no "not known" chip, no "N not replayed")
  await expect(repo.getByTestId('changes-feature-missing-unknown')).toHaveCount(0);
  await expect(repo.getByTestId('changes-feature-missing')).toHaveCount(0);
  // the failed walk shows next to the tab's badge
  await expect(page.getByTestId('changes-feature-fails')).toHaveText('✗ 1');
  await repo.click();

  const detail = page.getByTestId('changes-detail');
  const box = detail.getByTestId('pipeline-card-feature-checks');
  await expect(box).toBeVisible();
  const rows = box.getByTestId('pipeline-card-feature-row');
  await expect(rows).toHaveCount(2);                            // the other session's line is not one
  const passed = rows.filter({ hasText: 'regular' });
  await expect(passed.getByTestId('pipeline-card-feature-result'))
    .toContainText(`${FEATURE} · opens`);
  await expect(passed.getByTestId('pipeline-card-feature-result'))
    .toContainText('regular · abcdef012 · uncommitted changes');
  await expect(passed.getByTestId('pipeline-card-feature-shot')).toContainText('0-test-finished-1.png');
  await expect(box).not.toContainText('listed only');               // native work has no gate
  await expect(detail.getByTestId('changes-feature-unknown-note')).toHaveCount(0);
});
