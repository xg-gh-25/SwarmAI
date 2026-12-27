import { test, expect, type Page } from '@playwright/test';
import { freshTab, tabList } from './chat-helpers';

// The page is another origin in a sandboxed frame, and nothing but messages goes between it
// and the app: this walk is where the page's own half (backend/templates/canvas/page.js) runs.
const page_ = (page: Page) => page.frameLocator('[data-testid="html-preview-iframe"]');
const scrollOf = (page: Page) => page_(page).locator('html').evaluate((el) => Math.round(el.scrollTop));

test('comments on an HTML page and a Markdown file go out as one message', { tag: '@start:chat' }, async ({ page, request }) => {
  test.setTimeout(180_000);
  const api = process.env.VITE_API_URL;
  const { input } = await freshTab(page);
  await input.fill('canvas comments walk [fm:canvas-files]');
  await input.press('Enter');
  // an output by its name in the answer
  const named = (name: string) => page.getByText(`Knowledge/Reports/${name}`).filter({ visible: true }).last();
  const open = (name: string) => named(name).click();
  await expect(named('walk-notes.md')).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText('Finished', { exact: true }).filter({ visible: true })).toBeVisible({ timeout: 30_000 });
  const sessions = await (await request.get(`${api}/api/chat/sessions?limit=20`)).json() as { id: string; title?: string }[];
  const sid = sessions.find((s) => (s.title ?? '').includes('canvas comments walk'))!.id;
  const stored = async () => (await (await request.get(`${api}/api/canvas/session/${sid}/comments`)).json()).comments as
    { path: string; text: string; state: string; anchor: { kind: string; quote?: string; element_path?: string }; batch?: { client_id: string } }[];

  await open('walk-report.html');
  const lead = page_(page).locator('#lead');
  await expect(lead).toBeVisible();
  const mode = page.getByTestId('html-comment-mode');
  await expect(mode).toBeEnabled();

  // comment mode: the page gets none of the click; the box is right under the block
  await mode.click();
  await page_(page).locator('#own').click();
  await expect(page.getByTestId('comment-box-quote')).toHaveText('Press');
  await expect(page_(page).locator('#own')).toHaveText('Press');
  await page.keyboard.press('Escape');                                      // the box, not the mode
  await expect(page.getByTestId('html-comment-box')).toHaveCount(0);
  await expect(mode).toHaveAttribute('aria-pressed', 'true');
  await lead.click();
  const box = page.getByTestId('html-comment-box');
  await expect(box).toBeInViewport({ ratio: 1 });
  await expect(page.getByTestId('comment-box-quote')).toHaveText('Revenue grew by twelve percent in the third quarter.');
  const [b, l] = [await box.boundingBox(), await lead.boundingBox()];
  expect(b!.y - (l!.y + l!.height)).toBeGreaterThanOrEqual(0);
  expect(b!.y - (l!.y + l!.height)).toBeLessThan(16);
  await page.getByTestId('html-comment-input').fill('say which market');
  await page.getByTestId('html-comment-add').click();
  await expect(page.getByTestId('review-tray-count')).toHaveAttribute('aria-label', '1 comment');

  // out of comment mode the page is as always
  await page.keyboard.press('Escape');
  await expect(mode).toHaveAttribute('aria-pressed', 'false');
  await page_(page).locator('#own').click();
  await expect(page_(page).locator('#own')).toHaveText('pressed');

  // the page is written again while it is shown: it stays where it was
  await page_(page).locator('html').evaluate((el) => { location.hash = '#here'; el.scrollTop = 640; });
  await expect.poll(() => scrollOf(page)).toBe(640);
  // the page says where it is a frame later, and the app has heard it a frame after that
  await page_(page).locator('html').evaluate(() => new Promise((r) => { requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r))); }));
  const before = await page.getByTestId('html-preview-iframe').getAttribute('src');
  await page.getByTestId('bar-refresh').click();                            // the same reload a rewrite causes
  await expect(page.getByTestId('html-preview-iframe')).not.toHaveAttribute('src', before!);
  await expect(page_(page).locator('#own')).toHaveText('Press');           // it is the new load
  await expect.poll(() => scrollOf(page)).toBe(640);
  expect(await page_(page).locator('html').evaluate(() => location.hash)).toBe('#here');

  // the Markdown file: the same bar, the same list
  await open('walk-notes.md');
  const notes = page.getByTestId('markdown-preview-box');
  await notes.getByText('The opening paragraph').dblclick({ position: { x: 6, y: 8 } });
  await page.getByTestId('selection-comment-btn').click();
  await expect(page.getByTestId('selection-comment-popover')).toBeInViewport({ ratio: 1 });
  await page.getByTestId('selection-comment-input').fill('make it shorter');
  await page.getByTestId('selection-comment-add').click();
  await expect(page.getByTestId('review-tray-count')).toHaveAttribute('aria-label', '2 comments');

  // the app starts again: both are still there
  await expect.poll(async () => (await stored()).length).toBe(2);
  await page.reload();
  const mine = tabList(page).filter({ hasText: 'canvas comments walk' }).last();
  await mine.click();
  await expect(named('walk-report.html')).toBeVisible({ timeout: 30_000 });
  await open('walk-report.html');
  await expect(page.getByTestId('review-tray-count')).toHaveAttribute('aria-label', '2 comments');
  await page.getByTestId('review-tray-count').click();
  const list = page.getByTestId('review-tray-list');
  await expect(list).toBeInViewport({ ratio: 1 });
  await expect(list.getByTestId('review-tray-file')).toHaveText(['walk-report.html', 'walk-notes.md']);
  await page.keyboard.press('Escape');

  // Send: one message, both comments, each with its file, place and quote
  await page.getByTestId('review-tray-send').click();
  await expect(page.getByText('Review feedback on 2 files').filter({ visible: true }).first()).toBeVisible({ timeout: 30_000 });
  // none waits any more, none is on its way (what became of them is said after the turn)
  await expect(page.getByTestId('review-tray-count')).toHaveCount(0, { timeout: 30_000 });
  await expect(page.getByTestId('review-tray-going')).toHaveCount(0, { timeout: 30_000 });
  const sent = await stored();
  expect(sent.map((c) => c.state === 'pending')).toEqual([false, false]);
  const ids = new Set(sent.map((c) => c.batch!.client_id));
  expect(ids.size).toBe(1);
  const rows = await (await request.get(`${api}/api/chat/sessions/${sid}/messages`)).json() as
    { role: string; metadata?: { client_id?: string }; content: { type: string; text?: string }[] }[];
  const carrying = rows.filter((m) => m.role === 'user' && JSON.stringify(m.content).includes('Review feedback'));
  expect(carrying).toHaveLength(1);
  expect(carrying[0].metadata?.client_id).toBe([...ids][0]);                // marked with the message that carried them
  const text = carrying[0].content.map((c) => c.text ?? '').join('\n');
  expect(text).toMatch(/walk-report\.html[\s\S]*#lead[\s\S]*say which market\n {3}> Revenue grew by twelve percent/);
  expect(text).toMatch(/walk-notes\.md[\s\S]*make it shorter\n {3}> The/);
});
