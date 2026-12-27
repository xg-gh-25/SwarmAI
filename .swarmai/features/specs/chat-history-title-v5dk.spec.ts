import { test, expect } from '@playwright/test';
import { freshTab, view } from './chat-helpers';

// All Chats names a chat by the first thing the person said in it, whatever came later, finds
// it by any sentence said in it, and shows it to read without taking a tab.
test('All Chats finds a chat by what was said, shows it to read, and deletes it there', { tag: '@start:chat' }, async ({ page }) => {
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
  const all = page.getByTestId('places-chats');
  const row = all.getByTestId('chat-row').filter({ has: page.getByTestId('chat-name').getByText(first) });
  await expect(row).toBeVisible();
  await expect(all.getByTestId('chat-name').getByText(second)).toHaveCount(0);
  // found by words of the second message, still under the first one's name, with what was said
  await all.getByTestId('chats-search').fill('water it now');
  await expect(row.getByTestId('chat-line')).toContainText('water it now');
  await expect(row.locator('mark').first()).toBeVisible();
  // it opens to read, the list beside it; Escape leads back to its row
  await row.getByTestId('chat-name').click();
  const reading = page.getByTestId('chats-read');
  await expect(reading.getByTestId('chat-title')).toContainText(first);
  await expect(reading.getByTestId('chat-messages')).toContainText(first);
  await expect(reading.getByTestId('chat-messages')).toContainText(second);
  await page.keyboard.press('Escape');
  await expect(reading).toBeHidden();
  await expect(row.getByTestId('chat-name')).toBeFocused();
  // deleting it asks first, over the page, and it is gone once confirmed
  await row.hover();
  await row.getByTestId('chat-menu').click();
  await page.getByTestId('chat-delete').click();
  const ask = page.getByRole('dialog');
  await expect(ask).toBeVisible();
  await expect(ask).toBeInViewport({ ratio: 1 });
  await ask.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(ask).toBeHidden();
  await expect(row).toHaveCount(0);
});
