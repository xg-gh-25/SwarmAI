import { test, expect } from '@playwright/test';

test('shows what Swarm knows, opens one Brain and goes home', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  const panel = page.getByRole('region', { name: 'Brain' });
  await expect(panel).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  for (const cell of ['SwarmAI', ':general', ':memory', ':library', ':better', ':new']) await expect(panel.getByTestId(`cell-${cell}`)).toBeVisible();

  await panel.getByTestId('cell-SwarmAI').click();
  await expect(panel.getByTestId('place-title')).toContainText('SwarmAI');
  await expect(panel.getByTestId('part-knowledge')).toBeVisible();
  await expect(panel.getByTestId('brains-item-SwarmAI')).toHaveAttribute('aria-current', 'page');

  await panel.getByTestId('brains-item-:general').click();
  await expect(panel.getByTestId('general-brain')).toBeVisible();

  await panel.getByTestId('brains-item-:home').click();
  await expect(panel.getByTestId('honeycomb')).toBeVisible();
});
