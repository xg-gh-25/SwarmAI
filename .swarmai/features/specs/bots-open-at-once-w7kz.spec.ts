import { test, expect, type Page, type Request, type TestInfo } from '@playwright/test';
import { freshTab, newTabButton, tabList, view } from './chat-helpers';

/** How soon a page the person opened shows what it is about: well before the background
 *  answers (6 s late, fixtures/busy_app/relay.py), which is what a page that waits behind them
 *  would take. Not a tighter clock: other walks run beside this one, and at 1.5 s it failed on
 *  a busy machine with nothing wrong. */
const SOON = { timeout: 4_000 };
const CHATS = 6;

/** The page's requests go through the busy backend (fixtures/busy_app/relay.py): its slow
 *  answers and endless chats hold the browser's connections, which a held route would not. */
async function throughTheBusyBackend(page: Page) {
  const api = new URL(process.env.VITE_API_URL as string);
  const busy = new URL(process.env.BUSY_APP_URL as string);
  await page.route((url) => url.port === api.port, (route) => {
    const url = new URL(route.request().url());
    url.port = busy.port;
    return route.continue({ url: url.href });
  });
  await page.addInitScript(() => {
    const w = window as unknown as { blocked: number[] };
    w.blocked = [];
    new PerformanceObserver((list) => w.blocked.push(...list.getEntries().map((e) => Math.round(e.duration)))).observe({ entryTypes: ['longtask'] });
  });
}

/** What blocked the page while the app started is no matter of this walk. */
const fromNow = (page: Page) => page.evaluate(() => { (window as unknown as { blocked: number[] }).blocked.length = 0; });

/** What *shows* checks is all there `SOON` after the click, not each of it that long after the last. */
async function opens(page: Page, info: TestInfo, what: string, testid: string, shows: () => Promise<void>) {
  await page.getByTestId(testid).click();
  const at = Date.now();
  await shows();
  const took = Date.now() - at;
  info.annotations.push({ type: what, description: `${took} ms` });
  expect(took, `${what} is shown whole`).toBeLessThan(SOON.timeout);
  await info.attach(what, { body: await page.screenshot(), contentType: 'image/png' });
}

const overview = (page: Page) => async () => {
  await expect(page.getByTestId('bots-item-inbox')).toBeVisible(SOON);
  await expect(page.getByTestId('bots-item-review-bot')).toBeVisible(SOON);
  await expect(page.getByTestId('bots-count-inbox')).toHaveText('27', SOON);   // 15 replies, 12 due this week
  await expect(page.getByTestId('bots-list-loading')).toBeHidden(SOON);
};

/** The first message, its draft and who it goes to, before the channel said so. */
const inbox = (page: Page) => async () => {
  await expect(page.getByTestId('inbox-ask')).toContainText('order plan 0', SOON);
  await expect(page.getByTestId('inbox-item')).toHaveCount(14, SOON);
  await expect(page.getByTestId('inbox-due').first()).toBeVisible(SOON);
  await expect(page.getByTestId('inbox-draft')).toHaveValue(/^Option two, please\./, SOON);
  await expect(page.getByTestId('inbox-target')).toContainText('Maria Lopez', SOON);
};

async function canBeUsed(page: Page) {
  const draft = page.getByTestId('inbox-draft');
  await draft.fill('Option one, please.');
  await expect(draft).toHaveValue('Option one, please.', SOON);
  await page.getByTestId('inbox-due').first().click();
  await expect(page.getByTestId('inbox-week')).toContainText('say which option you want', SOON);
  await page.getByTestId('inbox-item').first().click();
  await expect(page.getByTestId('inbox-ask')).toContainText('order plan 1', SOON);
  await expect(draft).toHaveValue(/^Option two, please\./, SOON);
  const blocked = await page.evaluate(() => (window as unknown as { blocked: number[] }).blocked);
  expect(Math.max(0, ...blocked), 'the page never stands still').toBeLessThan(1_000);
}

// A browser opens six connections to one name (design 2026-12-27-bots-redesign): what the app
// asks in the background held them all, and the page the person opened waited behind it.
test('Bots opens at once while the background answers are slow', { tag: '@start:busy-app' }, async ({ page }, info) => {
  await throughTheBusyBackend(page);
  const slow = new Set<Request>();       // asked and not answered yet
  page.on('request', (r) => { if (/\/(runs|plans|analytics|attention|usage)(\?|$)/.test(r.url())) slow.add(r); });
  page.on('requestfinished', (r) => slow.delete(r));
  page.on('requestfailed', (r) => slow.delete(r));
  await page.goto('/');
  await expect.poll(() => slow.size, { timeout: 20_000 }).toBeGreaterThan(1);
  await fromNow(page);
  await opens(page, info, 'overview', 'nav-bots', overview(page));
  await opens(page, info, 'inbox', 'bots-item-inbox', inbox(page));
  expect(slow.size, 'the background was still waiting for its answers').toBeGreaterThan(0);
  await canBeUsed(page);
});

// A chat's stream keeps its connection for as long as it is written: with five of them and the
// event stream none was left, and the sixth chat never began.
test('Bots opens at once while six chats are written', { tag: '@start:busy-app' }, async ({ page }, info) => {
  test.setTimeout(120_000);
  await throughTheBusyBackend(page);
  const shown = view(page);
  const { input } = await freshTab(page);
  for (let n = 1; n <= CHATS; n++) {
    if (n > 1) {
      const before = await tabList(page).count();
      await newTabButton(page).click();
      await expect(tabList(page)).toHaveCount(before + 1);
    }
    await input.fill(`order plan ${n}`);
    await input.press('Enter');
    await expect(shown('turn-answer').last(), `chat ${n} is written`).toContainText('open questions', { timeout: 10_000 });
  }
  await fromNow(page);
  await opens(page, info, 'overview', 'nav-bots', overview(page));
  await opens(page, info, 'inbox', 'bots-item-inbox', inbox(page));
  await canBeUsed(page);
  // a review Bot with a hundred changes
  await opens(page, info, 'review', 'bots-item-review-bot', () => expect(page.getByTestId('bot-reviews-row-CR-2001')).toContainText('Order change 1', SOON));
});
