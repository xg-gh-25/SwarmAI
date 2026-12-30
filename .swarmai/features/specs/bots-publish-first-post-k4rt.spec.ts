import { test, expect } from '@playwright/test';
import { openSocial, opened } from './publish-helpers';

// The Social Bot from nothing to one topic that is out on two platforms, by the person's own hands (design
// 2026-12-31-social-bot). The sessions' rules, the checks and the drawing are the product's own; the model and the
// platforms are stand-ins (fixtures/model, fixtures/publish_bot).
// Both windows' projects run against one backend, so only the first (regular) acts.
test('one topic is written for two platforms, and the person publishes each', { tag: '@start:publish-new' }, async ({ page, context }, testInfo) => {
  test.setTimeout(240_000);
  if (testInfo.project.name !== 'regular') {
    const work = await openSocial(page);
    await expect(work.getByTestId('social-done-row')).toHaveCount(2);
    return;
  }
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  await page.getByTestId('bots-item-add').click();
  const work = page.getByTestId('bots-work');
  await work.getByTestId('social-add-open').click();
  // what all platforms share, then the first platform; the other is turned on in the settings
  await expect(work.getByTestId('social-missing')).toContainText('at least one subject is needed');
  await work.getByTestId('publish-line-name-0').fill('Balcony vegetables');
  await work.getByTestId('publish-line-about-0').fill('What a pot can grow, and what "good soil" means');
  await work.getByTestId('publish-type-folder').fill(process.env.PUBLISH_MATERIAL ?? '');
  await work.getByTestId('publish-type-folder-go').click();
  await work.getByTestId('social-set-up-next').click();
  await work.getByTestId('social-first-x').click();
  await work.getByTestId('social-set-up-save').click();
  await expect(work.getByTestId('social-nothing')).toBeVisible();
  await page.getByTestId('bots-gear').click();
  const stored = page.waitForResponse((r) => r.request().method() === 'PUT' && r.url().endsWith('/xiaohongshu/settings') && r.ok());
  await page.getByTestId('social-on-xiaohongshu').click();
  await stored;

  // one press writes a topic for both, each in its own words, from the same evidence
  await openSocial(page);
  await work.getByTestId('social-make').click();
  await expect(work.getByTestId('social-run')).toBeVisible();
  await expect(work.getByTestId('social-row-xiaohongshu')).toHaveAttribute('data-is', 'ready', { timeout: 150_000 });
  await expect(work.getByTestId('social-row-x')).toHaveAttribute('data-is', 'ready', { timeout: 60_000 });
  await work.getByTestId('social-pick-xiaohongshu').click();
  await expect(work.getByTestId('social-title')).toHaveValue('Old soil gave me 9');
  const picture = work.getByTestId('publish-page');
  await expect.poll(() => picture.evaluate((e: HTMLImageElement) => e.naturalWidth)).toBe(1080);

  // changed in place: too long is said while it is typed; what is stored survives a reload
  await work.getByTestId('social-pick-x').click();
  const first = work.getByTestId('social-post-0');
  await first.fill('One "third" of new soil & 14 tomatoes. '.repeat(8));
  await expect(work.getByTestId('social-problems')).toContainText('at most 280 fit');
  await first.fill('One "third" of new soil & 14 tomatoes');
  const kept = page.waitForResponse((r) => r.request().method() === 'PUT' && r.url().includes('/x/notes/') && r.ok());
  await first.blur();
  await kept;
  await openSocial(page);
  await work.getByTestId('social-pick-x').click();
  await expect(first).toHaveValue('One "third" of new soil & 14 tomatoes');

  // X: its own window with the text in it, the second text under the link of the first
  const one = await opened(page, () => work.getByTestId('social-go-x').click());
  expect([one.host, one.pathname, one.searchParams.get('text')]).toEqual(['x.com', '/intent/tweet', 'One "third" of new soil & 14 tomatoes']);
  await work.getByTestId('social-link').fill('https://x.com/somebody/status/12?s=20');
  await work.getByTestId('social-out').click();
  await expect(work.getByTestId('social-row-x')).toContainText('1 of 2 out');
  const two = await opened(page, () => work.getByTestId('social-open').click());
  expect(two.searchParams.get('in_reply_to')).toBe('12');
  await work.getByTestId('social-out').click();
  await expect(work.getByTestId('social-row-x')).toHaveAttribute('data-is', 'published');

  // Xiaohongshu: by hand, a step at a time
  await work.getByTestId('social-go-xiaohongshu').click();
  await expect(work.getByTestId('social-tick')).toContainText('笔记含AI合成内容');
  await work.getByTestId('social-folder').click();
  await work.getByTestId('social-copy-title').click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe('Old soil gave me 9');
  const platform = await opened(page, () => work.getByTestId('social-open').click());
  expect(platform.host).toBe('creator.xiaohongshu.com');
  await work.getByTestId('social-copy-body').click();
  await work.getByTestId('social-copy-tags').click();
  await work.getByTestId('social-out').click();
  await expect(work.getByTestId('social-done-row')).toHaveCount(2);

  // both stand under their topic; the numbers are typed in
  await work.getByTestId('social-view-published').click();
  await expect(work.getByTestId('social-published-topic')).toHaveCount(1);
  await work.getByTestId('social-published-post').filter({ hasText: 'Xiaohongshu' }).click();
  await work.getByTestId('publish-type-in').click();
  await work.getByTestId('publish-n-views').fill('640');
  await work.getByTestId('publish-save-read').click();
  await expect(work.getByTestId('publish-by-day')).toContainText('640');
});
