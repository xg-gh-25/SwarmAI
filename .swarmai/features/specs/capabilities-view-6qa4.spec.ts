import { test, expect } from '@playwright/test';

test('lists the apps, the other views can be chosen, and a skill opens over the page', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-settings').click();
  await page.getByTestId('settings-page-capabilities').click();
  const panel = page.getByRole('region', { name: 'Settings' });
  await expect(panel).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  await expect(panel.getByTestId('cap-apps-view')).toBeVisible();
  await expect(panel.getByTestId('cap-app-frontend-design')).toBeVisible();
  await panel.getByRole('tab', { name: 'Skills' }).click();
  await expect(panel.getByTestId('cap-apps-view')).toBeHidden();
  const card = panel.getByTestId('cap-skill-s_deep-research');
  await card.click();
  const skill = panel.getByRole('dialog', { name: 'deep-research' });
  await expect(skill).toBeInViewport({ ratio: 1 });
  await page.keyboard.press('Escape');
  await expect(skill).toBeHidden();
  await expect(card).toBeFocused();
  await expect(panel).toBeVisible();
});
