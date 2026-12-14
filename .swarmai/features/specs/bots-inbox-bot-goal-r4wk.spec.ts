import { test, expect } from '@playwright/test';

// A new user's Inbox Bot (made from its template, as connecting the first conversation
// channel makes it: the `inbox-bot` start state) is "Not started" until its goal is
// written in its Settings; with the goal it is working (design 2026-12-01-bots-entry §5A).
// Both viewport projects run against one backend, so only the first (regular) writes the
// goal; the compact one checks the result: the goal shown in Settings, the Bot working.
test('the Inbox Bot starts once its goal is written in Settings', { tag: '@start:inbox-bot' }, async ({ page }, testInfo) => {
  await page.goto('/');
  if (testInfo.project.name !== 'regular') {
    await page.getByTestId('nav-bots').click();
    await expect(page.getByTestId('bots-overlay')).toBeInViewport({ ratio: 1 });
    await expect(page.getByTestId('bot-status')).toBeHidden();
    await expect(page.getByTestId('bots-row-dot-inbox')).toHaveAttribute('aria-label', 'Working');
    return;
  }
  await page.getByTestId('nav-bots').click();
  const bots = page.getByTestId('bots-overlay');
  await expect(bots).toBeVisible();
  await expect(bots).toBeInViewport({ ratio: 1 });
  const strip = page.getByTestId('bot-status');
  await expect(strip).toContainText('Not started');
  await strip.getByTestId('bot-status-settings').click();
  const goal = page.getByTestId('bot-goal-input');
  await expect(goal).toBeFocused();
  await goal.fill('Everyone who waits on my reply gets one.');
  await page.getByTestId('bot-goal-save').click();
  await expect(page.getByTestId('bot-goal-current')).toHaveText('Everyone who waits on my reply gets one.');
  // working: no status line, and the left list says so
  await expect(page.getByTestId('bot-status')).toBeHidden();
  await expect(page.getByTestId('bots-row-dot-inbox')).toHaveAttribute('aria-label', 'Working');
});
