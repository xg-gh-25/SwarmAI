import { test, expect } from '@playwright/test';
import { freshTab } from './chat-helpers';

const FIRST = '# Walk plan\n\nThe opening paragraph is much too long.\n\n- first step\n- second step\n\nThe closing paragraph stays.\n';
const NEXT = '# Walk plan\n\nA new line on top.\n\nThe opening paragraph is short.\n\n- first step\n- 2nd step\n\nThe closing paragraph stays.\n';

test('a round of comments: what became of each, the changes, one taken back, the first version again', { tag: '@start:chat' }, async ({ page, request }) => {
  test.setTimeout(180_000);
  const api = process.env.VITE_API_URL;
  const { input } = await freshTab(page);
  await input.fill('canvas round walk [fm:canvas-round]');
  await input.press('Enter');
  const named = page.getByText('Knowledge/Reports/walk-plan.md').filter({ visible: true }).last();
  await expect(named).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText('Finished', { exact: true }).filter({ visible: true })).toBeVisible({ timeout: 30_000 });
  const disk = async () => (await (await request.get(`${api}/api/workspace/file`, { params: { path: 'Knowledge/Reports/walk-plan.md' } })).json()).content as string;
  expect(await disk()).toBe(FIRST);

  await named.click();
  const preview = page.getByTestId('markdown-preview-box');
  const versions = page.getByTestId('versions');
  // the walk before this one, in the other window size, may have left versions of the same file
  await expect(versions).toContainText(/v\d/);
  const base = Number(/v(\d+)/.exec(await versions.innerText())![1]);
  const v = (after: number) => `v${base + after}`;
  const comment = async (on: string, words: string) => {
    await preview.getByText(on).dblclick({ position: { x: 6, y: 8 } });
    await page.getByTestId('selection-comment-btn').click();
    await page.getByTestId('selection-comment-input').fill(words);
    await page.getByTestId('selection-comment-add').click();
  };
  await comment('The opening paragraph', 'make it shorter [fm:canvas-round-edit]');
  await comment('The closing paragraph', 'say who does it [fm:canvas-round-edit]');
  await page.getByTestId('review-tray-send').click();

  // the turn is over: the bar says it once, the list says it of each comment
  const words = page.getByTestId('round-words');
  await expect(words).toHaveText(/1 changed · 1 not/, { timeout: 60_000 });
  await expect(versions).toContainText(v(1));
  await expect(preview).toContainText('The opening paragraph is short.');
  await words.click();
  const list = page.getByTestId('review-tray-list');
  await expect(list).toBeInViewport({ ratio: 1 });
  await expect(list.getByTestId('round-outcome')).toHaveText([/changed here/, /no visible change/]);

  // to the change of the first one: the old words struck through, the new ones marked
  await list.getByTestId('round-go').first().click();
  await expect(list).toHaveCount(0);
  const current = preview.locator('.md-change[data-current]');
  await expect(current).toContainText('The opening paragraph is');
  await expect(current.locator('ins')).toHaveText('short');
  await expect(current.locator('del')).toHaveText('much too long');
  await expect(current).toBeInViewport();
  await expect(preview.getByTestId('change')).toHaveCount(3);
  await expect(page.getByTestId('change-at')).toHaveText('2 / 3');
  await page.getByTestId('change-next').click();
  await expect(current).toContainText('2nd step');
  await expect(current.locator('del')).toHaveText('second');

  // take that one back: only its line is the old one again
  await current.getByTestId('take-back').click();
  await expect.poll(disk).toBe(NEXT.replace('2nd', 'second'));
  await expect(preview.getByTestId('change')).toHaveCount(2);
  await expect(page.getByTestId('block-edit-changed')).toBeInViewport({ ratio: 1 });
  await expect(versions).toContainText(v(2));

  // the first version: looked at in the file's place, then made the file again
  await versions.click();
  const menu = page.getByTestId('versions-menu');
  await expect(menu).toBeInViewport({ ratio: 1 });
  const row = (n: number) => menu.getByTestId('version-row').nth(n);
  await expect(row(0)).toHaveText(new RegExp(`^${v(2)}\\s*You edited it`));
  await expect(row(1)).toHaveText(new RegExp(`^${v(1)}\\s*Swarm changed it after 2 comments`));
  await expect(row(2)).toHaveText(new RegExp(`^${v(0)}\\s*${base === 1 ? 'Swarm created it' : ''}`));
  await row(2).click();
  await expect(page.getByTestId('version-line')).toContainText(`You are looking at ${v(0)}`);
  await expect(page.getByTestId('version-view')).toContainText('The opening paragraph is much too long.');
  expect(await disk()).toBe(NEXT.replace('2nd', 'second'));
  await page.getByTestId('version-restore').click();
  await expect.poll(disk).toBe(FIRST);
  await expect(page.getByTestId('version-view')).toHaveCount(0);
  await expect(preview).toContainText('The opening paragraph is much too long.');
  await expect(versions).toContainText(v(3));
  await expect(preview.getByTestId('change')).toHaveCount(0);
});
