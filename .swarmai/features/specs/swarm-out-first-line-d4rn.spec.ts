import { test, expect, type Page, type Route } from '@playwright/test';

// Two Hive runs as the Swarm Out routes answer them, stubbed: the sandbox has no Hive. One asks
// the person which way to go, one runs. The person sees that first, answers it in place, and
// the page and the nav say the rest runs on without them.
const QUESTION = 'Where do the backups go?';

async function stub(page: Page, sent: unknown[]) {
  const json = (route: Route, body: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  const on = (tail: string, body: () => unknown) => page.route((u) => u.pathname.endsWith(`/api/swarm-out/${tail}`), (route) => json(route, body()));
  const at = (min: number) => new Date(Date.now() - min * 60_000).toISOString();
  const run = (id: string, title: string, over: object) => ({ dispatch_id: id, hive_id: 'h1', hive: 'explorer', session_id: `hs-${id}`, title, origin: 'swarm-out',
    sent_at: at(40), state: 'running', state_reason: 'streaming', stage: 'running', why: null, needs_person: false, result: null, actions: [{ key: 'stop', primary: true }],
    project_agent: { brain: 'Widget', mode: 'code-change', revision: 'r1', profile: '', acceptance: 'the tests pass', returns: 'commits' },
    settle: { code: 'none', why_not: ['verdict'], settled: null }, ...over });
  const asks = { state: 'waiting', state_reason: 'question', stage: 'needs_answer', needs_person: true };
  await on('runs', () => ({ runs: [run('so_00000000e001', 'Keep the backups for a month', sent.length ? {} : asks), run('so_00000000e002', 'Read the store once', {})],
    asks: sent.length ? [] : [{ kind: 'question', hive: 'explorer', hive_id: 'h1', session_id: 'hs-so_00000000e001', request_id: 'q1', asked_at: at(5), dispatch_title: 'Keep the backups for a month',
      questions: [{ question: QUESTION, header: 'Place', multiSelect: false, options: [{ label: 'This disk', description: 'the fast one' }, { label: 'The other disk', description: '' }] }] }],
    answered: [], errors: [] }));
  await on('plans', () => ({ plans: [] }));
  await on('fleet', () => ({ running: 1, hives: [{ name: 'explorer', status: 'running', region: 'us-east-1', version: null, instance_type: null, reachable: true, streaming: 1,
    saturated: false, memory_percent: 40, carrier: 'ec2' }] }));
  await page.route((u) => /\/api\/swarm-out\/.*answer/.test(u.pathname), (route) => { sent.push(route.request().postDataJSON()); return json(route, { ok: true }); });
}

test('Swarm Out says first what waits for the person, and it is answered there', { tag: '@start:home' }, async ({ page }) => {
  const sent: unknown[] = [];
  await stub(page, sent);
  await page.goto('/');
  await expect(page.getByTestId('nav-swarm-out')).toContainText('1');
  await page.getByTestId('nav-swarm-out').click();
  const board = page.getByTestId('so-run-board');
  await expect(board.getByRole('heading', { name: '1 waits for you' })).toBeInViewport();
  const card = board.getByTestId('sh-wait');
  await expect(card).toHaveCount(1);
  await expect(board.getByText(QUESTION)).toHaveCount(1);
  await expect(card.getByText('This disk')).toBeInViewport();

  await card.getByText('This disk').click();
  await card.getByRole('button', { name: 'Submit Answer' }).click();
  await expect(board.getByRole('heading', { name: '2 running, nothing for you to do' })).toBeVisible();
  await expect(board.getByTestId('sh-wait')).toHaveCount(0);
  expect(JSON.stringify(sent)).toContain('This disk');
  // the chat beside the runs is ready too, not still loading
  await expect(page.locator('textarea:visible')).toBeVisible();
});
