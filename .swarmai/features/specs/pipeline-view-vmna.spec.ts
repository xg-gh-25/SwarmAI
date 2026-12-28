import { test, expect, type Page } from '@playwright/test';

// Two pipelines of this machine as the backend lists them, stubbed: a sandbox has run none. One
// goes on in a chat, one ended.
async function stub(page: Page) {
  const at = (min: number) => new Date(Date.now() - min * 60_000).toISOString();
  const run = (over: object) => ({ profile: 'bugfix', progress: '3/4', created_at: at(50), updated_at: at(1), needs_you: false, not_landed: false, stage: 'build',
    stages: [{ name: 'plan', status: 'completed', attempts: 1 }, { name: 'build', status: 'open', attempts: 1 }, { name: 'review', status: 'pending', attempts: null }],
    stage_timeline: { build: { entered_at: at(12), active_s: 600, wait_s: 0 } }, ...over });
  const runs = [run({ id: 'run_goes', requirement: 'Read the store once', status: 'running', owner_session_id: 'chat-1' }),
    run({ id: 'run_ended', requirement: 'Name every backup', status: 'completed', finished_at: at(90), landing: 'landed', stage: null, cycle_time_min: 34,
      interventions: { answers: 0, corrections: 0, rescues: 0, total: 0 } })];
  await page.route((u) => u.pathname.endsWith('/api/pipelines/analytics'), (route) => route.fulfill({ status: 200, contentType: 'application/json',
    body: JSON.stringify({ overall: {}, trend: [], by_project: [{ project: 'Widget', runs }] }) }));
}

test('the pipelines are in Swarm Out: what runs in a chat, what was done, how they did; Chats leads back', { tag: '@start:home' }, async ({ page }) => {
  await stub(page);
  await page.goto('/');
  await page.getByTestId('nav-swarm-out').click();
  const board = page.getByTestId('so-run-board');
  await expect(board.getByTestId('sh-first')).toContainText('1 running');
  const chats = board.getByTestId('sh-chats');
  await expect(chats).toContainText('Read the store once');
  await expect(chats.getByTestId('rl-way')).toHaveAttribute('data-at', 'Build');

  await board.getByRole('button', { name: 'Pipelines only' }).click();
  await expect(board.getByTestId('sh-only')).toContainText('Only pipelines are shown');
  await expect(board.getByTestId('rl-done')).toContainText('Name every backup');

  await board.getByTestId('sh-week-line').click();
  await board.getByRole('button', { name: 'Pipeline evaluation' }).click();
  const evaluation = board.getByTestId('pipeline-eval');
  await expect(evaluation).toBeVisible();
  await evaluation.scrollIntoViewIfNeeded();
  const box = (await evaluation.boundingBox())!;
  expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width);

  await page.getByTestId('back-to-chats').click();
  await expect(board).toBeHidden();
  await expect(page.getByTestId('chat-input')).toBeVisible();
});
