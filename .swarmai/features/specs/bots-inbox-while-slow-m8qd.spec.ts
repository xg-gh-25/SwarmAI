import { test, expect } from '@playwright/test';

// The Inbox never waits on the Bots (design 2026-12-27-bots-redesign): while every
// /api/bots read is held, Bots lists the Inbox and opens it, and says the Bots are loading.
test('the Inbox shows while the Bots are slow to answer', { tag: '@start:home' }, async ({ page }) => {
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => { release = resolve; });
  await page.route('**/api/bots**', async (route) => {
    await held;
    await route.continue();
  });
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  await expect(page.getByTestId('bots-overlay')).toBeInViewport({ ratio: 1 });
  await expect(page.getByTestId('bots-list-loading')).toBeVisible();
  await page.getByTestId('bots-item-inbox').click();
  // no channel yet in this start state: its page says how to connect one
  await expect(page.getByTestId('inbox-add-channels')).toBeVisible();
  release();
  await expect(page.getByTestId('bots-list-loading')).toBeHidden();
  await expect(page.getByTestId('bots-item-:jobs')).toBeVisible();
});
