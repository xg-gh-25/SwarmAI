import { test, expect } from '@playwright/test';

test('a feed is added, switched off and removed, and asks for nothing without an effect', { tag: '@start:home' }, async ({ page }, info) => {
  const id = `walk-${info.project.name}`;             // both viewports run against one backend
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  await page.getByTestId('bots-item-signals').click();
  await page.getByTestId('bots-gear').click();
  const rows = page.getByTestId('inbox-feed-row');
  await expect(rows.first()).toBeVisible();
  await expect(rows.getByRole('combobox')).toHaveCount(0);
  await page.getByTestId('source-add-open').click();
  const form = page.getByTestId('source-add-form');
  await expect(form.getByRole('combobox')).toHaveCount(1);        // its type
  await form.getByTestId('add-id').fill(id);
  await form.getByTestId('add-name').fill(`Feed ${id}`);
  await form.scrollIntoViewIfNeeded();
  await info.attach('adding a feed', { body: await page.screenshot(), contentType: 'image/png' });
  await form.getByTestId('add-submit').click();
  const mine = rows.filter({ hasText: `Feed ${id}` });
  const on = mine.getByTestId('source-toggle');
  await expect(on).toHaveAttribute('aria-checked', 'true');
  await on.click();
  await expect(on).toHaveAttribute('aria-checked', 'false');
  await mine.getByTestId('source-delete').click();
  await mine.getByTestId('source-delete-confirm').click();
  await expect(mine).toHaveCount(0);
});
