import { test, expect } from '@playwright/test';

// The entries are stand-ins (a fresh install has learned nothing yet); the files are real.
const ENTRY = { source: 'memory', type: 'pitfall', section: 'Pitfalls', date: '2026-12-20', id: '', label: '',
  title: 'Never use git stash in a shared checkout', text: 'It takes the changes of every session.', anchor: null };
const graph = (entries: object[]) => ({ nodes: [], entries, total: entries.length });

test('an entry opens in place and its file beside the page', { tag: '@start:home' }, async ({ page }) => {
  await page.route((u) => u.pathname.endsWith('/api/eval/brain-graph'), (r) =>
    r.fulfill({ json: graph(new URL(r.request().url()).searchParams.get('source') === 'memory' ? [ENTRY] : []) }));
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  await page.getByTestId('cell-:memory').click();
  const view = page.getByTestId('memory-view');
  await expect(view).toBeVisible();
  await view.getByRole('button', { name: /Never use git stash/ }).click();
  await expect(view.getByText('It takes the changes of every session.')).toBeVisible();
  await view.getByTestId('memory-entry-file').click();
  const file = page.getByTestId('page-file');
  await expect(file).toBeVisible();
  await expect(file).toBeInViewport({ ratio: 1 });
  await expect(file.getByText('MEMORY.md').first()).toBeVisible();
  await expect(view).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(file).toBeHidden();
  await expect(view).toBeVisible();
});

test('the files every reply carries have a cell of their own; one opens beside the page', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  await page.getByTestId('cell-:files').click();
  await expect(page.getByTestId('memory-load-size')).toBeVisible();
  await page.getByTestId('memory-file-MEMORY.md').click();
  await expect(page.getByTestId('page-file').getByText('MEMORY.md').first()).toBeVisible();
  await expect(page.getByTestId('context-files-view')).toBeVisible();
});
