import { test, expect } from '@playwright/test';

// An item follows what happens after it arrived, and a group is no person waiting (design
// 2026-11-20-inbox §11.6). The `inbox-followed` start state seeds one Slack channel: a question
// that waits, one answered in a chat, one thing due, and two groups that talked. Both viewport
// projects run against one backend, so only the first (regular) changes anything.
test('an answered item can be put back, and a group is seen', { tag: '@start:inbox-followed' }, async ({ page }, testInfo) => {
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  await page.getByTestId('bots-item-inbox').click();
  const work = page.getByTestId('bots-work');
  const overlay = page.getByTestId('bots-overlay');
  await expect(work.getByTestId('inbox-ask')).toBeVisible();
  expect(await overlay.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
  const groups = work.getByTestId('inbox-group');
  if (testInfo.project.name !== 'regular') {
    await expect(groups.first()).toContainText('Ana');
    return;
  }
  // two groups talked, one person waits
  await expect(work.getByTestId('bot-title')).toHaveText('1 person is waiting for you');
  await expect(groups).toHaveCount(2);
  await expect(groups.first()).toContainText('#launch');
  await expect(groups.first()).toContainText('The launch moves to Tuesday');
  await expect(work.getByTestId('inbox-detail')).toContainText('checked');
  // what was answered in a chat says so, and goes back when it is still open
  await work.getByTestId('bot-rest-answered').click();
  await work.getByRole('button', { name: /Tomas/ }).click();
  await expect(work.getByTestId('inbox-answered-how')).toContainText('You answered in your chat with Tomas');
  await work.getByTestId('inbox-still-open').click();
  await expect(work.getByTestId('bot-title')).toHaveText('2 people are waiting for you');
  await expect(work.getByTestId('bot-rest-answered')).toHaveCount(0);
  await expect(page.getByTestId('bots-count-inbox')).toHaveText('3');
  // a group that was seen goes, and stays away after a reload
  await groups.first().getByTestId('inbox-group-seen').click();
  await expect(groups).toHaveCount(1);
  // written once its way back is over
  await expect(page.getByTestId('bots-toast')).toHaveCount(0, { timeout: 15_000 });
  await page.reload();
  await page.getByTestId('nav-bots').click();
  await page.getByTestId('bots-item-inbox').click();
  await expect(work.getByTestId('inbox-ask')).toBeVisible();
  await expect(groups).toHaveCount(1);
});
