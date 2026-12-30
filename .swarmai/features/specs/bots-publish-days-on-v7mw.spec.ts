import { test, expect } from '@playwright/test';
import { openPublisher } from './publish-helpers';

// The publishing Bot some days on: what is written next is the person's choice, and what the
// numbers and the readers say comes back into it (design 2026-12-29-publishing-bot).
// Both windows' projects run against one backend, so only the first (regular) acts.
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');

test('topics are put in order, numbers come from a screenshot, a comment becomes a topic', { tag: '@start:publish-later' }, async ({ page }, testInfo) => {
  test.setTimeout(120_000);
  const work = await openPublisher(page);
  const topics = work.getByTestId('publish-topic');
  if (testInfo.project.name !== 'regular') {
    await expect(topics.first()).toContainText('Readers asked');
    return;
  }
  // the first is next until another is chosen; one is moved up, one is put away and taken back
  await expect(topics).toHaveCount(3);
  await expect(topics.nth(0).getByTestId('publish-topic-is-next')).toBeVisible();
  await topics.filter({ hasText: 'needs its own pot' }).getByTestId('publish-topic-next').click();
  await expect(topics.nth(0)).toContainText('Why "mint" needs its own pot');
  await expect(topics.nth(0).getByTestId('publish-topic-is-next')).toBeVisible();
  await topics.nth(2).getByTestId('publish-topic-up').click();
  await expect(topics.nth(1)).toContainText('Do not feed in winter');
  await topics.nth(1).getByTestId('publish-topic-drop').click();
  await expect(topics).toHaveCount(2);
  await page.getByTestId('bots-undo').click();
  await expect(topics).toHaveCount(3);

  // numbers read from a picture are compared by the person, corrected, and stand with their day
  await work.getByTestId('publish-row').click();
  await work.getByTestId('publish-pictures').setInputFiles({ name: 'numbers.png', mimeType: 'image/png', buffer: PNG });
  await expect(work.getByTestId('publish-n-views')).toHaveValue('340');
  await expect(work.getByTestId('publish-n-cover_rate')).toHaveValue('8.3');
  await expect(work.getByTestId('publish-n-shares')).toHaveValue('');
  await expect(work.getByTestId('publish-by-day')).toHaveCount(0);
  await work.getByTestId('publish-n-likes').fill('19');
  await work.getByTestId('publish-save-read').click();
  const day = work.getByTestId('publish-by-day');
  await expect(day).toContainText('Day 3');
  await expect(day.getByRole('cell')).toHaveText(['4,100', '8.3%', '340', '19', '29', '3', '5']);
  await expect(work.getByTestId('publish-judgment')).toContainText('nothing to compare it with yet', { timeout: 30_000 });
  await work.getByTestId('publish-finding-yes').click();
  await expect(work.getByTestId('publish-next-change')).toContainText('Used for the next post');

  // the question among the comments has a draft, and becomes the next topic in the reader's words
  await page.keyboard.press('Escape');
  await expect(work.getByTestId('publish-totals')).toContainText('340');
  const comment = work.getByTestId('publish-comments');
  await expect(comment.getByTestId('publish-comment')).toHaveCount(1);
  await expect(comment.getByTestId('publish-comment-draft')).toHaveValue('Yes, with less water.');
  await comment.getByTestId('publish-comment-topic').click();
  await expect(topics).toHaveCount(4);
  await expect(topics.nth(0)).toContainText('Does this work for herbs too?');
  await expect(comment).toHaveCount(0);
});
