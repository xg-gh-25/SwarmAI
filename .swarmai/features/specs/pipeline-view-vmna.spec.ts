import { test, expect } from '@playwright/test';

test('opens as a view of Swarm Out, and Chats leads back', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-swarm-out').click();
  await page.getByTestId('swarm-out-view-pipelines').click();
  const panel = page.getByTestId('pipeline-overlay');
  await expect(panel).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  await page.getByTestId('back-to-chats').click();
  await expect(panel).toBeHidden();
  await expect(page.getByTestId('chat-input')).toBeVisible();
});
