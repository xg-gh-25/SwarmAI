import { test, expect, type Page, type Route } from '@playwright/test';

// One finished Hive run, already merged here, as the Swarm Out routes answer it, stubbed: the
// sandbox has no Hive. The person opens it from the history: its page takes the list's place. They
// read its result, look at what changed without leaving the page, open its session beside it,
// and go back to the list.
const ID = 'so_00000000d001';
const TITLE = 'Upgrades no longer interrupt each other';
const URL = 'https://github.com/acme/widget';
const TIP = 'b'.repeat(40);

function run() {
  const at = (min: number) => new Date(Date.now() - min * 60_000).toISOString();
  const repo = {
    url: URL, ref: 'main', dir: 'Hive/repos/widget', present: true, origin_matches: true, base: 'a'.repeat(40), head: TIP,
    commits: [TIP], commits_total: 1, files: [{ path: 'src/upgrade.py', added: 1, deleted: 1 }, { path: 'tests/test_upgrade.py', added: 9, deleted: 0 }],
    files_total: 2, added: 10, deleted: 1, untracked: 0, pushed: 'no', error: null, bundle: { key: 'k', sha256: 'c'.repeat(64), size: 10 },
  };
  const result = {
    ended: 'completed', provisional: false, outcome_recorded: true, hive_records_outcomes: true, error: null, ended_at: at(60), turns: 1,
    older_turns_not_read: false, active_s: 2880, tokens: null, cost_usd: 15.9, cost_partial: false, report_chars: 90, kinds: ['code'], pipeline: null, dropped: 0,
    report: 'One upgrade runs at a time now, and a failed start exits.\n\n## What changed\n\n- One lock per store.',
    work: { repos: [repo], changes: [], files: [], files_omitted: 0, steps: { total: 12, failed: 0, agents: 0, by_tool: { Bash: 12 } },
      human: { approved: 0, denied: 0, unanswered: 0, answered_questions: 0, said: 0 } },
  };
  return {
    dispatch_id: ID, hive_id: 'h1', hive: 'explorer', session_id: 'hs-1', title: TITLE, origin: 'swarm-out', sent_at: at(120), state: 'stopped',
    state_reason: 'idle', stage: 'accepted', why: null, needs_person: false, actions: [{ key: 'open_session', primary: false, variant: 'read_only' }], result, result_status: 'fetched',
    project_agent: { brain: 'SwarmAI', mode: 'code-change', revision: 'r1', profile: '', acceptance: 'a failed start exits; the tests pass', returns: 'commits' },
    settle: { code: 'landed', why_not: [], settled: { at: at(50), outcome: 'passed', released: true } },
    funnel: { gates: [{ key: 'land', state: 'done', by: 'agent', at: at(52), ref: 'e9c1b37a1aabbccddeeff0011' }, { key: 'judge', state: 'done', by: 'agent', at: at(50), ref: null }], current: null, ask: null, reruns: 0 },
  };
}

async function stub(page: Page, posted: string[]) {
  const json = (route: Route, body: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  const on = (tail: string, body: (route: Route) => unknown) => page.route((u) => u.pathname.endsWith(`/api/swarm-out/${tail}`), (route) => json(route, body(route)));
  const r = run();
  await on('runs', () => ({ runs: [r], asks: [], answered: [], errors: [] }));
  await on('plans', () => ({ plans: [] }));
  await on('fleet', () => ({ hives: [], running: 0 }));
  await on(`runs/${ID}/result`, () => ({ dispatch_id: ID, record: { result: r.result, fetch_error: null, checked_at: null, fetched_at: null }, host_answers: [],
    decisions: [{ at: r.sent_at, by: 'agent', decision: 'accept', why: 'Whole diff read; its tests pass here.' }],
    reviews: [{ url: URL, key: 'k', tip: TIP, protected_files: ['src/upgrade.py'], status: 'landed' }] }));
  await on('remote/hs-1/relay', () => ({ session_id: 'hs-1', state: null, ended: true }));
  await on('remote/hs-1/chat/sessions/hs-1/messages', () => [
    { id: 'u1', session_id: 'hs-1', role: 'user', created_at: r.sent_at, content: [{ type: 'text', text: 'Make upgrades wait for each other.' }] },
    { id: 'a1', session_id: 'hs-1', role: 'assistant', created_at: r.sent_at, content: [{ type: 'text', text: 'One lock per store, taken before the start.' }] }]);
  await on(`runs/${ID}/return/file`, (route) => ({ path: new globalThis.URL(route.request().url()).searchParams.get('path'), base_sha: 'a'.repeat(40), tip_sha: TIP,
    base: 'def start():\n    return retry()\n', tip: 'def start():\n    raise SystemExit(3)\n', base_exists: true, tip_exists: true, binary: false, too_large: false }));
  page.on('request', (q) => { if (q.method() === 'POST' && q.url().includes(`/swarm-out/runs/${ID}/`)) posted.push(q.url()); });
}

// @small: in the small window the changes once stood below the edge, where no scroll reached them
test('a finished run: its result, its changes, its session beside it and back, all from one page', { tag: ['@start:home', '@small'] }, async ({ page }) => {
  const posted: string[] = [];
  await stub(page, posted);
  await page.goto('/');
  await page.getByTestId('nav-swarm-out').click();
  const dashboard = page.getByTestId('swarm-out-dashboard');
  await dashboard.getByTestId('sh-week-line').click();
  await dashboard.getByTestId('history-show-all').click();
  await dashboard.getByTestId('so-done-row').filter({ hasText: TITLE }).click();

  const run = dashboard.getByTestId('run-page');
  await expect(run.getByTestId('run-page-title')).toHaveText(TITLE);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(dashboard.getByTestId('history-show-all')).toBeHidden();
  await expect(run.getByTestId('swarm-out-review-state')).toHaveText('Done, merged into main on this machine');
  await expect(run.getByTestId('swarm-out-review-turn')).toContainText('Nothing for you to do');
  await expect(run.getByTestId('run-page-way').locator('.rl-step')).toHaveCount(5);
  await expect(run.getByTestId('swarm-out-review-report')).toContainText('One upgrade runs at a time now');
  await expect(run.getByTestId('swarm-out-review-report')).not.toContainText('What changed');
  await run.getByTestId('swarm-out-review-report-more').click();
  await expect(run.getByTestId('swarm-out-review-report')).toContainText('What changed');

  await run.getByTestId('swarm-out-review-open-changes').click();
  await expect(run.getByTestId('swarm-out-review-diff')).toContainText('raise SystemExit(3)');
  await run.getByRole('button', { name: /test_upgrade\.py/ }).click();
  await expect(run.getByTestId('swarm-out-review-diff')).toContainText('tests/test_upgrade.py');
  await expect(run.getByTestId('swarm-out-review-diff')).toBeInViewport({ ratio: 1 });
  await run.getByTestId('swarm-out-review-back').click();
  await expect(run.getByTestId('swarm-out-review-verdict')).toContainText('Whole diff read');

  // its session, at the right; the page stays
  await run.getByTestId('run-page-session').click();
  const chat = page.getByTestId('chat-panel');
  await expect(chat.getByTestId('run-session-head')).toContainText(TITLE);
  await expect(chat.getByTestId('run-session-state')).toHaveText('Read only');
  await expect(chat.getByText('One lock per store, taken before the start.')).toBeVisible();
  await expect(run).toBeInViewport({ ratio: 1 });
  await chat.getByTestId('run-session-back').click();
  await expect(chat.getByTestId('swarm-out-chat-head')).toBeVisible();
  await expect(run).toBeVisible();

  await run.getByTestId('run-page-back').click();
  await expect(run).toHaveCount(0);
  await expect(dashboard.getByTestId('so-done-row').filter({ hasText: TITLE })).toBeVisible();
  // looking is not acting: nothing was taken back, accepted or merged
  expect(posted).toEqual([]);
});
