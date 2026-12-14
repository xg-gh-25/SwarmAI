import { test, expect, type Route } from '@playwright/test';

// A half-written reply is kept while the person looks at Sources and comes back (design
// 2026-12-01-bots-entry §5, §5A: the Inbox stays mounted, hidden). The Inbox's reads are
// stubbed: one Slack channel and one message waiting on a reply, with its prepared draft.
const now = new Date().toISOString();
const SOURCE = {
  id: 'slack-1', kind: 'slack', channel_label: 'Slack', backend: 'slack', identity: 'me', interval_s: 300,
  health: 'ok', fix: '', last_pull_at: now, last_error: '', can_send: true, detail: '', status_detail: '',
  enabled: true, options: {},
};
const ITEM = {
  id: 'it_00000000000000a1', lane: 'reply', state: 'open', source_id: 'slack-1', source_kind: 'slack',
  channel_label: 'Slack', author: 'Priya', author_id: 'U0PRIYA01', author_role: '', where: 'Slack DM',
  received_at: now, late: false, ask: 'Can you review the launch plan?', ask_sub: '', excerpt: 'Can you review the launch plan by Friday?',
  url: '', priority: 1, producer: null, needs_action: false, due: null, thread_count: 1,
};
const COUNTS = { reply: 1, proposed: 0, aware: 0, trend: 0, sends_need_you: 0, skipped: 0, unhealthy_sources: [], updated_at: now };
const TARGET = { label: 'Slack DM · Priya', recipients: ['U0PRIYA01'], public: false, flags: [], target_sha: 'sha-1', can_send: true };
const DRAFT = { id: 'dr_1', item_id: ITEM.id, text: 'Yes, I will look at it today.', lang: 'en', note: '', created_at: now };

test('a half-written reply survives a visit to Sources', { tag: '@start:home' }, async ({ page }) => {
  const json = (route: Route, body: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route((url) => url.pathname.endsWith('/api/inbox/counts'), (route) => json(route, COUNTS));
  await page.route((url) => url.pathname.endsWith('/api/inbox/items'),
    (route) => json(route, new URL(route.request().url()).searchParams.get('lane') === 'reply' ? [ITEM] : []));
  await page.route((url) => url.pathname.endsWith(`/api/inbox/items/${ITEM.id}/target`), (route) => json(route, TARGET));
  await page.route((url) => url.pathname.endsWith(`/api/inbox/items/${ITEM.id}/draft`), (route) => json(route, DRAFT));
  await page.route((url) => url.pathname.endsWith(`/api/inbox/items/${ITEM.id}/draft/shown`),
    (route) => json(route, { draft_id: DRAFT.id, shown_at: now }));
  await page.route((url) => url.pathname.endsWith('/api/inbox/sources'),
    (route) => (route.request().method() === 'GET' ? json(route, [SOURCE]) : route.continue()));
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  // the Inbox shows one pane at a time below 720 px (the overlay beside an open Canvas is
  // narrower than that): open the message, which also selects it in the two-pane layout
  await page.getByTestId('inbox-item').first().click();
  // nothing runs off the overlay's right edge: the page beside the Bots list shrinks with it
  const overlay = page.getByTestId('bots-overlay');
  expect(await overlay.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
  const box = page.getByTestId('inbox-draft');
  await expect(box).toBeVisible();
  await expect(box).toHaveValue(DRAFT.text);
  await box.fill('Half of my answer');
  await page.getByTestId('bots-item-inputs').click();
  await expect(page.getByTestId('bots-inputs')).toBeVisible();
  await expect(box).toBeHidden();
  await page.getByTestId('bots-item-inbox').click();
  await page.getByTestId('bots-page-reply').click();
  await expect(page.getByTestId('inbox-draft')).toHaveValue('Half of my answer');
});
