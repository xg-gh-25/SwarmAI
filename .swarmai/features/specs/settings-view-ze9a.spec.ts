import { test, expect } from '@playwright/test';

test('opens with its pages, Escape closes', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-settings').click();
  const panel = page.getByRole('region', { name: 'Settings' });
  await expect(panel).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  const pages = panel.getByTestId('settings-rail');
  for (const name of ['General', 'Channels', 'LLM Models', 'Swarm AWS Account', 'Capabilities', 'Usage', 'Backup', 'System', 'About']) {
    await expect(pages.getByRole('button', { name, exact: true })).toBeVisible();
  }
  const about = pages.getByRole('button', { name: 'About', exact: true });
  await about.click();
  await expect(about).toHaveAttribute('aria-current', 'page');
  await page.keyboard.press('Escape');
  await expect(panel).toBeHidden();
});
