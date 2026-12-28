import { test, expect } from '@playwright/test';
import { mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { openRestored } from './chat-helpers';

// The person's own file, written into the app's workspace before the page loads: long enough
// that nothing the walk goes to is in view from the start.
const NAME = 'walk-outline-find.md';
const filler = (part: string) => Array.from({ length: 12 }, (_, i) =>
  `${part}, paragraph ${i + 1}: words enough to take more than one line of a narrow Canvas, so the document is long.`);
const DOC = [
  '# Quarterly review 季度回顾',
  '## North', ...filler('North'), '### Next steps', 'The **harvest** report of the north 收成报告.',
  '```sh\n# not a heading\n```',
  '## South', ...filler('South'), '### Next steps', 'The **harvest** report of the south 收成报告.',
  '## Annex', ...filler('Annex'), '',
].join('\n\n');

test('a heading from the outline, then a word and its next match', { tag: '@start:home' }, async ({ page }, info) => {
  const dataDir = process.env.SWARM_DATA_DIR;
  expect(dataDir, 'the app target sets SWARM_DATA_DIR').toBeTruthy();
  const FOLDER = `00 outline ${info.project.name}`;   // a folder of this run's own, first in the list
  const folder = join(dataDir!, 'SwarmWS', 'Knowledge', FOLDER);
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  writeFileSync(join(folder, NAME), DOC);

  await openRestored(page);
  await page.getByTestId('nav-outputs').click();
  await page.getByTestId('outputs-kind-folders').click();
  const files = page.getByTestId('outputs-folders');
  await files.getByText(FOLDER, { exact: true }).click();
  await files.getByText(NAME, { exact: true }).click();
  const preview = page.getByTestId('markdown-preview-box');
  await expect(preview).toBeVisible();

  // the outline: the second of two headings with the same text, by the keyboard
  await page.getByRole('button', { name: 'Outline', exact: true }).click();
  const outline = page.getByRole('listbox', { name: 'Headings in this document' });
  await expect(outline).toBeInViewport({ ratio: 0.99 });      // WebKit rounds its edge by half a pixel
  await expect(outline).toBeFocused();
  await expect(outline.getByRole('option')).toHaveText([/^Quarterly review/, 'North', 'Next steps', 'South', 'Next steps', 'Annex']);
  const second = preview.getByRole('heading', { name: 'Next steps' }).last();
  await expect(second).not.toBeInViewport();
  for (let i = 0; i < 4; i++) await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect(outline).toHaveCount(0);
  await expect(second).toBeInViewport({ ratio: 1 });
  const under = async () => (await second.boundingBox())!.y - (await preview.boundingBox())!.y;
  await expect.poll(under).toBeGreaterThanOrEqual(0);
  await expect.poll(under).toBeLessThan(30);
  await page.getByRole('button', { name: 'Outline', exact: true }).click();
  await expect(outline.locator('[aria-current="location"]')).toContainText('Next steps');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Outline', exact: true })).toBeFocused();

  // find: a phrase across bold text, from where the reading is, then round to the other one
  await page.keyboard.press('ControlOrMeta+f');
  const bar = page.getByTestId('search-bar');
  await expect(bar).toBeInViewport({ ratio: 1 });
  const field = bar.getByRole('textbox');
  await expect(field).toBeFocused();
  await field.fill('HARVEST report');
  await expect(bar.getByRole('status')).toHaveText('2 of 2');
  const north = preview.getByText('report of the north');
  await expect(north).not.toBeInViewport();
  await field.press('Enter');
  await expect(bar.getByRole('status')).toHaveText('1 of 2');
  await expect(north).toBeInViewport({ ratio: 1 });
  await field.fill('收成报告');
  await expect(bar.getByRole('status')).toHaveText('1 of 2');
  await field.press('Escape');
  await expect(bar).toHaveCount(0);
  await expect(preview).toBeVisible();
});
