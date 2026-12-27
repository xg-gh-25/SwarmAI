import { test, expect } from '@playwright/test';

test('shows the built-in Brains', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  const panel = page.getByRole('region', { name: 'Brain' });
  await expect(panel).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  await expect(panel.getByTestId('hub-card-SwarmAI')).toBeVisible();
  await expect(panel.getByTestId('hub-card-builtin-general')).toBeVisible();
  await expect(panel.getByTestId('hub-new-brain')).toBeVisible();
});
