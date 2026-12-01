import { test, expect } from '@playwright/test';

// The Inbox never waits on the Bots (design 2026-12-01-bots-entry §5A): while every
// /api/bots read is held, opening Bots shows the Inbox and its lanes, and the left list
// says the Bots are loading; once they answer, the list shows them (none yet here).
test('the Inbox shows while the Bots are slow to answer', { tag: '@start:home' }, async ({ page }) => {
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => { release = resolve; });
  await page.route('**/api/bots**', async (route) => {
    await held;
    await route.continue();
  });
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  const inbox = page.getByTestId('inbox-overlay');
  await expect(inbox).toBeVisible();
  await expect(inbox).toBeInViewport({ ratio: 1 });
  await expect(page.getByTestId('inbox-lane')).toBeVisible();
  await expect(page.getByTestId('bots-list-loading')).toBeVisible();
  release();
  await expect(page.getByTestId('bots-list-loading')).toBeHidden();
  await expect(page.getByTestId('bots-empty')).toBeVisible();
  await expect(inbox).toBeVisible();
});
