import { test, expect } from '@playwright/test';
import { freshTab } from './chat-helpers';

// The page is another origin in a sandboxed frame: its own half of this
// (backend/templates/canvas/page.js) says which words were double-clicked, and only here is a
// double click a real one.
const PATH = 'Knowledge/Reports/walk-words.html';

test('a word of an HTML page is changed where it stands, and undone; a text the page writes itself gets a comment', { tag: '@start:chat' }, async ({ page, request }) => {
  test.setTimeout(180_000);
  const api = process.env.VITE_API_URL;
  const { input } = await freshTab(page);
  await input.fill('canvas page words walk [fm:canvas-page-words]');
  await input.press('Enter');
  const named = page.getByText(PATH).filter({ visible: true }).last();
  await expect(named).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText('Finished', { exact: true }).filter({ visible: true })).toBeVisible({ timeout: 30_000 });
  const disk = async () => (await (await request.get(`${api}/api/workspace/file`, { params: { path: PATH } })).json()).content as string;
  const before = await disk();

  await named.click();
  const html = page.frameLocator('[data-testid="html-preview-iframe"]');
  await expect(html.locator('#own')).toBeVisible();
  await expect(page.getByTestId('html-edit')).toBeEnabled();

  // the box has the file's own words, over the paragraph
  await html.getByText('prices were flat').dblclick();
  const box = page.getByRole('textbox', { name: 'Edit this text' });
  await expect(box).toBeFocused();
  await expect(page.getByTestId('page-edit')).toBeInViewport({ ratio: 1 });
  await expect(box).toHaveValue('Costs & prices were flat in the third quarter.');
  await expect(box).toBeEditable();                                         // a moment after a page's word opened it
  await box.fill('Costs & prices were stable in the third quarter.');
  await box.press('Enter');
  await expect(box).toHaveCount(0);
  await expect(html.locator('#own')).toHaveText('Costs & prices were stable in the third quarter.');
  expect(await disk()).toBe(before.replace('were flat in', 'were stable in'));   // not the string in the script

  const changed = page.getByTestId('block-edit-changed');
  await expect(changed).toBeInViewport({ ratio: 1 });
  await changed.getByRole('button', { name: 'Undo' }).click();
  await expect(html.locator('#own')).toHaveText('Costs & prices were flat in the third quarter.');
  await expect.poll(disk).toBe(before);

  // what a script of the page wrote is not in the file as text: say it to Swarm
  await expect(html.locator('#drawn')).toHaveText('Written by the page itself.');
  await html.locator('#drawn').dblclick();                                   // its middle: in a small window the page is tiny
  const comment = page.getByTestId('html-comment-box');
  await expect(comment).toBeInViewport({ ratio: 1 });
  await expect(page.getByTestId('comment-box-why')).toHaveText("This text is made by the page's own code, so tell Swarm what to change.");
  await expect(page.getByTestId('comment-box-quote')).toHaveText('Written by the page itself.');
  await expect(box).toHaveCount(0);
  expect(await disk()).toBe(before);
});
