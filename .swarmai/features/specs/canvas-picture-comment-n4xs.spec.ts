import { test, expect, type Locator, type Page } from '@playwright/test';
import { freshTab, tabList } from './chat-helpers';

// 800 × 400 px, its quarters red | green over blue | yellow (fixtures/model/scripts/canvas-picture)
const BOX = { x: 0.6, y: 0.1, w: 0.2, h: 0.25 };                             // in the green one
const picture = (page: Page) => page.getByTestId('image-stage').locator('img');

/** The box as fractions of the picture, as they are drawn. */
async function placed(page: Page, box: Locator) {
  const [p, b] = [(await picture(page).boundingBox())!, (await box.boundingBox())!];
  return [(b.x - p.x) / p.width, (b.y - p.y) / p.height, b.width / p.width, b.height / p.height];
}
const near = (got: number[]) => got.every((v, i) => Math.abs(v - [BOX.x, BOX.y, BOX.w, BOX.h][i]) < 0.012);

test('a box on a picture goes to the chat with its comment and its crop', { tag: '@start:chat' }, async ({ page, request }) => {
  test.setTimeout(180_000);
  const api = process.env.VITE_API_URL;
  const { input } = await freshTab(page);
  await input.fill('canvas picture walk [fm:canvas-picture]');
  await input.press('Enter');
  const named = page.getByText('Knowledge/Reports/walk-home.png').filter({ visible: true }).last();
  await expect(named).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText('Finished', { exact: true }).filter({ visible: true })).toBeVisible({ timeout: 30_000 });
  await named.click();
  await expect(picture(page)).toBeVisible();

  // comment mode: a drag draws a box, and the comment box opens under it
  const mode = page.getByTestId('image-comment-mode');
  await expect(mode).toBeEnabled();
  await mode.click();
  const p = (await picture(page).boundingBox())!;
  await page.mouse.move(p.x + BOX.x * p.width, p.y + BOX.y * p.height);
  await page.mouse.down();
  await page.mouse.move(p.x + (BOX.x + BOX.w) * p.width, p.y + (BOX.y + BOX.h) * p.height, { steps: 5 });
  await page.mouse.up();
  await expect(page.getByTestId('image-comment-box')).toBeInViewport({ ratio: 1 });
  expect(near(await placed(page, page.getByTestId('image-box-new')))).toBe(true);
  await page.getByTestId('image-comment-input').fill('this button is too small');
  await page.getByTestId('image-comment-add').click();
  await expect(page.getByTestId('review-tray-count')).toHaveAttribute('aria-label', '1 comment');

  // it stays on its place at another zoom, and is there after a reload
  const box = page.getByTestId('image-box');
  for (let i = 0; i < 3; i++) await page.getByRole('button', { name: 'Zoom in' }).click();
  await expect.poll(async () => near(await placed(page, box))).toBe(true);
  const sessions = await (await request.get(`${api}/api/chat/sessions?limit=20`)).json() as { id: string; title?: string }[];
  const sid = sessions.find((s) => (s.title ?? '').includes('canvas picture walk'))!.id;
  const stored = async () => (await (await request.get(`${api}/api/canvas/session/${sid}/comments`)).json()).comments as { state: string }[];
  await expect.poll(async () => (await stored()).length).toBe(1);
  await page.reload();
  await tabList(page).filter({ hasText: 'canvas picture walk' }).last().click();
  await expect(named).toBeVisible({ timeout: 30_000 });
  await named.click();
  await expect.poll(async () => near(await placed(page, box))).toBe(true);
  await expect(box.getByTestId('image-box-number')).toHaveText('1');

  // Send: the message shows the words, the place and the crop
  await page.getByTestId('review-tray-send').click();
  await expect(page.getByText('this button is too small').filter({ visible: true }).last()).toBeVisible({ timeout: 30_000 });
  const crop = page.getByTestId('chat-picture').filter({ visible: true });
  await expect(crop).toHaveCount(1);
  await expect.poll(() => crop.locator('img').evaluate((el: HTMLImageElement) => el.naturalWidth)).toBeGreaterThan(0);
  // none waits any more, none is on its way (what became of them is said after the turn)
  await expect(page.getByTestId('review-tray-count')).toHaveCount(0, { timeout: 30_000 });
  await expect(page.getByTestId('review-tray-going')).toHaveCount(0, { timeout: 30_000 });
  expect((await stored())[0].state).not.toBe('pending');

  const rows = await (await request.get(`${api}/api/chat/sessions/${sid}/messages`)).json() as
    { role: string; content: { type: string; text?: string; _filename?: string; source?: { sha256?: string } }[] }[];
  const carrying = rows.filter((m) => m.role === 'user' && JSON.stringify(m.content).includes('Review feedback'));
  expect(carrying).toHaveLength(1);
  const text = carrying[0].content.map((c) => c.text ?? '').join('\n');
  const [, x, y, w, h] = /walk-home\.png[\s\S]*this button is too small\s+\(box, top(?: right)?: x (\d+), y (\d+), (\d+) × (\d+) px of the 800 × 400 px picture; crop: walk-home-box-1-\S+\)/.exec(text)!.map(Number);
  expect([x, y, w, h].map((v, i) => Math.abs(v - [480, 40, 160, 100][i]) <= 8)).toEqual([true, true, true, true]);

  // the agent gets the picture under the name the comment gives it
  expect(text).toContain(`crop: ${carrying[0].content.find((c) => c.type === 'image')!._filename})`);

  // the crop is that part of the original: all green, the box with 40 px round it
  const sha = carrying[0].content.find((c) => c.type === 'image')!.source!.sha256!;
  const bytes = (await (await request.get(`${api}/api/canvas/pictures/${sha}`)).body()).toString('base64');
  const seen = await page.evaluate(async (b64) => {
    const img = new Image();
    img.src = `data:image/png;base64,${b64}`;
    await img.decode();
    const c = Object.assign(document.createElement('canvas'), { width: img.naturalWidth, height: img.naturalHeight });
    const g = c.getContext('2d')!;
    g.drawImage(img, 0, 0);
    const at = (px: number, py: number) => [...g.getImageData(px, py, 1, 1).data.slice(0, 3)];
    return { size: [c.width, c.height], colours: [at(1, 1), at(c.width >> 1, c.height >> 1), at(c.width - 2, c.height - 2)] };
  }, bytes);
  expect(seen.colours).toEqual([[40, 160, 60], [40, 160, 60], [40, 160, 60]]);
  expect(seen.size).toEqual([w + 80, Math.min(y, 40) + h + 40]);

  // the picture in the message opens as a file that is looked at, and takes comments
  await crop.click();
  await expect(page.getByTestId('canvas-browsing-row')).toContainText('walk-home-box-1');
  await expect(picture(page)).toBeVisible();
  await expect(page.getByTestId('image-comment-mode')).toBeEnabled();
});
