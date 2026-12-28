import { test, expect, type Route } from '@playwright/test';

// The overview shows a prepared reply whole. A half-written one is kept while the person looks at another page of Bots, or at the
// Inbox's settings, and comes back; it can be worked out in a chat, which takes it
// along (design 2026-12-27-bots-redesign). The Inbox's reads are
// stubbed: one Slack channel and one message waiting on a reply, with its prepared draft.
const now = new Date().toISOString();
const SOURCE = {
  id: 'slack-1', kind: 'slack', channel_label: 'Slack', backend: 'slack', identity: 'me', interval_s: 300,
  health: 'ok', fix: '', last_pull_at: now, last_error: '', can_send: true, detail: '', status_detail: '',
  enabled: true, options: {}, bot: 'inbox',
};
const ITEM = {
  id: 'it_00000000000000a1', lane: 'reply', state: 'open', source_id: 'slack-1', source_kind: 'slack',
  channel_label: 'Slack', author: 'Priya', author_id: 'U0PRIYA01', author_role: '', where: 'Slack DM',
  received_at: now, late: false, ask: 'Can you review the launch plan?', ask_sub: '', excerpt: 'Can you review the launch plan by Friday?',
  url: '', priority: 1, producer: null, needs_action: false, due: null, thread_count: 1,
  bot: 'inbox', when: '', batch: '', confidence: null,
};
const COUNTS = { reply: 1, proposed: 0, aware: 0, trend: 0, sends_need_you: 0, skipped: 0, unhealthy_sources: [], updated_at: now };
const TARGET = { label: 'Slack DM · Priya', recipients: ['U0PRIYA01'], public: false, flags: [], target_sha: 'sha-1', can_send: true };
const DRAFT = { id: 'dr_1', item_id: ITEM.id, text: `Yes, I will look at it today. ${'The dates and the owners are what I read first. '.repeat(12)}That is all.`, lang: 'en', note: '', created_at: now };

const INBOX = { id: 'inbox', kind: 'channel', group: 'work', status: 'online', status_code: 'online', status_params: {}, status_reason: '',
  attention_count: 1, waits: { reply: 1 }, waiting: 1, fresh: 0, last_wake_at: now, sources: ['slack-1'] };

test('a half-written reply survives a visit to another page', { tag: '@start:home' }, async ({ page }) => {
  const json = (route: Route, body: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route((url) => url.pathname.endsWith('/api/inbox/counts'), (route) => json(route, COUNTS));
  await page.route((url) => url.pathname.endsWith('/api/inbox/items'),
    (route) => {
      const q = new URL(route.request().url()).searchParams;
      return json(route, q.get('lane') === 'reply' && q.get('bot') === 'inbox' ? [ITEM] : []);
    });
  await page.route((url) => url.pathname.endsWith(`/api/inbox/items/${ITEM.id}/target`), (route) => json(route, TARGET));
  await page.route((url) => url.pathname.endsWith(`/api/inbox/items/${ITEM.id}/draft`), (route) => json(route, DRAFT));
  await page.route((url) => url.pathname.endsWith(`/api/inbox/items/${ITEM.id}/draft/shown`),
    (route) => json(route, { draft_id: DRAFT.id, shown_at: now }));
  await page.route((url) => url.pathname.endsWith('/api/inbox/sources'),
    (route) => (route.request().method() === 'GET' ? json(route, [SOURCE]) : route.continue()));
  await page.route((url) => url.pathname.endsWith('/api/bots/roster'), (route) => json(route, { bots: [INBOX], channels_readable: true }));
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  // the overview shows the draft to its last word
  const shown = page.getByTestId('bots-first-draft').locator('p');
  await expect(shown).toContainText('That is all.');
  expect(await shown.evaluate((e) => e.scrollHeight - e.clientHeight)).toBeLessThanOrEqual(1);
  await page.getByTestId('bots-item-inbox').click();
  // nothing runs off the page's right edge
  const overlay = page.getByTestId('bots-overlay');
  expect(await overlay.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
  const box = page.getByTestId('inbox-draft');
  await expect(box).toBeVisible();
  await expect(box).toHaveValue(DRAFT.text);
  await box.fill('Half of my answer');
  await page.getByTestId('bots-item-:jobs').click();
  await expect(box).toBeHidden();
  await page.getByTestId('bots-item-inbox').click();
  await expect(box).toHaveValue('Half of my answer');
  await page.getByTestId('bots-gear').click();
  await expect(page.getByTestId('inbox-channels')).toBeVisible();
  await page.getByTestId('bots-gear').click();
  await expect(box).toHaveValue('Half of my answer');
  // it is worked out in a chat: the page gives way to one that was handed what was typed. The
  // message is not sent on from here (the other walks share this app); what goes out is read.
  let sent = '';
  await page.route((url) => url.pathname.endsWith('/api/chat/stream'), (route) => { sent = route.request().postData() ?? ''; return route.abort(); });
  await expect(async () => {     // right after a start the chats are still being put in place, and it says so
    if (await overlay.isVisible()) await page.getByTestId('inbox-to-chat').click();
    await expect(overlay).toBeHidden({ timeout: 700 });
  }).toPass({ timeout: 15_000 });
  await expect.poll(() => sent).toContain('Half of my answer');
  expect(sent).toContain(`inbox draft --item ${ITEM.id}`);
});
