import { test, expect, type Locator, type Page, type Route } from '@playwright/test';
import { freshTab, tabList, view } from './chat-helpers';

// A dispatch-many of two packages draws ONE plan card in the chat, from the records the
// call left (docs/design/2026-12-28-swarm-out-and-settings.md, "The plan card in a chat"): the scripted model's
// Bash call (fixtures/model/scripts/plan-card.yaml) stands in for the CLI, the sandbox
// having no Hive, and keeps the plan and its two dispatch log rows; the backend draws the
// card and answers GET /swarm-out/plans?plan= itself. Only the runs answers are stubbed, the
// list and each run by itself (no Hive to ask): a run opens in the pop-up, and J walks to the other one. While the chat's
// Canvas shows Hive Runs the card is its title and counts.
const PLAN = 'pl_0a1b2c3d';
const TITLE = 'Trust boundary r6';
const TITLES: Record<string, string> = { W1: 'Caller credentials, log only', W2: 'Gates read the system record' };
const IDS: Record<string, string> = { W1: 'so_00000000a001', W2: 'so_00000000a002' };

function row(sid: string, wp: string) {
  const sent = new Date(Date.now() - 2 * 60_000).toISOString();
  const id = IDS[wp];
  return {
    dispatch_id: id, hive_id: 'h1', hive: 'explorer', session_id: `hs-${id}`, title: `${wp} · ${TITLES[wp]}`,
    origin: 'swarm-out', sent_at: sent, state: 'running', state_reason: 'streaming', stage: 'running',
    actions: [{ key: 'stop', primary: true }], why: null, result: null,
    settle: { code: 'none', why_not: ['verdict'], settled: null },
    project_agent: { brain: 'SwarmAI', mode: 'code-change', revision: 'r1', profile: null, acceptance: 'tests pass', returns: 'commits' },
    dispatched_from: sid, owner_session: sid, needs_person: false, plan: PLAN, wp,
  };
}

async function stubRuns(page: Page, sid: () => string | null) {
  const json = (route: Route, body: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route((url) => url.pathname.endsWith('/api/swarm-out/runs'), (route) => {
    const s = sid();
    return json(route, { runs: s ? [row(s, 'W1'), row(s, 'W2')] : [], asks: [], answered: [], errors: [] });
  });
  // a run opened is read by itself: without this the pop-up shows the sandbox's own record of
  // it, which the walk's other viewport closed when it ended
  await page.route((url) => /\/api\/swarm-out\/runs\/so_00000000a00[12]$/.test(url.pathname), (route) => {
    const wp = Object.keys(IDS).find((k) => new URL(route.request().url()).pathname.endsWith(IDS[k]))!;
    return json(route, row(sid() ?? '', wp));
  });
  await page.route((url) => url.pathname.endsWith('/api/swarm-out/fleet'), (route) => json(route, { hives: [] }));
}

// The walk's other viewport discarded the two runs when it ended (one backend for both), so
// here the plan may be over: its list is then on demand.
async function openList(card: Locator) {
  await expect(card.getByTestId('rl-tally')).toBeVisible();
  const show = card.getByTestId('plan-card-runs');
  if (await show.count()) await show.click();
  await expect(card.getByTestId('rl-run')).toHaveCount(2);
}

// The scripted call leaves two real dispatch rows that no Hive will ever finish: discard
// them, so the tab that sent them can be closed by the next walk (a session's open runs
// hold its tab's close, pages/chat/closeTabWork; a discarded run holds nothing).
test.afterEach(async ({ request }) => {
  for (const id of Object.values(IDS)) {
    const r = await request.post(`${process.env.VITE_API_URL}/api/swarm-out/runs/${id}/discard`,
      { data: { note: 'walk cleanup', by: 'person' } });
    // already discarded by the walk's other viewport (one backend for both): the refusal
    // says "closed" or, once the discard has settled the task, "settled"; both hold nothing
    const text = await r.text();
    expect(r.ok() || (r.status() === 400 && /closed|settled/.test(text)), `discard ${id}: ${r.status()} ${text}`).toBeTruthy();
  }
});

test('a dispatch-many of two packages is one plan card in the chat, its runs one numbered list', { tag: '@start:chat' }, async ({ page, request }) => {
  test.setTimeout(150_000);
  let sid: string | null = null;
  await stubRuns(page, () => sid);
  const { input } = await freshTab(page);
  await input.fill('plan card walk [fm:plan-card]');
  await input.press('Enter');
  // the reply comes after the scripted Bash call, so it is the turn's RESULT zone (TurnZones)
  await expect(view(page)('turn-result').last()).toContainText('Both packages went out as one plan', { timeout: 60_000 });
  const sessions = await (await request.get(`${process.env.VITE_API_URL}/api/chat/sessions?limit=20`)).json();
  sid = (sessions as { id: string; title?: string }[]).find((s) => (s.title ?? '').includes('plan card walk'))?.id
    ?? (sessions as { id: string }[])[0].id;
  expect(sid).toBeTruthy();
  // one plan card, no dispatch card for its two packages
  const cards = view(page)('plan-card');
  await expect(cards).toHaveCount(1);
  await expect(view(page)('dispatch-card')).toHaveCount(0);
  const card = cards.first();
  await expect(card.getByTestId('plan-card-bar')).toContainText(`Sent 2: ${TITLES.W1}; ${TITLES.W2}`);
  await expect(card.getByTestId('plan-card-title')).toHaveText(TITLE);
  await openList(card);
  await expect(card).not.toContainText(/\bW[12]\b|pl_|so_/);
  // the same card after a reload: the block is persisted, the list read live
  await page.reload();
  const mine = tabList(page).filter({ hasText: 'plan card walk' }).last();
  await mine.click();
  await expect(mine).toHaveAttribute('aria-selected', 'true');
  const again = view(page)('plan-card').first();
  await openList(again);
  // a run opens in the pop-up; J walks to the other run of the plan
  await again.getByTestId('rl-row').first().click();
  const big = page.getByRole('dialog');
  await expect(big).toBeVisible();
  await expect(big.getByTestId('swarm-out-review-position')).toHaveText(`${TITLE} · W1 · 1 / 2`);
  await page.keyboard.press('j');
  await expect(big.getByTestId('swarm-out-review-position')).toHaveText(`${TITLE} · W2 · 2 / 2`);
  await expect(big.getByTestId('swarm-out-review-stage').getByTestId('swarm-out-cmd-stop')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(big).toHaveCount(0);
  // the Canvas shows the list: the card is its title and counts until the Canvas shows something else
  await again.getByTestId('plan-card-canvas').click();
  await expect(page.getByTestId('canvas-runs').getByTestId('rl-run')).toHaveCount(2);
  await expect(again.getByTestId('plan-card-in-canvas')).toBeAttached();
  await expect(again.getByTestId('rl-run')).toHaveCount(0);
  await expect(again.getByTestId('rl-tally')).toBeAttached();
  await page.getByTestId('canvas-tab-changes').click();
  await expect(again.getByTestId('rl-run')).toHaveCount(2);
});
