import { test, expect, type Page } from '@playwright/test';
import { freshTab, newTabButton, view } from './chat-helpers';

const rows = (page: Page) => page.getByTestId('canvas-output-row').filter({ visible: true });

test('what a script made is in the Artifacts of the chat that ran it, and of no other', { tag: '@start:chat' }, async ({ page }) => {
  test.setTimeout(120_000);
  const shown = view(page);
  const { input, tabs } = await freshTab(page);
  await input.fill('program output walk [fm:program-output]');
  await input.press('Enter');
  await expect(page.getByText('out/walk-page.html').filter({ visible: true }).last()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText('Finished', { exact: true }).filter({ visible: true })).toBeVisible({ timeout: 30_000 });
  const open = async () => {
    const rail = page.getByTestId('canvas-resident-rail');
    if (await rail.isVisible()) await rail.click();
    await expect(page.getByTestId('canvas-tab-changes')).toBeVisible();
  };
  await open();
  // the two finished files; the clip of build/ is not one
  const made = async () => {
    await expect(rows(page).filter({ hasText: /walk film/i })).toHaveCount(1, { timeout: 15_000 });
    await expect(rows(page).filter({ hasText: /walk page/i })).toHaveCount(1);
    await expect(rows(page).filter({ hasText: 'S01' })).toHaveCount(0);
  };
  await made();

  // another chat lists none of it
  await newTabButton(page).click();
  await page.getByTestId('chat-input').fill('hello [fm:hello]');
  await page.getByTestId('chat-input').press('Enter');
  await expect(shown('turn-answer').last()).toContainText('Hello from the scripted model.', { timeout: 60_000 });
  await open();
  await expect(rows(page)).toHaveCount(0);

  // the app starts again: the first chat's list is the same
  await page.reload();
  const mine = tabs.filter({ hasText: 'program output walk' }).last();
  await mine.click();
  await expect(mine).toHaveAttribute('aria-selected', 'true');
  await open();
  await made();
});
