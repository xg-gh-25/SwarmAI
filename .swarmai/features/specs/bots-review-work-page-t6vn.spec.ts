import { test, expect } from '@playwright/test';

// A review Bot's page (docs/design/2026-12-30-review-bot-page.md): four numbers, what the Bot
// reviewed that waits for the person's approval, one line for what it has still to review, and one table. It answers from what its runtime keeps, never
// from the review site when it opens: it shows within 2 s of clicking the Bot. The
// `review-bot` start state seeds a week of made-up changes and that store
// (fixtures/review_bot/seed.py): among them one to approve, one that waits for the author's
// fix, one the person approved an older version of, one merged unfixed; and three the Bot did not
// review: one just updated, one with a newer version since, one too large to read.
test('a review Bot\'s page says what waits for my approval and what was reviewed', { tag: '@start:review-bot' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  // the number beside it is the approval list and nothing else
  await expect(page.getByTestId('bots-count-review-bot')).toHaveText('5');
  const clicked = Date.now();
  await page.getByTestId('bots-item-review-bot').click();
  const work = page.getByTestId('bots-work');
  const waits = work.getByTestId('bot-reviews-waits');
  await expect(waits).toBeVisible({ timeout: 2000 });
  await expect(work.getByTestId('bot-reviews-table')).toBeVisible({ timeout: 2000 });
  expect(Date.now() - clicked).toBeLessThan(2000);
  await expect(waits.getByRole('article')).toHaveCount(5);
  await expect(work.getByTestId('look-tally-waits')).toContainText('5');
  // what is advised, and why, per change; one approved in an older version asks again
  await expect(waits.getByTestId('bot-reviews-waits-CR-1001')).toContainText('Approve it');
  await expect(waits.getByTestId('bot-reviews-waits-CR-1005')).toContainText("Don't approve yet, wait for the author's fix");
  await expect(waits.getByTestId('bot-reviews-waits-CR-1006')).toContainText('You approved version 1');
  // its build failed: never "approve it"
  await expect(waits.getByTestId('bot-reviews-waits-CR-1006')).toContainText("Don't approve yet. The build failed");
  await expect(waits.getByTestId('bot-reviews-go-CR-1006')).toContainText('Open on CRUX');
  // what the Bot did not review is asked of nobody: one line, opened to the reasons
  const held = work.getByTestId('bot-reviews-held');
  // the sandbox has no review site signed in, so the Bot itself is what holds them up
  await expect(held).toContainText("The Bot's setup is not finished, so it has not started: 2 more wait for its review · 1 the Bot does not review");
  await expect(held.getByRole('button', { name: /Settings/ })).toBeVisible();
  await expect(waits.getByTestId('bot-reviews-waits-CR-1013')).toHaveCount(0);
  await held.getByRole('button').first().click();
  await expect(held.getByTestId('bot-reviews-held-CR-1016')).toContainText('too large for the Bot to read whole');
  await expect(held.getByTestId('bot-reviews-held-CR-1013')).toContainText('tom · CR-1013');
  // the page says when it was last read, and coming back to the window leaves it as it is
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(held.getByRole('listitem')).toHaveCount(3);
  // the table: ten rows, then the rest; a number chooses what it shows
  const table = work.getByTestId('bot-reviews-table');
  const rows = table.locator('[data-testid^="bot-reviews-row-"]');
  await expect(rows).toHaveCount(10);
  await work.getByTestId('bot-reviews-more').click();
  await expect(rows).toHaveCount(12);
  await work.getByTestId('look-tally-commented').click();
  await expect(rows).toHaveCount(6);
  // one the person wrote by hand at the top of a change, resolved since
  await expect(table.getByTestId('bot-reviews-row-CR-1007')).toContainText('Fixed');
  // merged unfixed: told in its row, with what the Bot found in today's code
  const row = table.getByTestId('bot-reviews-row-CR-1003');
  await expect(row).toContainText('Still there');
  await row.getByRole('button').first().click();
  await expect(row).toContainText('Entries are still only ever added.');
  await row.getByTestId('bot-reviews-is-fixed').click();
  await expect(row).toContainText('You said it is fixed');
  await row.getByTestId('bot-reviews-not-fixed').click();
  await expect(row.getByTestId('bot-reviews-follow')).toBeVisible();
  // pressed again, the number shows all
  await work.getByTestId('look-tally-commented').click();
  await expect(rows).toHaveCount(10);
});
