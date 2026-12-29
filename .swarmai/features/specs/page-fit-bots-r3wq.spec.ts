import { test, type Page } from '@playwright/test';
import { expectPageFits, ASK, json, LONG_ASK, LONG_PATH, now, stubBots, TOKEN } from './page-fit-helpers';

// Bots with the Inbox: what every kind of page shows (an answer, what is due, a comment to post
// beside its post, somebody who wrote back, the picks of the day), its settings, and the list of
// thirty Bots beside it.

const SOURCE = {
  id: 'mail-1', kind: 'mail', channel_label: 'Mail', backend: 'imap', identity: 'me', interval_s: 300,
  health: 'ok', fix: '', last_error: '', detail: '', status_detail: '',
  enabled: true, options: {}, bot: 'inbox',
};
const ITEM = {
  id: 'it_00000000000000b1', lane: 'reply', state: 'open', source_id: 'mail-1', source_kind: 'mail',
  channel_label: 'Mail', author: 'Developer Relations Team With A Long Display Name', author_id: 'devrel@example.com',
  author_role: 'External sender', where: 'Mail · Inbox', received_at: now,
  ask: ASK,
  ask_sub: '',
  excerpt: `2026 年 12 月\n开发者你好\n\n探索智能体编码的无限可能，在新系列的首集视频中，了解新的工具，并认识其背后的技术团队。我们还将陆续推出四集视频，敬请关注。\n\nThe build log is at ${LONG_PATH} and the failing step is described there.\nReference: ${TOKEN}`,
  url: 'https://example.com/message/1', needs_action: true, due: null, thread_count: 3,
  when: '', batch: '', confidence: null,
};
const COUNTS = { sends_need_you: 0, updated_at: now };
const TARGET = { label: 'Mail · devrel@example.com', recipients: ['devrel@example.com'], public: false, flags: [], target_sha: 'sha-1', can_send: true };
const DRAFT = {
  id: 'dr_1', item_id: ITEM.id, note: 'Drafted from the thread and the Brain', created_at: now,
  text: `谢谢！我看过了，下周一前给你完整的反馈。日志在 ${LONG_PATH}。`,
};

const other = (id: string, lane: string, over: object) => ({ ...ITEM, id, lane, ask: LONG_ASK, needs_action: false, ...over });
const GH = { source_kind: 'github', channel_label: 'GitHub', where: 'an-organisation-with-a-long-name/ExampleAutonomyFactoryDomainKnowledgeRepository' };
const BOT_ITEMS: Record<string, object[]> = {
  'inbox/reply': [ITEM, other('it_00000000000000b2', 'reply', {})],
  'inbox/aware': [
    other('it_00000000000000b3', 'aware', { needs_action: true, due: now.slice(0, 10), when: 'week' }),
    other('it_00000000000000b4', 'aware', { needs_action: true, due: '2026-01-02', when: 'late' })],
  'github/proposed': [9, 8].map((n) => other(`it_00000000000000c${n}`, 'proposed', { ...GH, confidence: n, author: 'octocat-with-a-long-login' })),
  'github/aware': [other('it_00000000000000c1', 'aware', GH)],
  'signals/trend': [other('it_00000000000000d1', 'trend', { source_kind: 'feed:rss', channel_label: 'Feeds' })],
};
const pick = (i: number) => ({ title: `${LONG_ASK} ${i}`, why: ITEM.excerpt, source_label: 'github-trending', item_id: `p${i}`, url: 'https://example.com/p', less: false });
const PICKS = { generated_at: now, points: [1, 2, 3, 4, 5].map(pick), feeds: 12, day: now.slice(0, 10), read_from: 264,
  earlier: [{ day: '2026-01-02', points: [pick(6), pick(7)] }] };

async function stubInbox(page: Page) {
  await page.route((u) => u.pathname.endsWith('/api/inbox/counts'), (r) => json(r, COUNTS));
  await page.route((u) => u.pathname.endsWith('/api/inbox/items'),
    (r) => {
      const q = new URL(r.request().url()).searchParams;
      return json(r, BOT_ITEMS[`${q.get('bot')}/${q.get('lane')}`] ?? []);
    });
  await page.route((u) => /\/api\/inbox\/items\/[^/]+\/target$/.test(u.pathname), (r) => json(r, TARGET));
  await page.route((u) => /\/api\/inbox\/items\/[^/]+\/draft$/.test(u.pathname), (r) => json(r, DRAFT));
  await page.route((u) => /\/api\/inbox\/items\/[^/]+\/draft\/shown$/.test(u.pathname),
    (r) => json(r, { draft_id: DRAFT.id, shown_at: now }));
  await page.route((u) => u.pathname.endsWith('/api/inbox/trends/summary'), (r) => json(r, PICKS));
  await page.route((u) => u.pathname.endsWith('/api/inbox/sources'),
    (r) => (r.request().method() === 'GET' ? json(r, [SOURCE]) : r.continue()));
}

const VIEWS = [
  { at: 'Bots', nav: 'nav-bots' },
  ...[':jobs', ':add', 'inbox', 'github', 'signals'].map((id) => ({ at: `Bots, ${id}`, nav: 'nav-bots', then: `bots-item-${id.replace(':add', 'add')}` })),
  ...['inbox', 'github', 'signals'].map((id) => ({ at: `Bots, settings of ${id}`, nav: 'nav-bots', then: `bots-item-${id}`, also: 'bots-gear' })),
];

for (const view of VIEWS) {
  // @small: whether the page fits is a question of the window's size
  test(`${view.at}: every view keeps its content inside the page`, { tag: ['@start:home', '@small'] }, async ({ page }) => {
    await stubBots(page);
    await stubInbox(page);
    await expectPageFits(page, view);
  });
}
