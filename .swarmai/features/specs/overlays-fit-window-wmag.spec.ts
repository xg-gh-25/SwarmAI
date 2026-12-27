import { test, expect, type Page, type Route } from '@playwright/test';

// Every page of the left nav, each of its views, and Swarm Out keep their content
// inside the page: nothing runs past its edge and nothing is cut off where no scroll
// can reach it. Replayed in both viewports (regular 1440x900, compact 1024x640), and
// each walk then widens the window to 1720x1080 and checks again.
//
// The surfaces that broke this before get long data, because short data hides it: a
// reply whose text holds a long unbroken path and long Chinese text (the Inbox lane once
// grew past the page and cut off its actions and Send), fifteen ToDos with long titles
// (the hover actions once took a 460 px column and pushed the table past the edge), and
// twenty repositories with long names (the Workspace tabs were squeezed to three letters).

const now = new Date().toISOString();
const json = (route: Route, body: unknown) =>
  route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });

const LONG_PATH = '/Users/someone/Desktop/workspace/a-very-long-repository-name-without-any-break/src/components/layout/SomeVeryLongComponentName.tsx';
// a token with no break opportunity at all (a message id, a hash, text decoded wrongly):
// hyphens and slashes let a path wrap, this does not
const TOKEN = 'ReferenceNumber'.repeat(8);   // plain letters: a secret scanner reads random-looking text as a key
const SOURCE = {
  id: 'mail-1', kind: 'mail', channel_label: 'Mail', backend: 'imap', identity: 'me', interval_s: 300,
  health: 'ok', fix: '', last_pull_at: now, last_error: '', can_send: true, detail: '', status_detail: '',
  enabled: true, options: {},
};
const ITEM = {
  id: 'it_00000000000000b1', lane: 'reply', state: 'open', source_id: 'mail-1', source_kind: 'mail',
  channel_label: 'Mail', author: 'Developer Relations Team With A Long Display Name', author_id: 'devrel@example.com',
  author_role: 'External sender', where: 'Mail · Inbox', received_at: now, late: false,
  ask: '开发者你好：智能体编码的实际应用（第一集）— please review the attached plan and reply before the end of the week',
  ask_sub: '',
  excerpt: `2026 年 12 月\n开发者你好\n\n探索智能体编码的无限可能，在新系列的首集视频中，了解新的工具，并认识其背后的技术团队。我们还将陆续推出四集视频，敬请关注。\n\nThe build log is at ${LONG_PATH} and the failing step is described there.\nReference: ${TOKEN}`,
  url: 'https://example.com/message/1', priority: 1, producer: null, needs_action: true, due: null, thread_count: 3,
};
const COUNTS = { reply: 1, proposed: 0, aware: 0, trend: 0, sends_need_you: 0, skipped: 0, unhealthy_sources: [], updated_at: now };
const TARGET = { label: 'Mail · devrel@example.com', recipients: ['devrel@example.com'], public: false, flags: [], target_sha: 'sha-1', can_send: true };
const DRAFT = {
  id: 'dr_1', item_id: ITEM.id, lang: 'zh', note: 'Drafted from the thread and the Brain', created_at: now,
  text: `谢谢！我看过了，下周一前给你完整的反馈。日志在 ${LONG_PATH}。`,
};

const TODO_TITLES = [
  'Media tools workflow failed on main: if a macOS job failed, rerun only the failed jobs first and then compare',
  '确认 2026/2027 年度个税专项附加扣除和个人养老金（截止 2026-12-22），并把材料整理到报销文件夹里',
  'Review the security sprint call to action and decide whether the team signs up before the deadline',
];
const TODOS = Array.from({ length: 15 }, (_, i) => ({
  id: `td-${i}`, workspace_id: 'swarmws', title: `${TODO_TITLES[i % TODO_TITLES.length]} (${i + 1})`,
  description: null, source: null, source_type: ['ai_detected', 'integration', 'chat', 'manual'][i % 4],
  status: 'pending', priority: ['high', 'medium', 'low', 'none'][i % 4], due_date: null,
  linked_context: JSON.stringify({ next_step: 'Open the run and read its report', files: [LONG_PATH] }),
  task_id: null, review_state: null, review_kind: null, dispatched_session_id: null, dispatched_tab_label: null,
  dispatched_at: null, completed_at: null, reviewed_at: null, created_at: now, updated_at: now,
}));

const LOCATIONS = [
  { key: 'swarmws', label: 'SwarmWS', kind: 'default', path: '' },
  ...Array.from({ length: 20 }, (_, i) => ({
    key: `r_${String(i).padStart(12, '0')}`, label: `ExampleAutonomyFactoryDomainKnowledgeRepository${i}`,
    kind: 'repo', path: `/Users/someone/Desktop/repos/ExampleAutonomyFactoryDomainKnowledgeRepository${i}`,
  })),
];

async function stubLongData(page: Page) {
  await page.route((u) => u.pathname.endsWith('/api/inbox/counts'), (r) => json(r, COUNTS));
  await page.route((u) => u.pathname.endsWith('/api/inbox/items'),
    (r) => json(r, new URL(r.request().url()).searchParams.get('lane') === 'reply' ? [ITEM] : []));
  await page.route((u) => u.pathname.endsWith(`/api/inbox/items/${ITEM.id}/target`), (r) => json(r, TARGET));
  await page.route((u) => u.pathname.endsWith(`/api/inbox/items/${ITEM.id}/draft`), (r) => json(r, DRAFT));
  await page.route((u) => u.pathname.endsWith(`/api/inbox/items/${ITEM.id}/draft/shown`),
    (r) => json(r, { draft_id: DRAFT.id, shown_at: now }));
  await page.route((u) => u.pathname.endsWith('/api/inbox/sources'),
    (r) => (r.request().method() === 'GET' ? json(r, [SOURCE]) : r.continue()));
  await page.route((u) => u.pathname.endsWith('/api/todos'),
    (r) => (r.request().method() === 'GET' ? json(r, TODOS) : r.continue()));
  await page.route((u) => u.pathname.endsWith('/api/workspace/locations'), (r) => json(r, LOCATIONS));
}

/** What does not fit `root`: visible elements past its left or right edge that no
 *  sideways scroll holds, and content cut off by an ancestor that clips without
 *  scrolling (an ellipsis or a line clamp is a deliberate cut and is left alone). */
function misfits(root: Element): string[] {
  const rr = root.getBoundingClientRect();
  const out: string[] = [];
  const shown = (el: Element) => {
    for (let e: Element | null = el; e && e !== document.body; e = e.parentElement) {
      const c = getComputedStyle(e);
      if (c.display === 'none' || c.visibility === 'hidden' || c.opacity === '0') return false;
      if (e.getAttribute('aria-hidden') === 'true') return false;
    }
    return true;
  };
  const cuts = (c: CSSStyleDeclaration) => c.textOverflow === 'ellipsis' || (!!c.webkitLineClamp && c.webkitLineClamp !== 'none');
  const name = (el: Element) => `${el.tagName.toLowerCase()}${el.getAttribute('data-testid') ? `[${el.getAttribute('data-testid')}]` : ''} "${(el.textContent || '').trim().slice(0, 40)}"`;
  for (const el of Array.from(root.querySelectorAll('*'))) {
    const b = el.getBoundingClientRect();
    if (b.width < 2 || b.height < 2) continue;   // sr-only and empty boxes
    if (!el.childElementCount && !(el.textContent || '').trim()) continue;
    let held = false; let clipper: Element | null = null;
    for (let a = el.parentElement; a && a !== root.parentElement; a = a.parentElement) {
      const ac = getComputedStyle(a);
      if (cuts(ac)) { held = true; break; }
      if (['auto', 'scroll'].includes(ac.overflowX) || ['auto', 'scroll'].includes(ac.overflowY)) { held = true; break; }
      if (['hidden', 'clip'].includes(ac.overflowX) || ['hidden', 'clip'].includes(ac.overflowY)) { clipper = a; break; }
    }
    const ec = getComputedStyle(el);
    if (cuts(ec) || !shown(el)) continue;
    // a child wider than this box, drawn over its neighbours (a name that cannot shrink
    // inside a row that can): the box neither scrolls, clips nor cuts it. Checked inside
    // scroll areas too: a scroll area moves its content, it does not stop overlap. A
    // child that reaches out by its own negative margin (a full-bleed bar, a hover row
    // reaching past the text) does so on purpose.
    if (ec.overflowX === 'visible' && ['block', 'flex', 'inline-flex', 'grid', 'inline-block'].includes(ec.display)) {
      let spill = 0;
      // a display:contents child has no box of its own: its children stand in for it
      const kids = (e: Element): Element[] => Array.from(e.children).flatMap((c) =>
        getComputedStyle(c).display === 'contents' ? kids(c) : [c]);
      for (const c of kids(el)) {
        const cs = getComputedStyle(c);
        if (cs.position === 'absolute' || cs.position === 'fixed' || !shown(c)) continue;
        const cb = c.getBoundingClientRect();
        const bleedR = Math.max(0, -parseFloat(cs.marginRight || '0'));
        const bleedL = Math.max(0, -parseFloat(cs.marginLeft || '0'));
        spill = Math.max(spill, cb.right - b.right - bleedR, b.left - cb.left - bleedL);
      }
      if (spill > 2) { out.push(`${name(el)} spills ${Math.round(spill)} px out of its own box`); continue; }
    }
    if (held) continue;
    if (b.right > rr.right + 1 || b.left < rr.left - 1) {
      out.push(`${name(el)} runs ${Math.round(Math.max(b.right - rr.right, rr.left - b.left))} px past the panel`);
      continue;
    }
    if (clipper && clipper !== root) {
      const cb = clipper.getBoundingClientRect();
      const cut = Math.max(cb.left - b.left, b.right - cb.right, cb.top - b.top, b.bottom - cb.bottom);
      const cc = getComputedStyle(clipper) as CSSStyleDeclaration & { webkitMaskImage?: string };
      // a fade over the cut edge says there is more (a "Show all" fold)
      const masked = [cc.maskImage, cc.webkitMaskImage].some((m) => !!m && m !== 'none');
      if (cut > 2 && !masked) out.push(`${name(el)} is cut off by ${Math.round(cut)} px`);
    }
  }
  return out.slice(0, 8);
}

async function settle(page: Page) {
  // the page has stopped changing for 300 ms (its reads answered and rendered);
  // a clock ticking once a minute or a CSS spinner does not hold this up
  await page.waitForFunction(() => new Promise<boolean>((done) => {
    let timer = setTimeout(() => { mo.disconnect(); done(true); }, 300);
    const mo = new MutationObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(() => { mo.disconnect(); done(true); }, 300);
    });
    mo.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true });
  }), undefined, { timeout: 2_500 }).catch(() => undefined);
  await expect(page.getByTestId('page-loading')).toHaveCount(0);
}

async function expectFits(page: Page, root: ReturnType<Page['locator']>, where: string) {
  await expect.poll(async () => root.evaluate(misfits), { message: `${where}: content must stay inside the page`, timeout: 10_000 })
    .toEqual([]);
}

/** The wide window of the second pass (the person's own display was 1580 px wide). */
const WIDE = { width: 1720, height: 1080 };

/** How a person reaches each page: the nav entry, then a tab of its bar or a page of the
 *  Settings list. `at` names it in a failure. */
const PAGES: Array<{ at: string; nav: string; then?: string }> = [
  { at: 'Needs You', nav: 'alerts-pill' }, { at: 'ToDo', nav: 'alerts-pill', then: 'page-tab-todo' },
  { at: 'All Chats', nav: 'nav-chats' },
  { at: 'Artifacts', nav: 'nav-outputs' }, { at: 'Pollinate', nav: 'nav-outputs', then: 'page-tab-pollinate' },
  { at: 'Workspace', nav: 'nav-outputs', then: 'page-tab-swarmws' },
  { at: 'Bots', nav: 'nav-bots' },
  { at: 'All Brains', nav: 'nav-brain' }, { at: 'Memory', nav: 'nav-brain', then: 'page-tab-context' },
  { at: 'Library', nav: 'nav-brain', then: 'page-tab-library' }, { at: 'Learning', nav: 'nav-brain', then: 'page-tab-learning' },
  { at: 'Health', nav: 'nav-brain', then: 'page-tab-health' },
  ...['general', 'human-settings', 'channels', 'ai-models', 'aws-account', 'capabilities', 'eval', 'usage', 'backup', 'system', 'about']
    .map((id) => ({ at: `Settings, ${id}`, nav: 'nav-settings', then: `settings-page-${id}` })),
];

for (const { at: label, nav, then } of PAGES) {
  test(`${label}: every view keeps its content inside the page`, { tag: '@start:home' }, async ({ page }) => {
    test.setTimeout(180_000);   // every view, twice (this viewport and a wide one)
    await stubLongData(page);
    await page.goto('/');
    await page.getByTestId(nav).click();
    if (then) await page.getByTestId(then).click();
    const panel = page.getByTestId('page-stage');
    const bar = page.getByTestId('page-bar');
    await expect(panel).toBeVisible();
    await expect(panel).toBeInViewport({ ratio: 1 });
    await settle(page);
    if (nav === 'nav-bots') await page.getByTestId('inbox-item').first().click();
    // this viewport, then a wide window: some layouts change with width (the Inbox shows
    // the list and the message side by side only from 720 px of its own width)
    for (const wide of [false, true]) {
      if (wide) { await page.setViewportSize(WIDE); await settle(page); }
      const at = wide ? `${label} (wide)` : label;
      if (label === 'ToDo') await page.getByTestId('todo-row').nth(3).hover();
      await expectFits(page, panel, at);
      await expectFits(page, bar, `${at}, its bar`);
      // the page's own views: at the bar's right end, or tabs inside it
      for (const tabs of [bar.getByTestId('page-slot').getByRole('tab'), panel.getByRole('tab')]) {
        const n = await tabs.count();
        for (let i = 0; i < n; i += 1) {
          const tab = tabs.nth(i);
          const name = ((await tab.textContent()) ?? `tab ${i}`).trim();
          await tab.click();
          await settle(page);
          await expectFits(page, panel, `${at} → ${name}`);
        }
        if (n > 0) { await tabs.first().click(); await settle(page); }
      }
    }
  });
}

test('Swarm Out: the dashboard and the chat beside it keep their content inside the page', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-swarm-out').click();
  const dashboard = page.getByTestId('swarm-out-dashboard');
  await expect(dashboard).toBeVisible();
  await settle(page);
  const row = dashboard.locator('xpath=..');
  for (const wide of [false, true]) {
    if (wide) await page.setViewportSize(WIDE);
    for (const view of ['run', 'history', 'pipelines', 'settings']) {
      await page.getByTestId(`swarm-out-view-${view}`).click();
      await settle(page);
      await expectFits(page, page.getByTestId('swarm-out-bar'), `Swarm Out${wide ? ' (wide)' : ''}, its bar`);
      await expectFits(page, row, `Swarm Out${wide ? ' (wide)' : ''} → ${view}`);
    }
  }
});
