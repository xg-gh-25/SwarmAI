import { test, expect } from '@playwright/test';
import { freshTab } from './chat-helpers';

// The `earlier-output` start state holds two pages of earlier chats, recorded where the
// Outputs page reads them (fixtures/earlier_output/seed.py). The chat of the walk made
// nothing: what it opens must show as a file being looked at, never as its own output.
const NAV = 'Projects/Atlas/deliverables/2026-12-20-nav-study/index.html';

test('an earlier output is found by name and opened to look at', { tag: '@start:earlier-output' }, async ({ page }) => {
  await freshTab(page);
  // what the Outputs page calls it
  await page.getByTestId('nav-outputs').click();
  const there = page.getByTestId('outputs-page').getByText('Navigation study', { exact: true }).filter({ visible: true }).first();
  await expect(there).toBeVisible();
  await page.getByTestId('back-to-chats').click();

  const rail = page.getByTestId('canvas-resident-rail');
  if (await rail.isVisible()) await rail.click();
  const button = page.getByTestId('canvas-search-button');
  await button.click();
  const search = page.getByTestId('canvas-search');
  await expect(search).toBeInViewport({ ratio: 0.99 });      // WebKit rounds the panel's edge by half a pixel
  const field = search.getByTestId('canvas-search-field');
  await expect(field).toBeFocused();
  const hits = search.getByTestId('canvas-search-earlier').getByTestId('canvas-search-hit');
  await expect(hits.filter({ hasText: 'Navigation study' })).toContainText('Atlas');
  await expect(hits.filter({ hasText: 'Navigation study' })).toContainText('Today');
  await expect(hits.filter({ hasText: 'Pricing page' })).toHaveCount(1);       // no title of its own: its folder

  // Escape closes it, back on the button; typing narrows the list
  await field.press('Escape');
  await expect(search).toHaveCount(0);
  await expect(button).toBeFocused();
  await button.click();
  await field.fill('zzz nothing');
  await expect(search.getByTestId('canvas-search-status')).toHaveText('No output matches.');
  await field.fill('navigation');
  await expect(hits).toHaveCount(1);
  await expect(hits).toHaveAttribute('aria-selected', 'true');
  await field.press('Enter');

  await expect(search).toHaveCount(0);
  const row = page.getByTestId('canvas-browsing-row');
  await expect(row).toContainText('Navigation study');
  await expect(row).toHaveAttribute('title', `Navigation study\n${NAV}`);
  await expect(row).toBeInViewport({ ratio: 0.99 });
  await expect(page.getByTestId('canvas-output-row')).toHaveCount(0);
  await expect(page.frameLocator('[data-testid="canvas-content-column"] iframe').getByRole('heading', { name: 'Navigation study' })).toBeVisible();
});
