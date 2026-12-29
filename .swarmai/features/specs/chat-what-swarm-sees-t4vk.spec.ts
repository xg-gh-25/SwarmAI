import { test, expect } from '@playwright/test';
import { freshTab } from './chat-helpers';
import { listsTheFiles, standsByItsButton } from './what-swarm-sees-helpers';

for (const theme of ['light', 'dark']) {
  test(`the panel, something it looked up, a word in all of it (${theme})`, { tag: '@start:known' }, async ({ page }) => {
    await page.addInitScript((t) => localStorage.setItem('theme', t), theme);
    const { input } = await freshTab(page);
    await expect(page.locator('html')).toHaveClass(new RegExp(`\\b${theme}\\b`));
    await input.fill('Where should the export button go in Atlas, next to the file tree? [fm:hello]');
    await input.press('Enter');
    await expect(page.getByText('Hello from the scripted model.').filter({ visible: true }).last()).toBeVisible({ timeout: 60_000 });

    const button = page.getByRole('button', { name: 'What Swarm sees in this chat' }).filter({ visible: true });
    await button.click();
    const panel = page.getByTestId('sees-panel');
    await standsByItsButton(page, button);

    // how much, and whether it matters
    await expect(panel.getByTestId('sees-verdict')).toContainText(/\d+K\s*tokens before your first word, \d+% of what the model can read at once\. Nothing was cut\./);
    await expect(panel.getByTestId('sees-safety')).toContainText('No passwords or keys in it.');
    // what is only in this chat, what is in every chat
    await expect(panel.getByTestId('sees-part-brain')).toContainText('Atlas Brain');
    await expect(panel.getByTestId('sees-part-mcp')).toContainText('2 tools');
    for (const name of ['Judgment and character', 'Your rules', 'Memory']) await expect(panel.getByText(name, { exact: true })).toBeAttached();
    // nothing is cut off at the side, and the last group is reached by scrolling
    const body = panel.getByTestId('sees-body');
    expect(await body.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0);
    await panel.getByTestId('sees-group-learned').scrollIntoViewIfNeeded();
    await expect(panel.getByTestId('sees-group-learned')).toBeInViewport({ ratio: 1 });
    await listsTheFiles(page);

    // something it looked up, read where it stands among the others
    const hit = panel.getByTestId('sees-hit').filter({ hasText: 'The export button and the file tree' });
    await expect(hit).toContainText('Library · design');
    await hit.click();
    const reader = page.getByTestId('sees-reader');
    await expect(reader).toBeInViewport({ ratio: 1 });
    const opened = reader.locator('.sw-hit[data-on]');
    await expect(opened).toContainText('it remembers the last one');
    await expect(opened).toBeInViewport();
    await expect(opened.getByRole('button', { name: 'Open the file' })).toBeVisible();
    // the link in that document is its words and its address, and goes nowhere
    await expect(opened).toContainText('link (https://example.com/export)');
    await expect(reader.locator('a')).toHaveCount(0);

    // a word that is not in the part being read: the first part that has it, marked and counted
    await reader.getByTestId('sees-find').fill('rationalizations');
    await expect(reader.getByTestId('sees-read-soul')).toHaveAttribute('aria-current', 'true');
    await expect(reader.getByTestId('sees-read-soul').locator('.sw-found-count')).toHaveText(/^\d+$/);
    await expect(reader.locator('mark').first()).toBeInViewport();
    await expect(reader.locator('mark').first()).toHaveText('rationalizations');
    await expect(reader.getByTestId('sees-read-identity')).toHaveCSS('opacity', '0.5');

    // Enter goes on to the next place of a word. These words stand only in what the start state
    // made up, so what the product's own files say does not matter
    await reader.getByTestId('sees-find').fill('export button');
    const here = reader.locator('mark[data-here]');
    await expect(here).toHaveText(/^export button$/i);
    const place = () => reader.getByTestId('sees-text').evaluate((text) =>
      `${text.getAttribute('aria-label')} ${Array.from(text.querySelectorAll('mark')).findIndex((m) => m.hasAttribute('data-here'))}`);
    expect(await place()).toBe('Looked up for your message 0');
    await reader.getByTestId('sees-find').press('Enter');
    await expect.poll(place).toBe('Looked up for your message 1');
    await expect(here).toBeInViewport();

    await page.keyboard.press('Escape');
    await expect(reader).toHaveCount(0);
    await expect(panel).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(panel).toHaveCount(0);
    await expect(button).toBeFocused();
  });
}

// at the app's own zoom (Ctrl +): the panel left its button and was cut off at the window's top
test('at 120% the panel stands by its button and lists every file', { tag: '@start:known' }, async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('swarmai-zoom-level', '1.2'));
  const { input } = await freshTab(page);
  expect(await page.evaluate(() => document.documentElement.style.zoom)).toBe('1.2');
  await input.fill('Where should the export button go in Atlas? [fm:hello]');
  await input.press('Enter');
  await expect(page.getByText('Hello from the scripted model.').filter({ visible: true }).last()).toBeVisible({ timeout: 60_000 });
  const button = page.getByRole('button', { name: 'What Swarm sees in this chat' }).filter({ visible: true });
  await button.click();
  await standsByItsButton(page, button);
  await listsTheFiles(page);
  // and it goes on standing there when the zoom changes under it
  await page.keyboard.press('Control+-');
  await expect.poll(() => page.evaluate(() => document.documentElement.style.zoom)).toBe('1.1');
  await standsByItsButton(page, button);
});
