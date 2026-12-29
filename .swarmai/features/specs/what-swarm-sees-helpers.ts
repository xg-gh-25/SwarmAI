import { expect, type Locator, type Page } from '@playwright/test';

/** The open panel stands right above *button*, their right edges in line, inside the window,
 *  beside the left nav and under the tabs, and its tip points at the button: at any app zoom. */
export async function standsByItsButton(page: Page, button: Locator) {
  const panel = page.getByTestId('sees-panel');
  await expect(panel).toBeInViewport({ ratio: 1 });
  const box = async (l: Locator) => (await l.boundingBox())!;
  // it flies out of the button's corner: measured once it has landed
  await expect.poll(async () => {
    const [p, b] = [await box(panel), await box(button)];
    return Math.abs(p.x + p.width - (b.x + b.width));
  }).toBeLessThanOrEqual(1.5);
  const [p, b, nav, tabs] = [await box(panel), await box(button), await box(page.getByTestId('left-sidebar')), await box(page.getByTestId('session-tab-bar'))];
  expect(p.y + p.height).toBeLessThanOrEqual(b.y);
  expect(b.y - (p.y + p.height)).toBeLessThanOrEqual(24);
  expect(p.x).toBeGreaterThanOrEqual(nav.x + nav.width);
  expect(p.y).toBeGreaterThanOrEqual(tabs.y + tabs.height);
}

const FILES = ['SOUL.md', 'AGENT.md', 'SWARMAI.md', 'SELF.md', 'IDENTITY.md', 'STEERING.md', 'TOOLS.md', 'USER.md', 'EVOLUTION.md', 'MEMORY.md', 'TIMELINE.md'];
/** '850', '6.4K' and '8.4K of 67K' as tokens in this chat. */
const tokens = (said: string) => parseFloat(said) * (/^[\d.]+K/.test(said) ? 1000 : 1);

/** One list names every context file whole, with how it is loaded and its size, and its total is the rows'. */
export async function listsTheFiles(page: Page) {
  const list = page.getByTestId('sees-files');
  await expect(list.locator('.sw-row code')).toHaveText(FILES);
  const row = (id: string) => list.getByTestId(`sees-part-${id}`);
  await expect(row('soul').locator('.sw-load')).toHaveText('Whole');
  await expect(row('evolution').locator('.sw-load')).toHaveText('Rules only: mistakes made more than once whole, the 12 newest others as titles');
  await expect(row('evolution').locator('em')).toHaveText(/^[\d.]+K? of [\d.]+K?$/);
  await expect(row('timeline').locator('.sw-load')).toHaveText('Month summaries only');
  // no file's name and no size is cut
  expect(await list.locator('.sw-row :is(code, em)').evaluateAll((cells) => cells.filter((c) => c.scrollWidth > c.clientWidth + 1).length)).toBe(0);
  const said = await page.getByTestId('sees-files-total').innerText();
  expect(said).toMatch(/^11 files, [\d.]+K tokens in every chat$/);
  const rows = (await list.locator('.sw-row em').allInnerTexts()).map(tokens).reduce((a, b) => a + b, 0);
  expect(Math.abs(rows - tokens(said.split(', ')[1]))).toBeLessThanOrEqual(50);      // the total is said to a tenth of a K
}
