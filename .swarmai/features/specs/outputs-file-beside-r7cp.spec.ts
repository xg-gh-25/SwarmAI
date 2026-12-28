import { test, expect, type Locator, type Page } from '@playwright/test';
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

// Opening a file used to close the page it was opened from (docs/design/2026-12-27-places.md).
// The files are real, in the sandbox's own workspace; only the list of outputs is given, so
// the walk does not depend on when the background fill of a fresh workspace has run.
const FILES = Array.from({ length: 24 }, (_, i) => ({ path: `Knowledge/Reports/walk-${i}.md`, title: `Walk report ${i}` }));
/** the first row of its folder (newest first), so a short tree has it on screen */
const IN_TREE = '2099-12-31-walk.md';

/** A file of the computer dragged onto *to* and let go. */
async function dropFile(page: Page, to: Locator, name: string) {
  const dataTransfer = await page.evaluateHandle((n) => { const d = new DataTransfer(); d.items.add(new File(['dropped'], n, { type: 'text/plain' })); return d; }, name);
  for (const type of ['dragenter', 'dragover', 'drop']) await to.dispatchEvent(type, { dataTransfer });
}

async function openOutputs(page: Page) {
  const ws = join(process.env.SWARM_DATA_DIR!, 'SwarmWS');
  mkdirSync(join(ws, 'Knowledge/Reports'), { recursive: true });
  for (const f of FILES) writeFileSync(join(ws, f.path), `# ${f.title}\n\nWhat it says.\n`);
  mkdirSync(join(ws, 'Knowledge/Designs'), { recursive: true });
  writeFileSync(join(ws, 'Knowledge/Designs', IN_TREE), '# Found in the tree\n');
  await page.route((u) => u.pathname.endsWith('/api/artifacts/products'), (r) => r.fulfill({ status: 200, contentType: 'application/json',
    body: JSON.stringify(FILES.map((f, i) => { const at = new Date(Date.now() - i * 60_000).toISOString();
      return { path: f.path, role: 'Deliverables', kind: 'content', gitignored: false, firstProduced: at, lastTouched: at, displayLabel: '', starred: false, title: f.title }; })) }));
  await page.goto('/');
  await page.getByTestId('nav-outputs').click();
  await expect(page.getByTestId('outputs-view').getByTestId('place-title')).toHaveText(/made/);
}

test('a card opens its file beside the page; Down walks on, Escape brings the page back as it was', { tag: '@start:home' }, async ({ page }) => {
  await openOutputs(page);
  const work = page.locator('.page-row-page .pl-work');
  await expect(page.getByTestId('outputs-large')).toBeVisible();
  const half = await page.evaluate(() => window.innerHeight / 2);
  expect((await page.getByTestId('outputs-large').boundingBox())!.height).toBeLessThanOrEqual(half + 1);
  const card = (n: number) => page.locator(`[data-testid="outputs-card"][data-key="Knowledge/Reports/walk-${n}"] [data-testid="outputs-open"]`);
  await card(17).scrollIntoViewIfNeeded();
  const before = await work.evaluate((e) => e.scrollTop);
  expect(before).toBeGreaterThan(0);
  await card(17).click();
  const file = page.getByTestId('page-file');
  await expect(file.getByRole('heading', { name: 'Walk report 17' })).toBeVisible();
  await expect(page.getByTestId('outputs-page')).toBeVisible();
  await expect(card(17)).toBeInViewport();
  await page.keyboard.press('ArrowDown');
  await expect(file.getByRole('heading', { name: 'Walk report 18' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(file).toHaveCount(0);
  await expect(page.getByTestId('outputs-page')).toBeVisible();
  expect(Math.abs(await work.evaluate((e) => e.scrollTop) - before)).toBeLessThan(3);
});

test('decks and videos, and by folder, are views of the page; a file of the tree opens beside it', { tag: '@start:home' }, async ({ page }) => {
  await openOutputs(page);
  await page.getByTestId('outputs-kind-deck').click();
  await expect(page.getByTestId('outputs-view')).toHaveAttribute('data-view', 'pollinate');
  await page.getByTestId('outputs-kind-folders').click();
  const tree = page.getByTestId('outputs-folders');
  // other walks leave folders in the same workspace, and in a small window the list draws only what is in view
  await page.getByPlaceholder('Filter loaded files').fill('Designs');
  await tree.getByText('Designs', { exact: true }).click();
  await page.getByPlaceholder('Filter loaded files').fill(IN_TREE);
  await tree.getByText(IN_TREE, { exact: true }).click();
  await expect(page.getByTestId('page-file').getByRole('heading', { name: 'Found in the tree' })).toBeVisible();
  await expect(tree).toBeVisible();
});

test('files of the computer go into a folder, by the button and by dropping them on it', { tag: '@start:home' }, async ({ page }) => {
  await openOutputs(page);
  const folder = join(process.env.SWARM_DATA_DIR!, 'SwarmWS', 'Knowledge/Designs');
  for (const n of ['0 added.pdf', '0 added-1.pdf', '0 dropped.txt']) rmSync(join(folder, n), { force: true });
  await page.getByTestId('outputs-kind-folders').click();
  const tree = page.getByTestId('outputs-folders');
  const row = tree.getByTestId('tree-row').filter({ has: page.getByText('Designs', { exact: true }) });
  await row.click();
  const add = tree.getByTestId('explorer-add-files');
  await expect(add).toHaveText(/Add files to Designs/);

  const bytes = Buffer.from([37, 80, 68, 70, 0, 255, 13, 10, 1]);
  for (const kept of ['0 added.pdf', '0 added-1.pdf']) {
    const asked = page.waitForEvent('filechooser');
    await add.click();
    await (await asked).setFiles({ name: '0 added.pdf', mimeType: 'application/pdf', buffer: bytes });
    await expect(tree.getByText(kept, { exact: true })).toBeInViewport();
    expect(readFileSync(join(folder, kept)).equals(bytes)).toBe(true);
    await expect(add).toHaveText(/Add files to Designs/);       // the new file is selected: the same folder
  }

  await dropFile(page, row, '0 dropped.txt');
  await expect(tree.getByText('0 dropped.txt', { exact: true })).toBeInViewport();
  expect(existsSync(join(folder, '0 dropped.txt'))).toBe(true);
});

test('a file dropped on the message box is attached once; one that misses on Outputs goes nowhere', { tag: '@start:home' }, async ({ page }) => {
  await openOutputs(page);
  await dropFile(page, page.getByTestId('outputs-view').getByTestId('place-title'), 'missed.txt');
  await expect(page.getByTestId('drop-overlay')).toHaveCount(0);
  await page.getByTestId('back-to-chats').click();
  const box = page.getByTestId('chat-input');
  await expect(box).toBeVisible();
  await dropFile(page, box, 'given.txt');
  await expect(page.getByText('given.txt')).toHaveCount(1);
  await expect(page.getByText('missed.txt')).toHaveCount(0);
  await expect(page.getByTestId('drop-overlay')).toHaveCount(0);
});
