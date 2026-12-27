import { test, expect } from '@playwright/test';

test('opens from Bots, and Chats leads back', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  await page.getByTestId('bots-jobs-system').click();
  const panel = page.getByRole('region', { name: 'Bots' });
  await expect(panel).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  await expect(panel.getByTestId('jobs-pane')).toBeVisible();
  await page.getByTestId('back-to-chats').click();
  await expect(panel).toBeHidden();
  await expect(page.getByTestId('chat-input')).toBeVisible();
});
