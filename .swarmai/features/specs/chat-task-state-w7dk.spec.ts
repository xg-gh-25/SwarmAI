import { test, expect, type Page } from '@playwright/test';
import { freshTab, newTabButton, openRestored, tabList, view } from './chat-helpers';

// Is the asked work finished? One line above the input says so, and the tab carries the
// same sentence: finished, something left, still running after the turn, stopped. Each
// stays through a reload.
const line = (page: Page) => page.getByTestId('task-state-line');
const words = (page: Page) => line(page).getByRole('status');
const top = async (page: Page) => (await page.getByTestId('chat-input').boundingBox())!.y;

test('the line above the input and the tab say whether the work is finished', { tag: '@start:chat' }, async ({ page }) => {
  test.setTimeout(180_000);
  const shown = view(page);
  const { input, tabs } = await freshTab(page);
  const mine = (title: string) => tabs.filter({ hasText: title }).last();
  const mark = (title: string) => mine(title).locator('[data-task-mark]');

  // an empty chat claims nothing
  await expect(words(page)).toHaveText('');
  const empty = await top(page);

  // finished: said on the line, no mark on the tab; it stays
  await input.fill('state done [fm:hello]');
  await input.press('Enter');
  await expect(shown('turn-answer').last()).toContainText('Hello from the scripted model.', { timeout: 60_000 });
  await expect(words(page)).toHaveText('Finished', { timeout: 15_000 });
  await expect(line(page)).toBeInViewport({ ratio: 1 });
  await expect(mark('state done')).toHaveCount(0);
  expect(await top(page)).toBe(empty);                    // the line never moves the input

  // the answer lists what is left: a list in the answer, never its raw block, and not finished
  await input.fill('state leaves some [fm:left]');
  await input.press('Enter');
  const left = '2 still open';
  await expect(words(page)).toHaveText(left, { timeout: 60_000 });
  await expect(mark('state done')).toHaveAttribute('aria-label', `${left}: Push the parser branch`);
  await expect(shown('left-list').getByRole('listitem')).toHaveText(['Push the parser branch waits for you',
    'The nightly run on the new parser waits for CI']);
  await expect(page.getByTestId('chat-panel')).not.toContainText('```');
  expect(await top(page)).toBe(empty);
  await openRestored(page);                               // the stored answer says the same as live
  await expect(words(page)).toHaveText(left, { timeout: 30_000 });
  await expect(mark('state done')).toHaveAttribute('aria-label', `${left}: Push the parser branch`);
  await expect(shown('left-list').getByRole('listitem')).toHaveCount(2);

  // stopped by the person: said on both, with one Continue; what was being typed survives it
  await input.fill('stream slowly [fm:slow]');
  await input.press('Enter');
  await expect(mark('state done')).toHaveAttribute('data-task-mark', 'running');
  await expect(words(page)).toHaveText('');
  await expect(shown('turn-answer').last()).toContainText('word word', { timeout: 60_000 });
  await page.getByRole('button', { name: 'Stop generation (Esc)' }).click();
  const stopped = 'Stopped before finishing: you stopped it';
  await expect(words(page)).toHaveText(stopped, { timeout: 30_000 });
  await expect(mark('state done')).toHaveAttribute('aria-label', stopped);
  await openRestored(page);                               // the record says the same as live
  await expect(words(page)).toHaveText(stopped, { timeout: 30_000 });
  await expect(mark('state done')).toHaveAttribute('aria-label', stopped);
  await expect(page.getByRole('button', { name: 'Continue' })).toHaveCount(1);
  await input.fill('a draft');
  // the app sends "continue"; the scripted model needs a marker of its own, or it takes one
  // from an earlier walk's conversation the app recalls
  await page.route('**/api/chat/stream', (route) => {
    const body = route.request().postDataJSON();
    expect(body.message).toBe('continue');
    return route.continue({ postData: JSON.stringify({ ...body, message: 'continue [fm:hello]' }) });
  }, { times: 1 });
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(shown('turn-answer').last()).toContainText('Hello from the scripted model.', { timeout: 60_000 });
  await expect(words(page)).toHaveText('Finished', { timeout: 15_000 });
  await expect(input).toHaveValue('a draft');
  await input.fill('');

  // a command still runs after the turn: never finished, and its tab does not look idle
  await newTabButton(page).click();
  await input.fill('state goes on [fm:background]');
  await input.press('Enter');
  await expect(page.getByTestId('chat-panel')).toContainText('The log is being watched.', { timeout: 60_000 });
  const goesOn = '1 in background: Watch the server log';
  await expect(words(page)).toHaveText('1 in background', { timeout: 15_000 });
  await expect(line(page)).toContainText('Watch the server log');
  await expect(mark('state goes on')).toHaveAttribute('aria-label', goesOn);
  await mine('state done').click();
  await expect(words(page)).toHaveText('Finished');
  await expect(mark('state goes on')).toHaveAttribute('aria-label', goesOn);   // seen from another tab
  await openRestored(page);
  await tabList(page).filter({ hasText: 'state goes on' }).last().click();
  await expect(words(page)).toHaveText('1 in background', { timeout: 30_000 });

  // it is stopped from the list above the line, and only then is the work finished
  await page.getByTestId('background-toggle').click();
  await page.getByRole('button', { name: 'Stop Watch the server log' }).click();
  await expect(words(page)).toHaveText('Finished', { timeout: 60_000 });
  await expect(page.getByTestId('background-list')).toHaveCount(0);
});
