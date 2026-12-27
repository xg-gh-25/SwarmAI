import { test, expect } from '@playwright/test';

test('what a search finds takes the place of what is new; clearing it brings that back', { tag: '@start:home' }, async ({ page }) => {
  await page.route((u) => u.pathname.endsWith('/api/library/search'), (r) => r.fulfill({ json: { query: 'uv', count: 1,
    hits: [{ source: 'Knowledge/Library/uv.md', title: 'uv', domain: 'library' }] } }));
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  await page.getByTestId('cell-:library').click();
  const view = page.getByTestId('library-view');
  await expect(view.getByTestId('library-week')).toBeVisible();
  const box = view.getByTestId('library-search');
  await box.fill('uv');
  await expect(view.getByTestId('library-search-hit')).toHaveCount(1);
  await expect(view.getByTestId('library-week')).toBeHidden();
  await box.press('Escape');
  await expect(view.getByTestId('library-week')).toBeVisible();
  await expect(view).toBeVisible();
});

test('the folders of the library are there by topic, and one can be added', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  await page.getByTestId('cell-:library').click();
  await page.getByTestId('library-quiet-topics').click();
  await expect(page.getByTestId('library-tree')).toBeVisible();
  await page.getByTestId('library-quiet-mounts').click();
  await expect(page.getByTestId('library-add-folder')).toBeVisible();
});
