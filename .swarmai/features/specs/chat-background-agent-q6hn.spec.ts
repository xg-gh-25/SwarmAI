import { test, expect } from '@playwright/test';
import { freshTab, openRestored, view } from './chat-helpers';

// A background agent is on the line above the input from its start to its end, while the
// reply is still written and after it, and can be found and stopped alone from there.
test('a background agent stays in sight and is stopped alone', { tag: '@start:chat' }, async ({ page }) => {
  test.setTimeout(180_000);
  const shown = view(page);
  const { input } = await freshTab(page);
  const line = page.getByTestId('task-state-line');
  const status = line.getByRole('status');
  const top = async () => (await page.getByTestId('chat-input').boundingBox())!.y;
  const empty = await top();

  await input.fill('review it [fm:background-agent]');
  await input.press('Enter');
  // while the reply is being written: what runs, and for how long
  await expect(status).toHaveText('1 in background', { timeout: 60_000 });
  await expect(page.getByRole('button', { name: 'Stop generation (Esc)' })).toBeVisible();
  await expect(line).toContainText('Review the parser');
  await expect(line.getByTestId('background-time')).toHaveText(/^\d+ s$/);
  await page.getByTestId('background-toggle').click();
  await expect(page.getByTestId('background-row')).toContainText('Bash', { timeout: 20_000 });
  await expect(page.getByTestId('background-row')).toHaveCount(1);   // what it runs itself is not one more
  await expect(status).toHaveText('1 in background');
  expect(await top()).toBe(empty);                         // the list moves nothing
  await page.keyboard.press('Escape');                     // closes the list, not the reply
  await expect(page.getByTestId('background-list')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Stop generation (Esc)' })).toBeVisible();

  // the reply ends; the same words stay, through a reload too
  await expect(shown('streaming-bee')).toHaveCount(1);
  await expect(page.getByRole('button', { name: 'Stop generation (Esc)' })).toHaveCount(0, { timeout: 60_000 });
  await expect(status).toHaveText('1 in background');
  await expect(page.getByRole('tab', { selected: true }).locator('[data-task-mark]').first()).toHaveAttribute('aria-label', '1 in background: Review the parser');
  await openRestored(page);
  await expect(status).toHaveText('1 in background', { timeout: 30_000 });
  await expect(line).toContainText('Review the parser');

  // stopped alone
  await page.getByTestId('background-toggle').click();
  await page.getByRole('button', { name: 'Stop Review the parser' }).click();
  await expect(status).toHaveText('Finished', { timeout: 60_000 });
  await input.fill('and now [fm:hello]');
  await input.press('Enter');
  await expect(shown('turn-answer').last()).toContainText('Hello from the scripted model.', { timeout: 60_000 });
});
