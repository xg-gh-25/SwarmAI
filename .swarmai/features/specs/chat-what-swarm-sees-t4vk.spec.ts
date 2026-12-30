import { test, expect } from '@playwright/test';
import { layers, listsTheFiles, openThePanel, readsInTheCanvas, standsByItsButton } from './what-swarm-sees-helpers';

for (const theme of ['light', 'dark']) {
  test(`one list, and everything in it is read in the Canvas (${theme})`, { tag: '@start:known' }, async ({ page }) => {
    await page.addInitScript((t) => localStorage.setItem('theme', t), theme);
    const { button, panel } = await openThePanel(page);
    await expect(page.locator('html')).toHaveClass(new RegExp(`\\b${theme}\\b`));
    await standsByItsButton(page, button);

    // how much, and whether it matters; every file; what is only in this chat
    await expect(panel.getByTestId('sees-verdict')).toContainText(/\d+K\s*tokens before your first word, \d+% of what the model can read at once\. Nothing was cut\. No passwords or keys in it\./);
    await listsTheFiles(page);
    await expect(panel.getByTestId('sees-part-brain')).toContainText('Atlas Brain');
    expect(await panel.getByTestId('sees-body').evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0);

    // a file: read in the Canvas, the panel stays as it is; the next one takes its place
    const strip = page.getByTestId('sees-strip');
    const text = page.getByTestId('markdown-preview-box');
    await readsInTheCanvas(page, panel.getByTestId('sees-part-agent'), 'AGENT.md');
    await expect(strip).toContainText(/What Swarm gets\s*[\d.]+K.*The whole file\s*[\d.]+K/s);
    await expect(strip).toContainText('What every chat needs.');
    await expect(text).toBeVisible();
    const next = await readsInTheCanvas(page, panel.getByTestId('sees-part-soul'), 'SOUL.md');
    expect(next.widthKept).toBe(true);
    await page.keyboard.press('ArrowDown');
    await expect(panel.getByTestId('sees-part-agent')).toHaveAttribute('data-on', 'true');
    await expect(page.getByTestId('canvas-browsing-row')).toContainText('AGENT.md');

    // a file that is not given whole: what Swarm gets, and the whole file
    await readsInTheCanvas(page, panel.getByTestId('sees-part-evolution'), 'EVOLUTION.md');
    await expect(strip).toContainText('The rule of each mistake made more than once, and the titles of the 12 newest others.');
    await expect(page.getByTestId('given-read-only')).toBeVisible();
    await strip.getByTestId('sees-side-file').click();
    await expect(page.getByTestId('editor-view-preview')).toBeVisible();
    await expect(strip.getByTestId('sees-side-file')).toHaveAttribute('aria-pressed', 'true');
    await strip.getByTestId('sees-side-given').click();
    await expect(page.getByTestId('given-read-only')).toBeVisible();

    // something it looked up, with the way to where it is from; its link waits for a click
    const hit = panel.getByTestId('sees-hit').filter({ hasText: 'The export button and the file tree' });
    await readsInTheCanvas(page, hit, 'Looked up for your message');
    await expect(text.getByRole('heading', { name: 'The export button and the file tree' }).first()).toBeInViewport();
    await expect(text).toContainText('it remembers the last one');
    await expect(text.getByRole('button', { name: 'Open the file' }).first()).toBeVisible();
    await expect(text.locator('a[href], img')).toHaveCount(0);

    // a press in the Canvas leaves the panel; Escape closes it from there, and the text stays
    await text.click({ position: { x: 5, y: 5 } });
    await expect(panel).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(panel).toHaveCount(0);
    await expect(page.getByTestId('canvas-browsing-row')).toContainText('Looked up for your message');
    // the way to its file ends in the Canvas too, and a press in the chat closes the panel
    await button.click();
    await text.getByRole('button', { name: 'Open the file' }).first().click();
    await expect(page.getByTestId('canvas-browsing-row')).toHaveAttribute('data-file', /\.md$/);
    await expect(strip).toHaveCount(0);
    await expect(panel).toBeVisible();
    await page.getByTestId('session-tab-bar').click({ position: { x: 5, y: 5 } });
    await expect(panel).toHaveCount(0);
  });
}

test('a word in all of it: counted in each part, stepped through from one part into the next', { tag: '@start:known' }, async ({ page }) => {
  const { button, panel } = await openThePanel(page);
  const height = (await panel.boundingBox())!.height;
  // These words stand only in what the start state made up, so what the product's own files say
  // does not matter
  const find = panel.getByTestId('sees-find');
  await find.fill('export button');
  const looked = panel.getByTestId('sees-part-looked');
  await expect(looked.locator('.sw-count')).toHaveText(/^\d+$/);
  const ink = (part: string) => panel.getByTestId(`sees-part-${part}`).locator('code, span').first().evaluate((e) => getComputedStyle(e).color);
  expect(await ink('identity')).not.toBe(await ink('looked'));            // dimmed: it is not there
  await expect(panel.getByTestId('sees-verdict')).toHaveCount(0);
  expect(Math.abs((await panel.boundingBox())!.height - height)).toBeLessThanOrEqual(1);
  const counts = (await panel.locator('.sw-count').allInnerTexts()).map(Number);
  const [first, all] = [counts[0], counts.reduce((a, b) => a + b, 0)];
  expect(counts.length).toBeGreaterThan(1);

  // Enter goes to the first place, then on; the Canvas says which of all of them it is
  await find.press('Enter');
  const bar = page.getByTestId('search-bar');
  const at = (n: number) => expect(bar.getByRole('status')).toHaveText(`${n} of ${all}`);
  const marked = () => page.evaluate(() => {
    const here = [...((CSS as unknown as { highlights: Map<string, Set<Range>> }).highlights.get('swarm-find-current') ?? [])][0];
    return here ? here.toString().toLowerCase().replace(/\s+/g, ' ') : '';
  });
  await expect(bar).toBeInViewport({ ratio: 1 });
  await expect(looked).toHaveAttribute('data-on', 'true');
  await at(1);
  await expect.poll(marked).toBe('export button');
  for (let n = 2; n <= first; n++) { await find.press('Enter'); await at(n); }
  await find.press('Enter');
  await at(first + 1);
  await expect(looked).not.toHaveAttribute('data-on', 'true');
  await expect.poll(marked).toBe('export button');
  await find.press('Shift+Enter');
  await at(first);
  await expect(looked).toHaveAttribute('data-on', 'true');

  // Escape: the search first and its bar with it, then the panel; the text stays
  await page.keyboard.press('Escape');
  await expect(find).toHaveValue('');
  await expect(bar).toHaveCount(0);
  await expect(panel.getByTestId('sees-verdict')).toBeVisible();
  expect(Math.abs((await panel.boundingBox())!.height - height)).toBeLessThanOrEqual(1);
  await page.keyboard.press('Escape');
  await expect(panel).toHaveCount(0);
  await expect(button).toBeFocused();
  await expect(page.getByTestId('sees-strip')).toBeVisible();
});

test('with the Canvas over the whole row: Escape gives the row back first, and the panel with it', { tag: '@start:known' }, async ({ page }) => {
  const { panel } = await openThePanel(page);
  await panel.getByTestId('sees-part-brain').click();
  // its long paths have no place to break: they break at the edge, and nothing is cut off there
  const text = page.getByTestId('markdown-preview-box');
  await expect(text).toContainText('PRODUCT.md');
  await expect.poll(() => text.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0);
  await page.getByTestId('canvas-full-row-btn').click();
  await expect(panel).toBeHidden();
  await page.getByTestId('markdown-preview-box').click({ position: { x: 5, y: 5 } });
  await page.keyboard.press('Escape');
  await standsByItsButton(page, layers(page));
  await expect(page.getByTestId('sees-strip')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(panel).toHaveCount(0);
  await expect(page.getByTestId('sees-strip')).toBeVisible();
});

// at the app's own zoom (Ctrl +): the panel left its button and was cut off at the window's top
test('at 120% the panel stands by its button and lists every file', { tag: '@start:known' }, async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('swarmai-zoom-level', '1.2'));
  const { button, panel } = await openThePanel(page);
  expect(await page.evaluate(() => document.documentElement.style.zoom)).toBe('1.2');
  await standsByItsButton(page, button);
  await listsTheFiles(page);
  await readsInTheCanvas(page, panel.getByTestId('sees-part-steering'), 'STEERING.md');
  // and it goes on standing there when the zoom changes under it
  await page.keyboard.press('Control+-');
  await expect.poll(() => page.evaluate(() => document.documentElement.style.zoom)).toBe('1.1');
  await standsByItsButton(page, button);
});
