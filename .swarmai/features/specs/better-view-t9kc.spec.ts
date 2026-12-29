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

test('a long record is read to its end, and then nothing more is offered', { tag: '@start:long-unit' }, async ({ page }, info) => {
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  await page.getByTestId('cell-:better').click();
  await page.getByTestId('better-quiet-learned').click();
  const unit = page.getByTestId('better-unit').filter({ hasText: 'Read a long record to its end' });
  await unit.getByRole('button').first().click();
  await unit.getByText('Raw record').click();
  const record = unit.locator('pre');
  const more = unit.getByTestId('better-trace-more');
  await expect(record).toContainText('开头。');
  await expect(record).not.toContainText('结尾。');
  await expect(more).toBeVisible();
  // every press brings more of the text
  while (await more.isVisible()) {
    const shown = (await record.textContent())!.length;
    await more.click();
    await expect.poll(async () => (await record.textContent())!.length).toBeGreaterThan(shown);
  }
  await expect(record).toContainText(`开头。${'这一段要能一直读到最后。'.repeat(1000)}结尾。`);
  await record.evaluate((e) => { e.scrollTop = e.scrollHeight; e.scrollIntoView({ block: 'end' }); });
  await info.attach('read to its end', { body: await page.screenshot(), contentType: 'image/png' });
});
