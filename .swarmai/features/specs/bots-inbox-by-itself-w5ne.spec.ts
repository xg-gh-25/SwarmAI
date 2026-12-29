import { test, expect } from '@playwright/test';

// The Inbox Bot answers by itself what is certain, in the person's sight (design
// 2026-12-28-inbox-auto-reply). The `inbox-auto` start state has it on, with one reply about to
// go out. Both viewport projects run against one backend, so only the first (regular) acts.
test('a reply about to go out is stopped, and one marked wrong turns it back to Trial', { tag: '@start:inbox-auto' }, async ({ page }, testInfo) => {
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  await page.getByTestId('bots-item-inbox').click();
  const work = page.getByTestId('bots-work');
  const overlay = page.getByTestId('bots-overlay');
  await expect(work.getByTestId('inbox-ask')).toBeVisible();
  expect(await overlay.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
  if (testInfo.project.name !== 'regular') {
    // the regular project went first: nothing waits to go out any more
    await expect(work.getByTestId('inbox-auto-card')).toHaveCount(0);
    return;
  }
  // it stands on top, whole, with its countdown; stopped, it stays a draft that says why
  const card = work.getByTestId('inbox-auto-card');
  await expect(card).toContainText('The staging cluster runs in eu-west-1.');
  await expect(card.getByTestId('inbox-auto-left')).toContainText(/Goes out in \d+:\d\d/);
  await card.getByTestId('inbox-auto-stop').click();
  await expect(card).toHaveCount(0);
  await expect(work.getByTestId('inbox-auto-held')).toContainText('you stopped it');
  // another says which rule held it
  await work.getByTestId('inbox-item').filter({ hasText: 'Kim' }).click();
  await expect(work.getByTestId('inbox-auto-held')).toContainText('Kim is not among the people you named');
  // what was answered says who the writer was taken for, and on what it rests
  await work.getByTestId('bot-rest-auto-answered').click();
  // a message that begins with the assistant's name is shown as the assistant's, without the mark
  const marked = work.getByRole('button', { name: /Nova \(Tomas's assistant\)/ });
  await expect(marked).toContainText('which port does the preview use?');
  await expect(marked).not.toContainText(':sparkles:');
  await marked.click();
  await expect(work.getByTestId('inbox-auto-writer')).toContainText("Nova wrote this from Tomas's account");
  await work.getByTestId('inbox-auto-sources').click();
  await expect(work.getByTestId('inbox-auto-source')).toContainText('The preview uses port 4173.');
  await work.getByTestId('inbox-auto-wrong').click();
  await expect(page.getByText('Back to Trial: nothing more goes out by itself.')).toBeVisible();
  // the settings say so
  await page.getByTestId('bots-gear').click();
  await expect(page.getByTestId('auto-mode-trial')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('auto-reply-settings')).toContainText('A name at the start of a message');
  await expect(page.getByTestId('auto-marks')).toContainText('1 right and 1 wrong');
  expect(await overlay.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
});
