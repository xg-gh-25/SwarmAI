import { test, expect, type Page } from '@playwright/test';
import { freshTab, view } from './chat-helpers';

// A chat may prepare a change of a Bot's settings; the person approves exactly that on a card (core/approved_change).
// In Chinese: the card has the names the settings page has, in the person's language.
const OLD = '每个说法都有来源。';
const api = process.env.VITE_API_URL ?? '';

async function ask(page: Page, script: string) {
  const shown = view(page);
  const input = page.getByTestId('chat-input');
  await input.fill(`按我们说好的改社交 Bot 的设置 [fm:${script}]`);
  await input.press('Enter');
  const card = shown('permission-request');
  await expect(card).toBeVisible({ timeout: 90_000 });
  return card;
}

/** The settings page of the Bot, from the chat. */
async function settings(page: Page) {
  await page.getByTestId('nav-bots').click();
  await page.getByTestId('bots-item-social').click();
  await page.getByTestId('bots-gear').click();
  await expect(page.getByTestId('social-settings')).toBeVisible();
  return page.getByTestId('social-settings');
}

test('settings a chat asks for are saved once approved, and not when the page changed meanwhile', { tag: '@start:publish-later' }, async ({ page, request }, info) => {
  test.setTimeout(240_000);
  test.skip(info.project.name !== 'regular', 'both windows run against one backend: the first one acts');
  expect((await request.put(`${api}/api/social/settings`, { data: { stance: OLD } })).ok()).toBe(true);
  await freshTab(page);
  const saved = page.waitForResponse((r) => r.request().method() === 'PUT' && r.url().includes('/settings') && (r.request().postData() ?? '').includes('ui_language'));
  await page.evaluate(() => localStorage.setItem('language', 'zh'));
  await page.reload();
  await saved;

  // the card: each setting by its name on the page, what stands there and what will, whole
  const card = await ask(page, 'bot-settings');
  // what Swarm said for it is above the card, not folded with the work and not in the card
  for (const said of ['改动准备好了，下面是要改的全部内容。', '两处都是你刚才说的改法，没问题就点批准。']) {
    const words = view(page)('turn-note').filter({ hasText: said });
    await expect(words).toBeVisible();
    expect((await words.boundingBox())!.y).toBeLessThan((await card.boundingBox())!.y);
    await expect(card).not.toContainText(said);
  }
  await expect(card).toContainText('社交 Bot');
  await expect(card.getByTestId('permission-before')).toHaveText([`现在${OLD}`, '现在还没写']);
  const after = card.getByTestId('permission-after');
  await expect(after).toHaveCount(2);
  await expect(after.first()).toContainText('就把它也删掉。');
  await expect(after.last()).toContainText('先说结果，再说怎么做的。');
  await expect(card).toContainText('不管发哪里都要守住的');
  await expect(card).toContainText('小红书');
  await expect(card).toContainText('共 2 处改动');
  await card.scrollIntoViewIfNeeded();
  await card.screenshot({ path: info.outputPath('card.png') });
  const window = page.viewportSize()!;
  await page.setViewportSize({ width: window.width, height: 1500 }); // the card and what is above it in one picture
  await expect(view(page)('turn-note').last()).toBeInViewport();
  await page.screenshot({ path: info.outputPath('above.png') });
  await page.setViewportSize(window);
  await info.attach('screenshot', { path: info.outputPath('above.png'), contentType: 'image/png' });
  await info.attach('screenshot', { path: info.outputPath('card.png'), contentType: 'image/png' });
  await card.getByRole('button', { name: '批准' }).click();
  await expect(view(page)('turn-result').last()).toContainText('两处都存好了。', { timeout: 60_000 });
  const now = await settings(page);
  await expect(now.locator('[data-row="stance"]')).toContainText('就把它也删掉。');
  await now.getByTestId('social-channel-open-xiaohongshu').click();
  await expect(now.locator('[data-row="xiaohongshu-voice"]')).toContainText('先说结果，再说怎么做的。');
  await page.screenshot({ path: info.outputPath('settings.png') });
  await info.attach('screenshot', { path: info.outputPath('settings.png'), contentType: 'image/png' });

  // asked again; the person changes the page before they approve: nothing is written
  for (const [path, data] of [['settings', { stance: OLD }], ['xiaohongshu/settings', { voice: '' }]] as const) {
    expect((await request.put(`${api}/api/social/${path}`, { data })).ok()).toBe(true);
  }
  await page.goto('/');
  const late = await ask(page, 'bot-settings-late');
  const open = await settings(page);
  await open.getByTestId('publish-change-stance').click();
  const box = open.getByTestId('social-set-stance');
  await box.fill('我自己在页面上改的。');
  const stored = page.waitForResponse((r) => r.request().method() === 'PUT' && r.url().endsWith('/api/social/settings') && r.ok());
  await box.blur();
  await stored;
  await page.goto('/');
  await late.getByRole('button', { name: '批准' }).click();
  await expect(view(page)('turn-result').last()).toContainText('Not written', { timeout: 60_000 });
  const kept = (await (await request.get(`${api}/api/social`)).json()) as { settings: { stance: string }; channels: { id: string; settings: { voice: string } | null }[] };
  expect(kept.settings.stance).toBe('我自己在页面上改的。');
  expect(kept.channels.find((c) => c.id === 'xiaohongshu')?.settings?.voice).toBe('');
});
