import { test, expect } from '@playwright/test';

test('a fresh install says it is too early, never a number', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  await page.getByTestId('cell-:better').click();
  const view = page.getByTestId('better-view');
  await expect(view.getByTestId('place-title')).toHaveText('Too early to say whether it is getting better');
  await expect(view.getByTestId('better-weeks')).toHaveCount(0);
});

test('what was learned and how it learns are one click under it', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  await page.getByTestId('cell-:better').click();
  await page.getByTestId('better-quiet-learned').click();
  await expect(page.getByTestId('better-learned-summary')).toBeVisible();
  await page.getByTestId('better-quiet-how').click();
  // drawn when there is room, the same in words when there is not
  const width = async (id: string) => (await page.getByTestId(id).boundingBox())?.width ?? 0;
  await expect.poll(async () => Math.max(await width('better-how-diagram'), await width('better-how-words'))).toBeGreaterThan(300);
});
