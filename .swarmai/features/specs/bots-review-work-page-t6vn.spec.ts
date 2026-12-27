import { test, expect } from '@playwright/test';

// A review Bot's page answers from the state its runtime keeps, never from the review
// source when it opens (design 2026-12-15-review-bot-work-page): what waits shows within
// 2 s of clicking the Bot. The `review-bot` start state seeds a week of made-up reviews
// and that stored state (fixtures/review_bot/seed.py), one change's state read too long
// ago to be offered for approval.
test('a review Bot\'s page shows what needs the person at once', { tag: '@start:review-bot' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  const row = page.getByTestId('bots-item-review-bot');
  // the number beside it is what its page asks for: two approvals, one unfixed problem
  await expect(page.getByTestId('bots-count-review-bot')).toHaveText('3');
  const clicked = Date.now();
  await row.click();
  const work = page.getByTestId('bots-work');
  await expect(work.getByTestId('bot-reviews-approve')).toBeVisible({ timeout: 2000 });
  await expect(work.getByTestId('bot-reviews-merged')).toBeVisible({ timeout: 2000 });
  expect(Date.now() - clicked).toBeLessThan(2000);
  await expect(work.getByTestId('bot-title')).toHaveText('2 ready to approve, 1 problem merged unfixed');
  await expect(work.getByTestId('bot-reviews-approve-CR-1001')).toBeVisible();
  // read long ago: never offered for approval
  await expect(work.getByTestId('bot-reviews-approve-CR-1002')).toHaveCount(0);
  await expect(work.getByTestId('bot-reviews-merged')).toContainText('Cache never evicts');
  // what is only for the person to look at waits behind its count
  await work.getByTestId('bot-rest-for-you').click();
  await expect(work.getByTestId('bot-rest-list-for-you')).toContainText('Log line holds the customer id');
});
