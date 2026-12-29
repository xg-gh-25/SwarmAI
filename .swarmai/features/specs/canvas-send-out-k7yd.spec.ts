import { test, expect } from '@playwright/test';
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { freshTab, view } from './chat-helpers';

// The stand-in for the model only answers, so the walk writes the document its answer names
// (fixtures/model/scripts/output.yaml); everything after it is the product.
const FILE = 'Knowledge/Reports/send-out-walk.md';

// @small: the menu opens upwards from the bottom bar, and has to stand whole in a low window
test('a document is handed to Swarm for Word from its menu, unsent', { tag: ['@start:chat', '@small'] }, async ({ page }) => {
  test.setTimeout(150_000);
  const dataDir = process.env.SWARM_DATA_DIR;
  expect(dataDir, 'the app target sets SWARM_DATA_DIR').toBeTruthy();
  const file = join(dataDir!, 'SwarmWS', FILE);
  mkdirSync(join(file, '..'), { recursive: true });
  writeFileSync(file, '# The plan\n\n| Part | Days |\n|---|---|\n| Bar | 3 |\n');

  const { input } = await freshTab(page);
  await input.fill('write the plan [fm:output]');
  await input.press('Enter');
  const answer = view(page)('turn-answer').last();
  await expect(answer).toContainText('The plan is ready', { timeout: 60_000 });
  await expect(input).toHaveValue('');
  await answer.getByText('send-out-walk.md').click();
  await expect(page.getByRole('heading', { name: 'The plan' })).toBeVisible();

  const button = page.getByRole('button', { name: 'Send out' });
  await button.click();
  const menu = page.getByRole('menu', { name: 'Send out' });
  await expect(menu).toBeInViewport({ ratio: 1 });
  // the keyboard is in the menu at once, and Escape gives it back to the button
  await expect(menu.getByRole('menuitem', { name: 'Copy with formatting' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(menu).toBeHidden();
  await expect(button).toBeFocused();

  // what the person had typed stays; the request comes after it
  await input.fill('One more thing.');
  const turns = await view(page)('turn-answer').count();
  await button.click();
  await menu.getByRole('menuitem', { name: 'Export to Word' }).click();
  await expect(menu).toBeHidden();
  await expect(input).toHaveValue(/^One more thing\.\n\nExport `[^`]*send-out-walk\.md` to Word$/);
  await expect(input).toBeFocused();
  await expect(page.getByText('The request is in the message box, not sent yet')).toBeVisible();
  // not sent: no turn began, and the text is still there
  await expect(view(page)('turn-answer')).toHaveCount(turns);
  await expect(input).toHaveValue(/to Word$/);
});
