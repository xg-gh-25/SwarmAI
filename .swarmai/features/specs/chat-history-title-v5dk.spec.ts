import { test, expect } from '@playwright/test';
import { freshTab, view } from './chat-helpers';

// History names a chat by the first thing the person said in it, whatever came later.
test('a chat keeps the name of its first message in History', { tag: '@start:chat' }, async ({ page }) => {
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
  await page.getByRole('button', { name: 'History' }).first().click();
  const history = page.getByTestId('history-overlay');
  await expect(history.getByText(first)).toBeVisible();
  await expect(history.getByText(second)).toHaveCount(0);
  // found by words of the second message, still under the first one's name
  await history.getByRole('textbox').fill('water it now');
  await expect(history.getByText(first)).toBeVisible();
  await history.getByText(first).click();
  await expect(history.getByTestId('history-preview')).toContainText(second);
});
