import { test, expect, type Page, type Route } from '@playwright/test';
import { freshTab, tabList } from './chat-helpers';

// Two runs one `dispatch-many` sent (one plan, packages W1 and W2), as the Swarm Out routes
// answer them, stubbed: the sandbox has no Hive. The Canvas Runs tab of the session that
// sent them shows them as one group of today's run cards; a package opens its big card,
// and J goes to the next one.
const PLAN = 'pl_0a1b2c3d';
const TITLE = 'Trust boundary r6';

function row(sid: string, id: string, wp: string, title: string) {
  const sent = new Date(Date.now() - 12 * 60_000).toISOString();
  return {
    dispatch_id: id, hive_id: 'h1', hive: 'explorer', session_id: `hs-${id}`, title: `${wp} · ${title}`,
    origin: 'swarm-out', sent_at: sent, state: 'running', state_reason: 'streaming', stage: 'running',
    actions: [{ key: 'stop', primary: true }], why: null, result: null,
    settle: { code: 'none', why_not: ['verdict'], settled: null },
    project_agent: { brain: 'SwarmAI', mode: 'code-change', revision: 'r1', profile: 'full', acceptance: 'tests pass', returns: 'commits' },
    dispatched_from: sid, owner_session: sid, needs_person: false, plan: PLAN, wp,
    live_stage: { run_id: `run_${id}`, stage: 'build', stages: ['evaluate', 'plan', 'build', 'review', 'test', 'deliver', 'reflect'], at: null },
    live_now: { text: null, tool: 'Edit', object: `backend/${wp.toLowerCase()}.py`, checked_at: sent },
  };
}

function planView(sid: string) {
  const pkg = (wp: string, title: string, id: string) => ({
    wp, title, after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', stage: 'running', dispatch_id: id, seconds: 720,
    attempts: [{ dispatch_id: id, sent_at: null, hive: 'explorer', stage: 'running', ended: null }],
  });
  return {
    kind: 'plan', plan: PLAN, title: TITLE, owner: sid, done: false, ready: [], notes: [], text: '',
    layers: [['W1', 'W2']], longest: { chain: [], seconds: 720 },
    packages: [pkg('W1', 'Caller credentials, log only', 'so_00000000a001'), pkg('W2', 'Gates read the system record', 'so_00000000a002')],
  };
}

async function stubSwarmOut(page: Page, sid: () => string | null) {
  const json = (route: Route, body: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route((url) => url.pathname.endsWith('/api/swarm-out/runs'), (route) => {
    const s = sid();
    return json(route, { runs: s ? [row(s, 'so_00000000a001', 'W1', 'Caller credentials, log only'),
      row(s, 'so_00000000a002', 'W2', 'Gates read the system record')] : [], asks: [], answered: [], errors: [] });
  });
  // a run opened is read by itself
  await page.route((url) => /\/api\/swarm-out\/runs\/so_00000000a00[12]$/.test(url.pathname), (route) => {
    const second = route.request().url().includes('a002');
    return json(route, second ? row(sid() ?? '', 'so_00000000a002', 'W2', 'Gates read the system record')
      : row(sid() ?? '', 'so_00000000a001', 'W1', 'Caller credentials, log only'));
  });
  await page.route((url) => url.pathname.endsWith('/api/swarm-out/plans'), (route) => {
    const s = sid();
    return json(route, { plans: s ? [planView(s)] : [] });
  });
  await page.route((url) => url.pathname.endsWith('/api/swarm-out/fleet'), (route) => json(route, { hives: [] }));
}

test('the runs of one dispatch-many are one group in Canvas Runs, J walks them', { tag: '@start:chat' }, async ({ page, request }) => {
  test.setTimeout(150_000);
  let sid: string | null = null;
  await stubSwarmOut(page, () => sid);
  const { input } = await freshTab(page);
  // the session the runs were dispatched from
  await input.fill('runs group walk [fm:hello]');
  await input.press('Enter');
  await expect(page.getByTestId('turn-answer').filter({ visible: true }).last())
    .toContainText('Hello from the scripted model.', { timeout: 60_000 });
  const sessions = await (await request.get(`${process.env.VITE_API_URL}/api/chat/sessions?limit=20`)).json();
  sid = (sessions as { id: string; title?: string }[]).find((s) => (s.title ?? '').includes('runs group walk'))?.id
    ?? (sessions as { id: string }[])[0].id;
  expect(sid).toBeTruthy();
  // the runs poll reads the stubbed answer from the start
  await page.reload();
  const mine = tabList(page).filter({ hasText: 'runs group walk' }).last();
  await mine.click();
  await expect(mine).toHaveAttribute('aria-selected', 'true');
  const rail = page.getByTestId('canvas-resident-rail');
  if (await rail.isVisible()) await rail.click();
  await page.getByTestId('canvas-tab-runs').click();
  const runs = page.getByTestId('canvas-runs');
  const task = runs.getByTestId('rl-card');
  await expect(task).toHaveCount(1);
  await expect(task.getByRole('heading', { name: TITLE })).toBeVisible();
  await expect(runs.getByTestId('rl-run')).toHaveCount(2);          // each run once, both under their task
  await expect(task.getByTestId('rl-way').first()).toBeVisible();
  // a run opens in the pop-up
  await task.getByTestId('rl-row').first().click();
  const card = page.getByRole('dialog');
  await expect(card).toBeVisible();
  await expect(card).toBeInViewport({ ratio: 1 });
  await expect(card.getByTestId('swarm-out-review-position')).toHaveText(`${TITLE} · W1 · 1 / 2`);
  // who has it and what can be done about it are one card
  const now = card.getByTestId('swarm-out-review-stage');
  await expect(now.getByTestId('swarm-out-review-state')).toHaveText(/^The Hive is writing code/);
  await expect(now.getByTestId('swarm-out-cmd-stop')).toBeInViewport({ ratio: 1 });
  await page.keyboard.press('j');
  await expect(card.getByTestId('swarm-out-review-position')).toHaveText(`${TITLE} · W2 · 2 / 2`);
  await expect(card.getByTestId('swarm-out-review-title')).toContainText('Gates read the system record');
  await page.keyboard.press('Escape');
  await expect(card).toHaveCount(0);
});
