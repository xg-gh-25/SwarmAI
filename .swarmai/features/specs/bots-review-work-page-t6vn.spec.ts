import { test, expect } from '@playwright/test';

// A review Bot's Work page answers from the state its runtime keeps, never from the review
// source when it opens (design 2026-12-15-review-bot-work-page): the groups show within
// 2 s of clicking the Bot. The `review-bot` start state seeds a week of made-up reviews
// and that stored state (fixtures/review_bot/seed.py), one change's state read too long
// ago to be offered for approval.
test('a review Bot\'s Work page shows what needs the person at once', { tag: '@start:review-bot' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  await expect(page.getByTestId('bots-overlay')).toBeVisible();
  const row = page.getByTestId('bots-row-dot-review-bot');
  await expect(row).toBeVisible();
  const clicked = Date.now();
  await row.click();
  const work = page.getByTestId('bot-page-review-bot');
  await expect(work).toHaveAttribute('data-page', 'work', { timeout: 2000 });
  for (const group of ['approve', 'merged', 'for-you']) {
    await expect(work.getByTestId(`bot-reviews-group-${group}`)).toBeVisible({ timeout: 2000 });
  }
  expect(Date.now() - clicked).toBeLessThan(2000);
  await expect(work.getByTestId('bot-reviews-answer')).toHaveText('4 things need you');
  await expect(work.getByTestId('bot-reviews-approve-CR-1001')).toBeVisible();
  // read long ago: marked, never offered for approval
  await expect(work.getByTestId('bot-reviews-approve-CR-1002')).toHaveCount(0);
  await expect(work.getByTestId('bot-reviews-merged-CR-1003')).toContainText('Cache never evicts');
  await expect(work.getByTestId('bot-reviews-for-you-CR-1006')).toContainText('confidence 6');
});
