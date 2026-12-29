import { test, expect } from '@playwright/test';
import { freshTab } from './chat-helpers';

// What a page in the Canvas can read is the browser's to say (its frame has no origin), so it is
// asked in one. The sandbox's proxy adds the person's key to every request, the page's too: here
// the page is refused although the backend would answer it. In the app it has no key at all
// (backend/tests/test_canvas_any_file.py).
test('a page and a note outside the workspace open read-only, and the page reads nothing else', { tag: '@start:chat' }, async ({ page, request }, info) => {
  test.setTimeout(180_000);
  const { input } = await freshTab(page);
  await input.fill('a page from elsewhere [fm:canvas-elsewhere-page]');
  await input.press('Enter');
  const frame = page.getByTestId('html-preview-iframe');
  const html = page.frameLocator('[data-testid="html-preview-iframe"]');
  await expect(html.locator('h1')).toHaveText('A page from elsewhere', { timeout: 60_000 });
  const line = page.getByTestId('readonly-banner').filter({ visible: true });
  await expect(line).toHaveText('This file is outside the workspace, so it is read-only here.');
  await expect(line).toBeInViewport({ ratio: 1 });

  // the file it asks for is there, and the person's own key opens it
  const hosts = `${process.env.VITE_API_URL}/api/workspace/file?path=${encodeURIComponent('/etc/hosts')}`;
  expect((await request.get(hosts)).status()).toBe(200);
  await expect(html.locator('#got')).toHaveText('ticket nothing nothing nothing nothing');
  await expect(frame).toHaveAttribute('sandbox', 'allow-scripts allow-popups');
  await info.attach('the page', { body: await page.screenshot(), contentType: 'image/png' });

  await expect(page.getByText('The page is open.').filter({ visible: true })).toBeVisible({ timeout: 30_000 });
  await input.fill('the note [fm:canvas-elsewhere-note]');
  await input.press('Enter');
  await expect(page.getByRole('heading', { name: 'A note from elsewhere' })).toBeVisible({ timeout: 60_000 });
  await expect(line).toHaveText('This file is outside the workspace, so it is read-only here.');
  const dot = page.getByAltText('dot');
  await expect.poll(() => dot.evaluate((i: HTMLImageElement) => i.naturalWidth)).toBe(1);
  await info.attach('the note', { body: await page.screenshot(), contentType: 'image/png' });
});
