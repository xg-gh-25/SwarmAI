import { test, expect } from '@playwright/test';
import { freshTab } from './chat-helpers';

// What fails here fails only in the sandbox the Canvas shows a page in, and before the page's
// last byte: a real browser is the one place where the app's first script in the page
// (backend/templates/canvas/load.js) can be seen to hear it.
test('a page whose script fails on load says so in one line, and the agent is told', { tag: '@start:chat' }, async ({ page }, info) => {
  test.setTimeout(180_000);
  const { input } = await freshTab(page);
  await input.fill('canvas page failed walk [fm:canvas-page-failed]');
  await input.press('Enter');
  const named = (name: string) => page.getByText(`Knowledge/Reports/${name}`).filter({ visible: true }).last();
  await expect(named('walk-fine.html')).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText('Finished', { exact: true }).filter({ visible: true })).toBeVisible({ timeout: 30_000 });
  const html = page.frameLocator('[data-testid="html-preview-iframe"]');
  const line = page.getByTestId('page-failed');

  // the page that is all there: no line, also when a press makes it throw
  await named('walk-fine.html').click();
  await expect(html.locator('h1')).toHaveText('All of it is here');
  await expect(page.getByTestId('html-comment-mode')).toBeEnabled();        // the page's last script has greeted
  const thrown = page.waitForEvent('pageerror');
  await html.locator('#throws').click();
  await thrown;
  await expect(line).toHaveCount(0);

  // the mockup that stays empty: one quiet line above it, covering nothing
  await named('walk-mockup.html').click();
  await expect(line).toHaveCount(1);
  await expect(line).toBeInViewport({ ratio: 1 });
  await expect(line).toContainText('This page may not show fully here');
  await expect(line).not.toContainText('contentDocument');
  const frame = page.getByTestId('html-preview-iframe');
  await expect(frame).toHaveAttribute('sandbox', 'allow-scripts allow-popups');
  const [l, f] = [(await line.boundingBox())!, (await frame.boundingBox())!];
  expect(l.y + l.height).toBeLessThanOrEqual(f.y + 1);
  await info.attach('the line', { body: await page.screenshot(), contentType: 'image/png' });
  // the line takes no press for a moment after it came (usePressGuard): pressed until it does
  const said = page.getByTestId('page-failed-text');
  await expect(async () => {
    if (!(await said.isVisible())) await line.getByRole('button', { name: 'Details' }).click();
    await expect(said).toBeVisible({ timeout: 300 });
  }).toPass({ timeout: 10_000 });
  await expect(said).toHaveText("TypeError: Cannot read properties of null (reading 'addEventListener')");
  const opened = page.waitForRequest((r) => r.url().includes('/workspace/content-url') && r.url().includes('walk-mockup.html'));
  await line.getByRole('button', { name: /browser/ }).click();
  await opened;

  // the agent hears of it with the next message
  const sent = page.waitForRequest((r) => r.method() === 'POST' && r.url().includes('/api/chat') && (r.postData() ?? '').includes('what do you see'));
  await input.fill('what do you see');
  await input.press('Enter');
  const { editor_context: shown } = JSON.parse((await sent).postData()!) as { editor_context: { canvas: { file: Record<string, unknown> } } };
  expect(shown.canvas.file).toMatchObject({ page_failed: 'refused', page_error: expect.stringContaining('addEventListener') });
  expect(String(shown.canvas.file.path)).toContain('walk-mockup.html');
});
