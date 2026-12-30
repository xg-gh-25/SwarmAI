import { test, expect } from '@playwright/test';
import { fillWindow, inTheWindow, openSocial } from './publish-helpers';

// A person who had the publishing Bot: its posts and topics are there, a question is answered, the window is
// turned on again by them, and numbers and comments come back into the topics (design 2026-12-31-social-bot).
// Both windows' projects run against one backend, so only the first (regular) acts.
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');

test('what the Bot before kept goes on: topics, a question, the window, numbers, a comment', { tag: '@start:publish-later' }, async ({ page, request }, testInfo) => {
  test.setTimeout(240_000);
  const work = await openSocial(page);
  if (testInfo.project.name !== 'regular') {
    await work.getByTestId('social-view-topics').click();
    await expect(work.getByTestId('social-topic').first()).toContainText('Readers asked');
    return;
  }
  // its finished post is there; that it goes out by hand now is said with why, and leads to the switch
  await expect(work.getByTestId('social-title')).toHaveValue('A gap under the pot');
  await expect(work.getByTestId('social-by-hand-now')).toContainText('hidden as "AI hosting"');
  await work.getByTestId('social-by-hand-settings').click();
  const on = page.waitForResponse((r) => r.request().method() === 'PUT' && r.ok());
  await page.getByTestId('social-set-window-xiaohongshu').click();
  await on;

  // the window is filled in up to the press that is the person's; closed before that, nothing is lost
  await openSocial(page);
  await expect(work.getByTestId('social-by-hand-now')).toHaveCount(0);
  const platform = inTheWindow(request);
  await fillWindow(page, request);
  await expect.poll(platform.form).toMatchObject({ files: 2, title: 'A gap under the pot', declared: true, published: '' });
  await platform.close();
  await expect(work.getByTestId('social-window-error')).toContainText('nothing is lost', { timeout: 30_000 });
  await fillWindow(page, request);
  await platform.press('publish');
  await expect.poll(async () => (await platform.form()).published).toBe('the person');
  await work.getByTestId('publish-done').click();
  await expect(work.getByTestId('social-done-row')).toContainText('A gap under the pot');

  // an answer is kept; the platform has its post today, so its topic waits for its turn unless the person asks for it now
  await work.getByTestId('social-answer-q1').fill('The basil beside it was gone by July.');
  await expect(work.getByTestId('social-asks')).toContainText("Today's posts are made");
  await work.getByTestId('social-answer-save').click();
  await expect(work.getByTestId('social-asks')).toHaveCount(0);
  await work.getByTestId('social-view-topics').click();
  const topic = (title: string) => work.getByTestId('social-topic').filter({ hasText: title });
  await topic('needs its own pot').getByRole('button').first().click();
  await work.getByTestId('social-topic-now').click();
  await work.getByTestId('social-view-today').click();
  await expect(work.getByTestId('social-row-xiaohongshu')).toHaveAttribute('data-is', 'ready', { timeout: 150_000 });
  await expect(work.getByTestId('social-card')).toContainText('needs its own pot');

  // topics: another is next, and one is put away and taken back
  await work.getByTestId('social-view-topics').click();
  await topic('Do not feed in winter').getByRole('button').first().click();
  await work.getByTestId('social-topic-next').click();
  await expect(work.getByTestId('social-topics-next')).toContainText('Do not feed in winter');
  await work.getByTestId('social-topic-out').click();
  await expect(topic('Do not feed in winter')).toHaveCount(0);
  await page.getByTestId('bots-undo').click();
  await expect(topic('Do not feed in winter')).toHaveCount(1);

  // numbers read from a picture are compared by the person, corrected, and stand with their day
  await work.getByTestId('social-view-published').click();
  await work.getByTestId('social-published-post').filter({ hasText: 'numbers' }).last().click();
  await work.getByTestId('publish-pictures').setInputFiles({ name: 'numbers.png', mimeType: 'image/png', buffer: PNG });
  await expect(work.getByTestId('publish-n-views')).toHaveValue('340');
  await expect(work.getByTestId('publish-n-shares')).toHaveValue('');
  await work.getByTestId('publish-n-likes').fill('19');
  await work.getByTestId('publish-save-read').click();
  const day = work.getByTestId('publish-by-day');
  await expect(day).toContainText('Day 3');
  await expect(day.getByRole('cell')).toHaveText(['4,100', '8.3%', '340', '19', '29', '3', '–', '5']);

  // the question among the comments has points with where they stand, no reply to copy, and becomes the next topic
  await page.keyboard.press('Escape');
  const comment = work.getByTestId('social-comments');
  await expect(comment.getByTestId('social-comment')).toHaveCount(1, { timeout: 30_000 });
  await expect(comment.getByTestId('social-points')).toContainText('It was tried with tomatoes only');
  await comment.getByTestId('social-comment-topic').click();
  await work.getByTestId('social-view-topics').click();
  await expect(work.getByTestId('social-topics-next')).toContainText('Readers asked');
});
