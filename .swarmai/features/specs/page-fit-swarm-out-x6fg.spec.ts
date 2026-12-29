import { test, expect } from '@playwright/test';
import { expectFits, settle } from './page-fit-helpers';

// Swarm Out: its two views, with the chat beside them.
// @small: whether the page fits is a question of the window's size
test('Swarm Out: the dashboard and the chat beside it keep their content inside the page', { tag: ['@start:home', '@small'] }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-swarm-out').click();
  const dashboard = page.getByTestId('swarm-out-dashboard');
  await expect(dashboard).toBeVisible();
  await settle(page);
  const row = dashboard.locator('xpath=..');
  for (const view of ['settings', 'run']) {
    await page.getByTestId(`swarm-out-view-${view}`).click();
    await settle(page);
    await expectFits(page, page.getByTestId('swarm-out-bar'), 'Swarm Out, its bar');
    await expectFits(page, row, `Swarm Out → ${view}`);
  }
});
