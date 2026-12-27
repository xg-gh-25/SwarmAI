import { test, expect } from '@playwright/test';

test('opens beside the decisions in Needs You, and Chats leads back', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('alerts-pill').click();
  await page.getByTestId('page-tab-todo').click();
  const panel = page.getByRole('region', { name: 'Needs You' });
  await expect(panel).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  await expect(panel.getByTestId('todo-overlay')).toBeVisible();
  await page.getByTestId('back-to-chats').click();
  await expect(panel).toBeHidden();
  await expect(page.getByTestId('chat-input')).toBeVisible();
});
