import { test, expect } from '@playwright/test';

const now = new Date().toISOString();
const WAITING = {
  id: 'todo:confirm_t-done', source: 'todo', tier: 'review', brain: null, title: 'Is this done? Book the train', summary: 'Swarm says this is done.', detail: 'Swarm says this is done.',
  handler: 'person', since: now, auto: null, dispatch: { message: 'm', context: { kind: 'todo_confirm', todo_id: 't-done', name: 'Book the train', wait: 'done' } },
};

test('a line typed is a ToDo that opens in place, is edited, finished and taken back', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('alerts-pill').click();
  const panel = page.getByRole('region', { name: 'Needs You' });
  await expect(panel).toBeInViewport({ ratio: 1 });
  await expect(panel.getByTestId('place-title')).not.toHaveText(/Reading/);

  const line = panel.getByTestId('todo-line');
  await line.fill('Book the hotel');
  await line.press('Enter');
  await expect(line).toHaveValue('');
  const row = panel.getByTestId('todo-row').filter({ hasText: 'Book the hotel' });
  await row.getByTestId('todo-title').click();
  await expect(row.getByTestId('todo-body')).toBeVisible();
  await row.getByTestId('todo-edit-open').click();
  await row.getByTestId('todo-edit-next').fill('Ask for the group rate');
  await row.getByTestId('todo-edit-save').click();
  await expect(row.getByTestId('todo-nextstep')).toContainText('Ask for the group rate');

  await row.getByTestId('todo-round').click();
  await expect(panel.getByTestId('own-list').getByTestId('todo-row')).toHaveCount(0);
  await panel.getByTestId('todo-undo').click();
  await expect(row).toBeVisible();

  await page.getByTestId('back-to-chats').click();
  await expect(panel).toBeHidden();
  await expect(page.getByTestId('chat-input')).toBeVisible();
});

test('a ToDo said to be done is one to decide: the nav, the first line and the list say the same number', { tag: '@start:home' }, async ({ page }) => {
  let waits = true;
  await page.route((u) => u.pathname.endsWith('/api/attention'), (r) => r.fulfill({ status: 200, contentType: 'application/json',
    body: JSON.stringify({ items: waits ? [WAITING] : [], counts: { blocking: 0, review: waits ? 1 : 0, person: waits ? 1 : 0, agent: 0 } }) }));
  await page.route((u) => u.pathname.endsWith('/api/todos/t-done/confirm'), (r) => { waits = false; return r.fulfill({ status: 200, contentType: 'application/json',
    body: JSON.stringify({ id: 't-done', workspace_id: 'swarmws', title: 'Book the train', source_type: 'manual', status: 'handled', priority: 'medium', review_state: 'confirmed', created_at: now, updated_at: now }) }); });
  await page.goto('/');
  await expect(page.getByTestId('alerts-count')).toHaveText('1');
  await page.getByTestId('alerts-pill').click();
  const panel = page.getByRole('region', { name: 'Needs You' });
  await expect(panel.getByTestId('place-title')).toHaveText('1 thing for you to decide');
  await expect(panel.getByTestId('needs-you-head')).toHaveText('Book the train');
  await panel.getByTestId('needs-you-todo-confirm').click();
  await expect(panel.getByTestId('needs-you-card')).toHaveCount(0);
  await expect(page.getByTestId('alerts-count')).toHaveCount(0);
});
