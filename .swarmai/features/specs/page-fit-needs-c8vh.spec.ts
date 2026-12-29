import { test, type Page } from '@playwright/test';
import { expectPageFits, json, LONG_ASK, LONG_PATH, now, stubBots, TOKEN } from './page-fit-helpers';

// Needs You: fifteen ToDos with long titles beside a thing to decide that names a long path.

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
const HELD = { id: 'ship:ship_hold:l1', source: 'ship', tier: 'blocking', brain: null, title: 'An agent is not sure a landed change should be pushed',
  summary: `ExampleAutonomyFactoryDomainKnowledgeRepository · ${TOKEN}`, detail: `${LONG_ASK} ${TOKEN}`, handler: 'person', since: now, auto: null,
  dispatch: { message: 'm', context: { kind: 'ship_hold', repo: '/r', branch: 'main', landing: 'l1' } } };
const QUEUE = { items: [HELD, { ...HELD, id: 'ship:ship_hold:l2' }], counts: { blocking: 2, review: 0, person: 2, agent: 0 } };

async function stubNeeds(page: Page) {
  await page.route((u) => u.pathname.endsWith('/api/attention'), (r) => json(r, QUEUE));
  await page.route((u) => u.pathname.endsWith('/api/todos'),
    (r) => (r.request().method() === 'GET' ? json(r, TODOS) : r.continue()));
}

const VIEWS = [
  { at: 'Needs You', nav: 'alerts-pill' },
  { at: 'Needs You, a ToDo opened', nav: 'alerts-pill', then: 'todo-title' },
];

for (const view of VIEWS) {
  // @small: whether the page fits is a question of the window's size
  test(`${view.at}: every view keeps its content inside the page`, { tag: ['@start:home', '@small'] }, async ({ page }) => {
    await stubBots(page);
    await stubNeeds(page);
    await expectPageFits(page, view);
  });
}
