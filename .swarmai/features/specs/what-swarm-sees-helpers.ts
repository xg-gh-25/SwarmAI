import { expect, type Locator, type Page } from '@playwright/test';
import { freshTab } from './chat-helpers';

const box = async (l: Locator) => (await l.boundingBox())!;

/** The button of the panel. */
export const layers = (page: Page) => page.getByRole('button', { name: 'What Swarm sees in this chat' }).filter({ visible: true });

/** A chat that was answered once, with the panel open over it. */
export async function openThePanel(page: Page) {
  const { input } = await freshTab(page);
  await input.fill('Where should the export button go in Atlas, next to the file tree? [fm:hello]');
  await input.press('Enter');
  await expect(page.getByText('Hello from the scripted model.').filter({ visible: true }).last()).toBeVisible({ timeout: 60_000 });
  const button = layers(page);
  await button.click();
  const panel = page.getByTestId('sees-panel');
  await expect(panel.getByTestId('sees-verdict')).toContainText('No passwords or keys in it.');
  return { input, button, panel };
}

/** The open panel stands right above *button*, their right edges in line, inside the window,
 *  beside the left nav and under the tabs: at any app zoom. */
export async function standsByItsButton(page: Page, button: Locator) {
  const panel = page.getByTestId('sees-panel');
  await expect(panel).toBeInViewport({ ratio: 1 });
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
const sum = (all: string[]) => all.map(tokens).reduce((a, b) => a + b, 0);

/** Every context file by its name, with how it is loaded and its size, nothing of it cut; what
 *  the groups and the page say in all is what the rows say. */
export async function listsTheFiles(page: Page) {
  const list = page.getByTestId('sees-list');
  await expect(list.locator('.sw-row code')).toHaveText(FILES);
  const row = (id: string) => list.getByTestId(`sees-part-${id}`);
  await expect(row('identity').locator('i')).toHaveText('Whole');
  await expect(row('soul').locator('i')).toHaveText('What every chat needs');
  await expect(row('evolution').locator('i')).toHaveText('Rules only');
  await expect(row('evolution').locator('em')).toHaveText(/^[\d.]+K? of [\d.]+K?$/);
  await expect(row('timeline').locator('i')).toHaveText('Month summaries');
  expect(await list.locator('.sw-row :is(code, em)').evaluateAll((cells) => cells.filter((c) => c.scrollWidth > c.clientWidth + 1).map((c) => c.textContent))).toEqual([]);
  const rows = await list.locator('button.sw-row em').allInnerTexts();
  const groups = await list.locator('h4 em').allInnerTexts();
  expect(groups).toHaveLength(4);
  // a group is said to a K from 10K on, so it may be half of one off, and so may the whole
  expect(Math.abs(sum(rows) - sum(groups))).toBeLessThanOrEqual(1_600);
  expect(Math.abs(sum(rows) - tokens(await page.getByTestId('sees-verdict').locator('b').innerText()))).toBeLessThanOrEqual(1_100);
}

/** Press *row*: its name is what the Canvas shows, the panel is as big as it was and stands by
 *  its button, the row is at its height all the way while the Canvas unfolds, and no dialog but
 *  the panel is open. */
export async function readsInTheCanvas(page: Page, row: Locator, name: string) {
  const panel = page.getByTestId('sees-panel');
  await row.scrollIntoViewIfNeeded();
  const before = await box(panel);
  const at = (await box(row)).y;
  // where the row is in every frame from the press on
  await row.evaluate((el) => {
    const w = window as unknown as { rowSeen: number[]; rowDone: boolean };
    w.rowSeen = [];
    w.rowDone = false;
    const until = performance.now() + 900;
    // asked for after the frame's own work: what is read is what is painted
    const next = () => setTimeout(() => requestAnimationFrame(look), 0);
    const look = () => { w.rowSeen.push(el.getBoundingClientRect().top); if (performance.now() < until) next(); else w.rowDone = true; };
    next();
  });
  await row.click();
  await expect(page.getByTestId('canvas-browsing-row')).toContainText(name);
  await expect(row).toHaveAttribute('data-on', 'true');
  await expect(page.getByTestId('sees-strip')).toBeInViewport({ ratio: 1 });
  await standsByItsButton(page, layers(page));
  await page.waitForFunction(() => (window as unknown as { rowDone: boolean }).rowDone);
  const seen = await page.evaluate(() => (window as unknown as { rowSeen: number[] }).rowSeen);
  expect(Math.max(...seen.map((y) => Math.abs(y - at)))).toBeLessThanOrEqual(2);
  const after = await box(panel);
  expect(Math.abs(after.height - before.height)).toBeLessThanOrEqual(1);
  await expect(page.getByRole('dialog').filter({ visible: true })).toHaveCount(1);
  return { widthKept: Math.abs(after.width - before.width) <= 1 };
}
