import { test, expect } from '@playwright/test';
import { freshTab, view } from './chat-helpers';

test('a message added while a step runs is taken back, or says it was read', { tag: '@start:chat' }, async ({ page }) => {
  const shown = view(page);
  const { input, tabs } = await freshTab(page);
  const panel = page.getByTestId('chat-panel');
  await input.fill('run the slow one [fm:long-step]');
  await input.press('Enter');
  await expect(panel.getByText('You want the slow check run first.')).toBeVisible({ timeout: 60_000 });
  await expect(panel.getByText('time.sleep').first()).toBeVisible();

  // taken back: text and file return in front of what was typed since
  const chooser = page.waitForEvent('filechooser');
  await page.getByTitle(/^Attach files/).click();
  await (await chooser).setFiles({ name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('a note') });
  await expect(page.getByText('notes.txt')).toBeVisible();
  await expect(page.getByText('a note')).toBeVisible();        // loaded: its preview shows
  await input.fill('also check the second file');
  await input.press('Enter');
  const waiting = panel.getByText('Read after the current step');
  await expect(waiting).toBeVisible();
  await expect(input).toHaveValue('');
  await input.fill('typed since');
  await panel.getByRole('button', { name: 'Cancel', exact: true }).click();
  await expect(waiting).toHaveCount(0);
  await expect(input).toHaveValue('also check the second file\n\ntyped since');
  await expect(page.getByText('notes.txt')).toHaveCount(1);     // in the input box, no longer in the chat
  await expect(panel.getByRole('paragraph').filter({ hasText: 'also check the second file' })).toHaveCount(0);

  // read before the cancel arrives: it stays, and the chat says why
  await input.fill('and the third');
  await input.press('Enter');
  await expect(waiting).toBeVisible();
  let arrive = () => {};
  const held = new Promise<void>((resolve) => { arrive = resolve; });
  await page.route('**/pending/**', async (route) => { await held; await route.continue(); });
  await panel.getByRole('button', { name: 'Cancel', exact: true }).click();
  await expect(panel.getByText('Read during the turn')).toBeVisible({ timeout: 30_000 });
  arrive();
  await expect(page.getByText('That message was already read, so it cannot be taken back.')).toBeVisible();
  await expect(panel.getByText('and the third')).toBeVisible();
  await expect(shown('streaming-bee')).toHaveCount(0, { timeout: 60_000 });

  const same = tabs.filter({ hasText: 'run the slow one' });   // an earlier walk's tab may share the title
  const n = await same.count();
  await same.last().getByRole('button', { name: /^Close / }).click();
  await expect(same).toHaveCount(n - 1);
});
