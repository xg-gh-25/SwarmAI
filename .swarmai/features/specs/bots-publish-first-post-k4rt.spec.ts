import { test, expect } from '@playwright/test';
import { fillWindow, inTheWindow, openPublisher } from './publish-helpers';

// A publishing Bot from nothing to a post that is out (design 2026-12-29-publishing-bot). The
// writing sessions, the checks, the drawing and the window are the product's own; the model, the
// platform and the person's hands in its window are stand-ins (fixtures/model, fixtures/publish_bot).
// Both windows' projects run against one backend, so only the first (regular) acts.
test('a Bot is added, writes a post, and the person publishes it', { tag: '@start:publish-new' }, async ({ page, request }, testInfo) => {
  test.setTimeout(240_000);
  if (testInfo.project.name !== 'regular') {
    const work = await openPublisher(page);
    await expect(work.getByTestId('publish-just-published')).toBeVisible();
    return;
  }
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  await page.getByTestId('bots-item-add').click();
  const work = page.getByTestId('bots-work');
  await work.getByTestId('publish-set-up').click();
  await expect(work.getByTestId('publish-missing')).toContainText('at least one subject is needed');
  await work.getByTestId('publish-line-name-0').fill('Balcony vegetables');
  await work.getByTestId('publish-line-about-0').fill('What a pot can grow, and what "good soil" means');
  await work.getByTestId('publish-type-folder').fill(process.env.PUBLISH_MATERIAL ?? '');
  await work.getByTestId('publish-type-folder-go').click();
  await work.getByTestId('publish-set-up-save').click();
  await expect(work.getByTestId('publish-sign-in-once')).toBeVisible();
  await work.getByTestId('publish-sign-in-later').click();

  // the first post is asked for now; the page says where it is, then shows it with its pages
  await work.getByTestId('publish-make').click();
  await expect(work.getByTestId('publish-writing')).toBeVisible();
  await expect(work.getByTestId('publish-note')).toBeVisible({ timeout: 120_000 });
  await expect(work.getByTestId('publish-title')).toHaveValue('A third is enough');
  await expect(work.getByTestId('publish-see-review')).toContainText('1 thing');
  await expect(work.getByTestId('publish-see-sources')).toContainText('1 document');
  const picture = work.getByTestId('publish-page');
  await expect.poll(() => picture.evaluate((e: HTMLImageElement) => e.naturalWidth)).toBe(1080);
  await work.getByTestId('publish-next').click();
  await expect(picture).toHaveAttribute('alt', 'Page 2 of 3');
  // the other topic it proposed waits
  await expect(work.getByTestId('publish-topic')).toHaveCount(1);
  await expect(work.getByTestId('publish-topic')).toContainText('Why water runs past the roots');

  // changed in place: too long is said while it is typed, and what is stored survives a reload
  await work.getByTestId('publish-title').fill('A "third" of new soil is enough for every pot you have');
  await expect(work.getByTestId('publish-upload')).toBeDisabled();
  await expect(work.getByTestId('publish-problems')).toContainText('it needs 6 to 20');
  await work.getByTestId('publish-title').fill('A "third" is enough');
  const stored = page.waitForResponse((r) => r.request().method() === 'PUT' && r.ok());
  await work.getByTestId('publish-title').blur();
  await stored;
  await openPublisher(page);
  await expect(work.getByTestId('publish-title')).toHaveValue('A "third" is enough');

  // put away, and taken back at once; then for good, and brought back from the end of the page
  await work.getByTestId('publish-drop').click();
  await expect(work.getByTestId('publish-note')).toHaveCount(0);
  await page.getByTestId('bots-undo').click();
  await expect(work.getByTestId('publish-note')).toBeVisible();
  await work.getByTestId('publish-drop').click();
  await expect(page.getByTestId('bots-undo')).toHaveCount(0, { timeout: 30_000 });
  await work.getByTestId('bot-rest-dropped').click();
  await work.getByRole('button', { name: /A "third" is enough/ }).click();
  await work.getByTestId('publish-bring-back').click();
  await expect(work.getByTestId('publish-note')).toBeVisible();

  // the window is filled in up to the press that is the person's
  await fillWindow(page, request);
  await expect(work.getByTestId('bot-title')).toContainText('waiting for you to publish');
  const platform = inTheWindow(request);
  await expect.poll(platform.form).toMatchObject({ files: 3, title: 'A "third" is enough', declared: true, published: '' });
  // closed before that: the post is ready again and nothing is lost
  await platform.close();
  await expect(work.getByTestId('publish-window-error')).toContainText('nothing is lost', { timeout: 30_000 });
  await expect(work.getByTestId('publish-title')).toHaveValue('A "third" is enough');

  await fillWindow(page, request);
  await platform.press('publish');
  await expect.poll(async () => (await platform.form()).published).toBe('the person');
  await work.getByTestId('publish-done').click();
  await expect(work.getByTestId('publish-just-published')).toContainText('You said it is out');

  // the numbers page is read once and says what it does not give
  await work.getByTestId('publish-update').click();
  await work.getByTestId('publish-row').click();
  await expect(work.getByTestId('publish-by-day')).toContainText('640', { timeout: 30_000 });
  await expect(work.getByTestId('publish-unsaid')).toContainText('Impressions, Cover click rate, New followers');
});
