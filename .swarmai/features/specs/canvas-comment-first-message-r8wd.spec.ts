import { test, expect } from '@playwright/test';
import { freshTab } from './chat-helpers';

test('a box on a pasted screenshot goes with the first message of a new chat', { tag: '@start:chat' }, async ({ page, request }) => {
  test.setTimeout(180_000);
  const api = process.env.VITE_API_URL;
  const { input } = await freshTab(page);
  const saves: string[] = [];
  page.on('request', (r) => { if (r.method() === 'POST' && r.url().includes('/comments')) saves.push(r.url()); });

  // a picture is pasted into the message box of the new chat, and opened from there
  await input.evaluate(async (el) => {
    const c = Object.assign(document.createElement('canvas'), { width: 800, height: 400 });
    const g = c.getContext('2d')!;
    g.fillStyle = '#28a03c';
    g.fillRect(0, 0, 800, 400);
    const blob = await new Promise<Blob>((done) => c.toBlob((b) => done(b!), 'image/png'));
    const data = new DataTransfer();
    data.items.add(new File([blob], 'first-shot.png', { type: 'image/png' }));
    el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
  });
  await page.getByTestId(/^attachment-open-/).filter({ visible: true }).click();
  const picture = page.getByTestId('image-stage').locator('img');
  await expect(picture).toBeVisible({ timeout: 20_000 });

  // the box and its words, before anything was said in this chat
  await page.getByTestId('image-comment-mode').click();
  const p = (await picture.boundingBox())!;
  await page.mouse.move(p.x + 0.2 * p.width, p.y + 0.2 * p.height);
  await page.mouse.down();
  await page.mouse.move(p.x + 0.5 * p.width, p.y + 0.6 * p.height, { steps: 5 });
  await page.mouse.up();
  await page.getByTestId('image-comment-input').fill('this part is too green [fm:hello]');
  await page.getByTestId('image-comment-add').click();
  await expect(page.getByTestId('review-tray-count')).toHaveAttribute('aria-label', '1 comment');
  await expect(page.getByTestId('image-box-number')).toHaveText('1');

  // the message box holds a picture the person put there: the comments are added to it, not sent
  await page.getByTestId('review-tray-send').click();
  await expect(input).toHaveValue(/this part is too green[\s\S]*of the 800 × 400 px picture; crop: first-shot-box-1-/);
  await expect(page.getByTestId('review-tray-count')).toHaveAttribute('aria-label', '1 comment');
  expect(saves).toEqual([]);

  // the first message takes them; then none waits here, and the chat's list says they were sent
  await input.press('Enter');
  await expect(page.getByTestId('chat-picture').filter({ visible: true })).toHaveCount(2, { timeout: 30_000 });
  await expect(page.getByTestId('review-tray-count')).toHaveCount(0, { timeout: 30_000 });
  await expect(page.getByTestId('review-tray-going')).toHaveCount(0, { timeout: 30_000 });
  const sent = saves.length ? /session\/([^/]+)\/comments/.exec(saves[0])![1] : '';
  expect(sent).not.toBe('');
  const stored = (await (await request.get(`${api}/api/canvas/session/${sent}/comments`)).json()).comments as
    { text: string; state: string; batch: object; anchor: { kind: string; box: number[]; size: number[] } }[];
  expect(stored).toHaveLength(1);
  expect(stored[0]).toMatchObject({ text: 'this part is too green [fm:hello]', batch: expect.anything(), anchor: { kind: 'region', size: [800, 400] } });
  expect(stored[0].state).not.toBe('pending');
  expect(stored[0].anchor.box.every((v, i) => Math.abs(v - [0.2, 0.2, 0.3, 0.4][i]) < 0.02)).toBe(true);

  // the agent got the words, the picture and the part cut out of it, in one message
  const rows = await (await request.get(`${api}/api/chat/sessions/${sent}/messages`)).json() as
    { role: string; content: { type: string; text?: string; _filename?: string }[] }[];
  const asked = rows.filter((m) => m.role === 'user');
  expect(asked).toHaveLength(1);
  expect(asked[0].content.filter((c) => c.type === 'image').map((c) => c._filename)).toEqual(['first-shot.png', expect.stringMatching(/^first-shot-box-1-.*\.png$/)]);
});
