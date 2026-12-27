import { test, expect } from '@playwright/test';
import { freshTab, view } from './chat-helpers';

// All Chats names a chat by the first thing the person said in it, whatever came later.
test('a chat keeps the name of its first message in All Chats, and is deleted there', { tag: '@start:chat' }, async ({ page }) => {
  const shown = view(page);
  const { input } = await freshTab(page);
  const first = `plan the garden ${Date.now()} [fm:hello]`;
  const second = `water it now ${Date.now()} [fm:hello]`;
  for (const [i, text] of [first, second].entries()) {
    await input.fill(text);
    await input.press('Enter');
    await expect(shown('turn-answer')).toHaveCount(i + 1, { timeout: 60_000 });
    await expect(shown('streaming-bee')).toHaveCount(0, { timeout: 30_000 });
  }
  await page.getByTestId('nav-chats').click();
  const history = page.getByTestId('history-overlay');
  await expect(history.getByText(first)).toBeVisible();
  await expect(history.getByText(second)).toHaveCount(0);
  // found by words of the second message, still under the first one's name
  await history.getByRole('textbox').fill('water it now');
  await expect(history.getByText(first)).toBeVisible();
  await history.getByText(first).click();
  await expect(history.getByTestId('history-preview')).toContainText(second);
  // deleting it asks first, over the page, and it is gone once confirmed
  await history.getByRole('button', { name: `Delete session ${first}`, exact: true }).click();
  const ask = page.getByRole('dialog');
  await expect(ask).toBeVisible();
  await expect(ask).toBeInViewport({ ratio: 1 });
  await ask.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(ask).toBeHidden();
  await expect(history.getByText(first)).toHaveCount(0);
});
