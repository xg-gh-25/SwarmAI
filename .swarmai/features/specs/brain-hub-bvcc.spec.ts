import { test, expect } from '@playwright/test';

test('shows what Swarm knows, opens one Brain and goes home', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  const panel = page.getByRole('region', { name: 'Brain' });
  await expect(panel).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  for (const cell of ['SwarmAI', ':general', ':memory', ':files', ':library', ':better', ':new']) await expect(panel.getByTestId(`cell-${cell}`)).toBeVisible();

  await panel.getByTestId('cell-SwarmAI').click();
  await expect(panel.getByTestId('place-title')).toContainText('SwarmAI');
  await expect(panel.getByTestId('part-knowledge')).toBeVisible();
  await expect(panel.getByTestId('brains-item-SwarmAI')).toHaveAttribute('aria-current', 'page');

  // its file tree is in sight without scrolling; a file opens beside the page, the tree stays
  const files = panel.getByTestId('brain-files');
  const row = files.getByText('AGENTS.md', { exact: true });
  await expect(row).toBeInViewport();
  await row.click();
  await expect(page.getByTestId('page-file')).toBeVisible();
  await expect(row).toBeInViewport();
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('page-file')).toBeHidden();

  await panel.getByTestId('brains-item-:general').click();
  await expect(panel.getByTestId('general-brain')).toBeVisible();

  await panel.getByTestId('brains-item-:home').click();
  await expect(panel.getByTestId('honeycomb')).toBeVisible();
});
