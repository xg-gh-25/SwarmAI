import { test, expect } from '@playwright/test';

test('a Brain says where what it holds may go, and its level is changed there', { tag: '@start:one-hive' }, async ({ page }, testInfo) => {
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  const panel = page.getByRole('region', { name: 'Brain' });
  await panel.getByTestId('cell-SwarmAI').click();
  const level = panel.getByTestId('brain-level');
  const pick = level.getByRole('combobox', { name: 'Level' });
  const goes = level.getByTestId('brain-level-goes');
  if (testInfo.project.name !== 'regular') {
    // both windows run against one app: here is what the large one chose, read in the small one
    await expect(pick).toHaveValue('public');
    await expect(goes).toContainText('may go to every Hive of yours');
    return;
  }
  // nobody chose one and the switch is off: it goes everywhere, as before there were levels
  await expect(pick.getByRole('option', { selected: true })).toHaveText('Not chosen (public for now)');
  await expect(goes).toContainText('may go to every Hive of yours');

  // above public while the cloud ones take everything: said, with the way to the switch
  await pick.selectOption({ label: 'Internal' });
  await expect(goes).toContainText('may still go to every Hive');
  await level.getByTestId('brain-level-switch').click();
  const cloud = page.getByTestId('human-cloud-switch');
  await expect(cloud).toHaveAttribute('aria-checked', 'false');
  await cloud.click();
  await expect(cloud).toHaveAttribute('aria-checked', 'true');

  // back on the page, without loading it again: what is above public now stays
  await page.getByTestId('nav-brain').click();
  await panel.getByTestId('cell-SwarmAI').or(panel.getByTestId('brains-item-SwarmAI')).first().click();
  await expect(pick).toHaveValue('internal');
  await expect(goes).toContainText('stays on this computer');
  await expect(level.getByTestId('brain-level-switch')).toHaveCount(0);

  // marked public it goes again, and that is kept
  await pick.selectOption({ label: 'Public' });
  await expect(goes).toContainText('may go to every Hive of yours');
  await page.reload();
  await page.getByTestId('nav-brain').click();
  await panel.getByTestId('cell-SwarmAI').click();
  await expect(pick).toHaveValue('public');
});
