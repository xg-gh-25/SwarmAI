import { test, expect } from '@playwright/test';

test('a review Bot sends its comments to the author when the person turns it on', { tag: '@start:review-bot' }, async ({ page }, info) => {
  const open = async () => {
    await page.goto('/');
    await page.getByTestId('nav-bots').click();
    await page.getByTestId('bots-item-review-bot').click();
    await page.getByTestId('bots-gear').click();
    return page.getByTestId('bot-settings-review');
  };
  let row = await open();
  // what it reviews: the whole queue of the source its definition names, from its acceptance on
  await expect(row.getByTestId('bot-every-change-crux')).toContainText('Internal review system: every change you are asked to review');
  await expect(row.getByTestId('bot-every-change-crux')).toContainText('of older ones, only what is still open and waits for your approval');
  await expect(row.getByTestId('bot-scope-count')).toHaveCount(0);      // no Brain binds a package here
  // nobody chose: it only writes drafts
  await expect(row.getByTestId('bot-publish-toggle')).toHaveAttribute('aria-checked', 'false');
  await expect(row.getByTestId('bot-publish-state')).toHaveText('Only writes drafts; you publish them');
  await row.getByTestId('bot-publish-toggle').click();
  await expect(row.getByTestId('bot-publish-state')).toHaveText('Sends its comments to the author once a review is done');
  // kept: the page opened again says so, and the Bot still runs (the change was the person's own)
  row = await open();
  await expect(row.getByTestId('bot-publish-toggle')).toHaveAttribute('aria-checked', 'true');
  await expect(page.getByTestId('bot-records-changed')).toHaveCount(0);
  await row.scrollIntoViewIfNeeded();
  await info.attach('sending is on', { body: await page.screenshot(), contentType: 'image/png' });
  // off again (both viewports run against one backend)
  await row.getByTestId('bot-publish-toggle').click();
  await expect(row.getByTestId('bot-publish-toggle')).toHaveAttribute('aria-checked', 'false');
});
