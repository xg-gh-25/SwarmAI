import { test, expect } from '@playwright/test';
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { openRestored } from './chat-helpers';

// The document is the person's own file: written into the app's workspace before the page
// loads, and read back from the disk at the end (the page's word for it is not enough).
const NAME = 'walk-edit-in-place.md';
const DOC = [
  '---', 'title: Walk', '---', '',
  '# Weekly notes 周报', '',
  'The first paragraph has a wrod to fix.  ', 'Its second line stays as it is.', '',
  '- one', '- two', '',
  '最后一段不动。', '',
].join('\r\n');

test('a word is fixed where it is read, and undone', { tag: '@start:home' }, async ({ page }, info) => {
  const dataDir = process.env.SWARM_DATA_DIR;
  expect(dataDir, 'the app target sets SWARM_DATA_DIR').toBeTruthy();
  // a folder of this run's own, first in the list: a save keeps copies of a note beside it,
  // and an earlier run's would move the rows under the pointer
  const FOLDER = `00 walk ${info.project.name}`;
  const folder = join(dataDir!, 'SwarmWS', 'Knowledge', FOLDER);
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  const file = join(folder, NAME);
  writeFileSync(file, DOC);
  const disk = () => readFileSync(file, 'utf8');

  await openRestored(page);
  await page.getByTestId('nav-outputs').click();
  await page.getByTestId('outputs-kind-folders').click();
  const files = page.getByTestId('outputs-folders');
  await files.getByTestId('workspace-refresh').click();      // the folder was made behind the app's back: its list may be seconds old
  await files.getByText(FOLDER, { exact: true }).click();
  await files.getByText(NAME, { exact: true }).click();

  const preview = page.getByTestId('markdown-preview-box');
  await expect(preview).toBeVisible();
  const paragraph = preview.getByText('The first paragraph has a wrod to fix.');
  await paragraph.dblclick();
  const box = page.getByRole('textbox', { name: 'Edit this part (Markdown source)' });
  await expect(box).toBeFocused();
  await expect(box).toBeInViewport({ ratio: 1 });
  await expect(box).toHaveValue('The first paragraph has a wrod to fix.  \nIts second line stays as it is.');
  await box.fill('The first paragraph has a word to fix.  \nIts second line stays as it is.');
  await page.getByTestId('markdown-preview-box').getByText('最后一段不动。').click();   // leaving it saves
  await expect(box).toHaveCount(0);

  const bar = page.getByTestId('block-edit-changed');
  await expect(bar).toBeInViewport({ ratio: 1 });
  await expect(preview).toContainText('has a word to fix');
  expect(disk()).toBe(DOC.replace('wrod', 'word'));       // that word, and not one other byte
  await bar.getByRole('button', { name: 'Undo' }).click();
  await expect(preview).toContainText('has a wrod to fix');
  await expect.poll(disk).toBe(DOC);
});
