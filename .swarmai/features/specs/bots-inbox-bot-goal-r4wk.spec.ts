import { test, expect } from '@playwright/test';

// A new user's Inbox Bot (made from its template, as connecting the first conversation
// channel makes it: the `inbox-bot` start state) runs without the person writing a goal:
// it works to its template's own goal, comes online after the start, and the person can
// still write their own goal in Settings (design 2026-12-14-bots-restart-reconcile D1, O2).
// Both viewport projects run against one backend, so only the first (regular) writes the
// goal; the compact one checks the result: the goal shown in Settings, the Bot online.
test('the Inbox Bot runs to its default goal, and to the person\'s once written', { tag: '@start:inbox-bot' }, async ({ page }, testInfo) => {
  // an input that does not answer is given up on after 45 s (CONNECT_TIMEOUT_S)
  test.setTimeout(120_000);
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  const bots = page.getByTestId('bots-overlay');
  await expect(bots).toBeVisible();
  await expect(bots).toBeInViewport({ ratio: 1 });
  const dot = page.getByTestId('bots-row-dot-inbox');
  // never switched off for want of a goal: connecting first, then online (inputs answer
  // within a minute of the start)
  await expect(dot).not.toHaveAttribute('aria-label', 'Not started');
  await expect(dot).toHaveAttribute('aria-label', 'Online', { timeout: 60_000 });
  await expect(page.getByTestId('bot-status')).toBeHidden();
  if (testInfo.project.name !== 'regular') return;
  await page.getByTestId('bots-page-settings').click();
  const goal = page.getByTestId('bot-goal-input');
  await goal.fill('Everyone who waits on my reply gets one.');
  await page.getByTestId('bot-goal-save').click();
  await expect(page.getByTestId('bot-goal-current')).toHaveText('Everyone who waits on my reply gets one.');
  await expect(dot).toHaveAttribute('aria-label', 'Online');
});
