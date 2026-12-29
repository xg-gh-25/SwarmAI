import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { freshTab } from './chat-helpers';

// The repository the chat works in: beside the app's workspace, bound to a Brain by the start
// state (fixtures/bound_repo/seed.py).
// The scripted model (fixtures/model/scripts/not-merged*.yaml) does the rest as an agent does:
// session_worktree create, a script, sed, cp, commits, then session_worktree land.
const PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';

function fillRepo() {
  const data = process.env.SWARM_DATA_DIR;
  expect(data, 'the app target sets SWARM_DATA_DIR').toBeTruthy();
  const repo = join(data!, 'walk-repo');
  rmSync(repo, { recursive: true, force: true });              // both windows walk in one app
  mkdirSync(repo, { recursive: true });
  const git = (...a: string[]) => execFileSync('git', ['-C', repo, ...a]);
  git('init', '-q', '-b', 'main');
  git('config', 'user.name', 'walk');
  git('config', 'user.email', 'walk@example.invalid');
  for (const n of ['one', 'two', 'three']) writeFileSync(join(repo, `${n}.md`), `page ${n}\n`);
  writeFileSync(join(repo, 'README.md'), 'the old words\n');
  git('add', '-A');
  git('commit', '-qm', 'start');
  writeFileSync(join(data!, 'walk.png'), Buffer.from(PNG, 'base64'));
}

test('work a script did in the chat\'s own worktree is under Not merged yet, then under Landed', { tag: '@start:bound-repo' }, async ({ page }) => {
  test.setTimeout(180_000);
  fillRepo();
  const { input } = await freshTab(page);
  const answer = page.getByTestId('turn-result').filter({ visible: true }).last();
  await input.fill('change the pages [fm:not-merged]');
  await input.press('Enter');
  await expect(answer).toContainText('nothing is merged yet', { timeout: 60_000 });
  // the turn's card: every file, though no call named one
  await expect(page.getByTestId('turn-changes').filter({ visible: true }).getByTestId('change-row')).toHaveCount(5);

  const rail = page.getByTestId('canvas-resident-rail');
  if (await rail.isVisible()) await rail.click();
  await page.getByTestId('canvas-tab-changes').click();
  const nav = page.getByTestId('changes-nav');
  const work = nav.getByTestId('changes-unmerged');
  await expect(work).toHaveCount(1);
  await expect(nav).toContainText('Not merged yet');
  await expect(work).toContainText('2 commits · 1 uncommitted');
  await expect(work.getByTestId('changes-commit')).toHaveText([/Add the cover picture$/, /Reword the three pages$/]);
  await expect(work.getByTestId('changes-file')).toHaveCount(5);
  await expect(nav.getByTestId('changes-landing')).toHaveCount(0);

  const readme = work.getByTestId('changes-file').filter({ hasText: 'README.md' });
  await expect(readme.getByTestId('changes-uncommitted')).toBeVisible();
  await readme.click();
  const patch = page.getByTestId('changes-patch');
  await expect(patch).toContainText('-the old words');
  await expect(patch).toContainText('+the new words');
  await work.getByTestId('changes-file').filter({ hasText: 'one.md' }).click();
  await expect(patch).toContainText('+page one, new words');

  await input.fill('merge it [fm:not-merged-land]');
  await input.press('Enter');
  await expect(answer).toContainText('Merged into main.', { timeout: 60_000 });
  await expect(nav.getByTestId('changes-landing')).toHaveCount(1);
  await expect(nav.getByTestId('changes-landing')).toContainText('3 commits');
  await expect(work).toHaveCount(0);
  await expect(page.getByTestId('changes-count')).toHaveText('5');     // the same five files, not ten
});
