/**
 * Every kind of item the page decides itself: its content and each of its verbs, the route a
 * verb calls, what is asked before something that cannot be taken back, a refusal in the
 * backend's words, and the file it is about beside the page.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { answers, item, queue, routes, sent, todo, waiting, type Item } from './backend';

vi.mock('../../../../services/api', async (orig) => ({ ...(await orig<Record<string, unknown>>()), default: (await import('./backend')).http }));
vi.mock('../../../swarm-out/useSwarmOutActivity', () => ({ useSwarmOutActivity: () => ({ waiting: 0, running: 0, known: true }) }));
vi.mock('../../../file-viewer/FileViewer', () => ({ default: ({ initialFile }: { initialFile: { filePath: string } }) => <div data-testid="viewer">{initialFile.filePath}</div> }));

import en from '../../../../i18n/locales/en.json';
import { NeedsYouRow } from '../../../layout/NeedsYouRow';
import type { AttentionEntry } from '../../../../services/attention';
import { sizeText } from '../FileDecisions';
import { bodyOf } from '../parts';
import { end, open, start, words } from './harness';

const D = en.needYou.decide;
/** Shown, and gone once it was decided. */
const show = (it: Item, after: Item[] = []) => { routes['GET /attention'] = answers(queue(it), queue(...after)); return open(); };
const card = () => screen.findByTestId('needs-you-card');
const click = (id: string) => fireEvent.click(screen.getByTestId(id));
const refused = (message: string) => () => { throw new Error(message); };
const gone = () => waitFor(() => expect(screen.queryByTestId('needs-you-card')).toBeNull());

beforeEach(start);
afterEach(() => { cleanup(); end(); });

describe('a question', () => {
  const ESC = item('escalation:esc_1', 'escalation', { kind: 'escalation', project: 'P', escalation_id: 'esc_1', level: 2,
    options: [{ id: '0', label: 'SQLite' }, { id: '1', label: 'Postgres' }, { id: '2', label: 'Neither' }], recommended: '1' },
  { title: 'Answer a question SwarmAI is stuck on', summary: 'Which store?', detail: 'Two stores disagree.' });

  it('has a button per option, as many as it has, Swarm’s pick marked; a pick answers that option', async () => {
    routes['POST /escalations/P/esc_1/decide'] = {};
    show(ESC);
    expect((await card()).textContent).toContain('Two stores disagree.');
    expect(screen.getByTestId('needs-you-head').textContent).toBe('Which store?');
    const picks = screen.getAllByTestId('needs-you-option');
    expect(picks.map(words)).toEqual(['SQLite', `Postgres${en.ui.NeedsPage.swarmPick}`, 'Neither']);
    expect(picks.map((b) => b.dataset.pick)).toEqual([undefined, 'true', undefined]);
    fireEvent.click(picks[2]);
    await gone();
    expect(sent('POST', '/escalations/P/esc_1/decide')[0].body).toEqual({ option: '2' });
    await waitFor(() => expect(sent('GET', '/attention')).toHaveLength(2));
  });

  it('a refused answer says why; nothing goes, the queue is not read again, the focus stays', async () => {
    routes['POST /escalations/P/esc_1/decide'] = refused('Escalation esc_1 is already resolved');
    show(ESC);
    await card();
    screen.getAllByTestId('needs-you-option')[1].focus();
    fireEvent.click(screen.getAllByTestId('needs-you-option')[1]);
    expect((await screen.findByTestId('needs-you-decide-error')).textContent).toBe('Escalation esc_1 is already resolved');
    expect(sent('GET', '/attention')).toHaveLength(1);
    expect(screen.queryByTestId('needs-quiet-handled')).toBeNull();
    expect((screen.getAllByTestId('needs-you-option')[1] as HTMLButtonElement).disabled).toBe(false);
    expect(document.activeElement).toBe(screen.getAllByTestId('needs-you-option')[1]);
  });

  it('asking about it first puts it into a chat, not sent', async () => {
    const { dispatchPrompt } = show(ESC);
    await card();
    click('needs-you-ask-swarm');
    expect(dispatchPrompt).toHaveBeenLastCalledWith('prompt of escalation:esc_1', { autoSend: false });
  });
});

describe('a rule Swarm suggests', () => {
  const RULE = item('governance:GC1', 'governance', { kind: 'governance', proposal_id: 'GC1', rule: 'Read before writing, always and everywhere', checked: 'AGENT R15', evidence: ['e1', 'e2', 'e3', 'e4'] },
    { title: 'Read before writing', summary: 'Seen 3 times', detail: 'AGENT R15' });

  it.each(['accept', 'reject', 'defer'])('%s decides it', async (decision) => {
    routes['POST /eval/governance/decision'] = {};
    show(RULE);
    const c = await card();
    expect(screen.getByTestId('needs-you-head').textContent).toBe('Read before writing');
    expect(c.textContent).toContain('Seen 3 times');
    expect(c.textContent).toContain('Read before writing, always and everywhere');
    expect(c.textContent?.match(/AGENT R15/g)).toHaveLength(1);
    expect(within(c).getAllByRole('listitem')).toHaveLength(3);
    click(`needs-you-governance-${decision}`);
    await gone();
    expect(sent('POST', '/eval/governance/decision')[0].body).toEqual({ proposal_id: 'GC1', decision });
  });
});

describe('a held push', () => {
  const HOLD = item('ship:ship_hold:l1', 'ship', { kind: 'ship_hold', repo: '/r', branch: 'main', landing: 'l1' },
    { title: 'An agent is not sure a landed change should be pushed', summary: 'app · 1234', detail: 'The notes name an internal project' });

  it('letting it go releases the hold', async () => {
    routes['POST /ship/release/person'] = {};
    show(HOLD);
    expect((await card()).textContent).toContain('The notes name an internal project');
    click('needs-you-ship-release');
    await gone();
    expect(sent('POST', '/ship/release/person')[0].body).toEqual({ repo: '/r', landing: 'l1' });
  });

  it('reverting asks first, then goes to a chat with the choice, by no route', async () => {
    const { dispatchPrompt } = show(HOLD);
    await card();
    screen.getByTestId('needs-you-ship-revert').focus();
    click('needs-you-ship-revert');
    expect(dispatchPrompt).not.toHaveBeenCalled();
    // Escape leaves the question, not the page, and the focus is back where it was asked
    expect(document.activeElement).toBe(screen.getByTestId('needs-you-ship-revert-confirm-no'));
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(screen.queryByTestId('needs-you-ship-revert-confirm')).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('needs-you-ship-revert')));
    click('needs-you-ship-revert');
    expect(screen.getByTestId('needs-you-ship-revert-confirm-yes').dataset.danger).toBe('true');
    click('needs-you-ship-revert-confirm-yes');
    expect(dispatchPrompt).toHaveBeenLastCalledWith(`prompt of ship:ship_hold:l1\n\n${D.ship.revertChoice}`, { autoSend: true });
    expect(sent('POST', '/ship/release/person')).toHaveLength(0);
  });
});

describe('a file behind its template', () => {
  const sha = 'f'.repeat(64);
  const DRIFT = item('template_drift:SELF.md:abc', 'template_drift', { kind: 'template_drift', file: 'SELF.md', drift: 'edited', template_sha256: sha });
  const diff = '--- SELF.md (yours)\n+++ SELF.md (new)\n@@ -1,2 +1,2 @@\n # SELF\n-old line\n+new line';
  beforeEach(() => { routes['GET /context-template-drift/SELF.md'] = { file: 'SELF.md', kind: 'edited', template_sha256: sha, diff }; });

  it('shows the difference; merging goes to a chat, taking the new one is confirmed', async () => {
    routes['POST /context-template-drift/SELF.md/replace'] = {};
    const { dispatchPrompt } = show(DRIFT);
    const shown = await screen.findByTestId('needs-you-drift-diff');
    expect([...shown.children].map((x) => [x.textContent, (x as HTMLElement).dataset.sign])).toEqual([[' # SELF', undefined], ['-old line', 'del'], ['+new line', 'add']]);
    click('needs-you-drift-merge');
    expect(dispatchPrompt).toHaveBeenLastCalledWith('prompt of template_drift:SELF.md:abc', { autoSend: true });
    click('needs-you-drift-replace');
    expect(sent('POST', '/context-template-drift/SELF.md/replace')).toHaveLength(0);
    click('needs-you-drift-replace-confirm-yes');
    await gone();
    expect(sent('POST', '/context-template-drift/SELF.md/replace')[0].body).toEqual({ template_sha256: sha });
  });

  it('keeping mine', async () => {
    routes['POST /context-template-drift/SELF.md/resolve'] = {};
    show(DRIFT);
    await card();
    click('needs-you-drift-keep');
    await gone();
    expect(sent('POST', '/context-template-drift/SELF.md/resolve')).toHaveLength(1);
  });

  it('the file opens beside the page, closes with the same button, and goes with the decision', async () => {
    routes['POST /context-template-drift/SELF.md/resolve'] = {};
    const { close } = show(DRIFT);
    await card();
    click('needs-you-file');
    expect((await screen.findByTestId('viewer')).textContent).toBe('.context/SELF.md');
    expect(screen.getByTestId('needs-you-card')).toBeTruthy();
    click('needs-you-file');
    expect(screen.queryByTestId('viewer')).toBeNull();
    click('needs-you-file');
    await screen.findByTestId('viewer');
    click('needs-you-drift-keep');
    await gone();
    await waitFor(() => expect(screen.queryByTestId('viewer')).toBeNull());
    expect(close).not.toHaveBeenCalled();
  });

  it('a difference that cannot be read says so and can be read again', async () => {
    routes['GET /context-template-drift/SELF.md'] = answers(new Error('down'), { file: 'SELF.md', kind: 'edited', template_sha256: sha, diff });
    show(DRIFT);
    fireEvent.click(await screen.findByTestId('needs-you-drift-retry'));
    expect(await screen.findByTestId('needs-you-drift-diff')).toBeTruthy();
  });

  it('a copy of unknown origin is compared in a chat only', async () => {
    show(item('template_drift:SELF.md:abc', 'template_drift', { kind: 'template_drift', file: 'SELF.md', drift: 'unrecorded' }));
    expect(await screen.findByTestId('needs-you-send')).toBeTruthy();
    expect(screen.queryByTestId('needs-you-drift-keep')).toBeNull();
  });
});

describe('data that was set aside', () => {
  const DB = { kind: 'db_recovery', isolated_path: '/app/data.db.corrupt-1', variant: 'db', store: 'data.db', size: 5 * 1024 * 1024,
    modified_at: new Date(Date.now() - 3 * 3600_000).toISOString(), decision: null, recover_error: null };
  const db = (over = {}) => item('db_recovery:x', 'db_recovery', { ...DB, ...over });

  it('shows the file, its size and age; discarding is confirmed', async () => {
    routes['POST /db-recovery/discard'] = {};
    show(db());
    await card();
    const file = screen.getByTestId('needs-you-db-file').textContent;
    for (const part of ['/app/data.db.corrupt-1', '5.0 MB', '3 h']) expect(file).toContain(part);
    click('needs-you-db-discard');
    click('needs-you-db-discard-confirm-no');
    click('needs-you-db-discard');
    expect(sent('POST', '/db-recovery/discard')).toHaveLength(0);
    click('needs-you-db-discard-confirm-yes');
    await gone();
    expect(sent('POST', '/db-recovery/discard')[0].body).toEqual({ isolated_path: DB.isolated_path });
  });

  it('recovering is recorded: it stays, says it takes effect after a restart, and has nothing left to click', async () => {
    routes['POST /db-recovery/recover'] = {};
    show(db(), [db({ decision: 'recover' })]);
    await card();
    click('needs-you-db-recover');
    expect((await screen.findByTestId('needs-you-db-recorded')).textContent).toBe(D.db.recorded);
    expect(sent('POST', '/db-recovery/recover')[0].body).toEqual({ isolated_path: DB.isolated_path });
    expect(screen.queryByTestId('needs-you-db-recover')).toBeNull();
    expect(screen.queryByTestId('needs-you-db-discard')).toBeNull();
  });

  it('a damaged copy is refused in the backend’s words, and so is the last try', async () => {
    routes['POST /db-recovery/recover'] = refused('The preserved copy is still damaged');
    show(db({ recover_error: 'disk full' }));
    await card();
    expect(screen.getByTestId('needs-you-db-last-error').textContent).toContain('disk full');
    click('needs-you-db-recover');
    expect((await screen.findByTestId('needs-you-decide-error')).textContent).toBe('The preserved copy is still damaged');
  });

  it('a settings file can only be discarded; one left in place is handled in a chat', async () => {
    show(db({ variant: 'file' }));
    await card();
    expect(screen.queryByTestId('needs-you-db-recover')).toBeNull();
    expect(screen.getByTestId('needs-you-db-discard')).toBeTruthy();
    cleanup();
    show(db({ variant: 'in_place' }));
    expect(await screen.findByTestId('needs-you-send')).toBeTruthy();
  });
});

describe('staged changes', () => {
  const STAGED = (...ids: string[]) => item(`context_staging:TOOLS.md:${ids.at(-1)}`, 'context_staging', { kind: 'context_staged', file: 'TOOLS.md', ids },
    { title: 'An agent proposed a change to TOOLS.md', summary: `TOOLS.md · ${ids.length} staged` });
  const change = (id: string, at: string, over = {}) => ({ id, status: 'pending', name: 'TOOLS.md', location: 'context', path: '/h/SwarmWS/.context/TOOLS.md', adoptable: true, why_not_adoptable: null, staged_at: at,
    last_error: null, diff: `Replace:\n--- now\n+++ staged\n@@ -1 +1,2 @@\n keep\n+new line ${id}`, ...over });
  const A = change('a', '2026-12-13T01:00:00Z'), B = change('b', '2026-12-14T01:00:00Z');

  it('several: only the item’s own, the newest first, each decided alone; the item goes with the last', async () => {
    routes['GET /context-staging'] = answers({ items: [A, B, change('c', '2026-12-14T02:00:00Z', { name: 'USER.md' })] }, { items: [A] });
    routes['POST /context-staging/b/adopt'] = {};
    routes['POST /context-staging/a/discard'] = {};
    const next = item('n', 'other', { kind: 'other' });     // what would come up if it were taken for gone
    routes['GET /attention'] = answers(queue(STAGED('a', 'b'), next), queue(STAGED('a'), next), queue());
    open();
    const blocks = await screen.findAllByTestId('staged-change');
    expect(blocks.map((b) => b.dataset.id)).toEqual(['b', 'a']);
    expect(blocks[0].textContent).toContain('+new line b');
    expect(blocks[0].textContent).toContain('1 changed line');
    const first = within(blocks[0]).getByTestId('staged-adopt');
    first.focus();
    fireEvent.click(first);
    // one at a time: the others wait for it
    expect((within(blocks[1]).getByTestId('staged-adopt') as HTMLButtonElement).disabled).toBe(true);
    // the item is still the one being decided, though its id names another change now
    await waitFor(() => expect(screen.getAllByTestId('staged-change').map((b) => b.dataset.id)).toEqual(['a']));
    expect(sent('POST', '/context-staging/b/adopt')).toHaveLength(1);
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('needs-you-head')));
    click('staged-discard');
    await gone();
    expect(sent('POST', '/context-staging/a/discard')).toHaveLength(1);
  });

  it('a refused adopt says why; nothing goes', async () => {
    routes['GET /context-staging'] = { items: [A] };
    routes['POST /context-staging/a/adopt'] = refused('TOOLS.md changed since this was staged');
    show(STAGED('a'));
    fireEvent.click(await screen.findByTestId('staged-adopt'));
    expect((await screen.findByTestId('staged-error')).textContent).toBe('TOOLS.md changed since this was staged');
    expect(screen.getByTestId('needs-you-card')).toBeTruthy();
  });

  it('one that cannot be applied any more says why and can only be discarded', async () => {
    routes['GET /context-staging'] = { items: [change('a', '2026-12-14T01:00:00Z', { adoptable: false, why_not_adoptable: 'the text it replaces is gone' })] };
    show(STAGED('a'));
    expect(await screen.findByText('the text it replaces is gone')).toBeTruthy();
    expect(screen.queryByTestId('staged-adopt')).toBeNull();
    expect(screen.getByTestId('staged-discard')).toBeTruthy();
    expect(screen.getByTestId('needs-you-ask-swarm')).toBeTruthy();
  });

  it('the file opens beside the page; a change to one outside the workspace has none', async () => {
    routes['GET /context-staging'] = { items: [A] };
    show(STAGED('a'));
    fireEvent.click(await screen.findByTestId('needs-you-file'));
    expect((await screen.findByTestId('viewer')).textContent).toBe('.context/TOOLS.md');
    // the product's own copy, and one of that name in another folder
    for (const other of [{ location: 'template' }, { path: '/elsewhere/.context/TOOLS.md' }]) {
      cleanup(); end();
      routes['GET /context-staging'] = { items: [change('a', '2026-12-14T01:00:00Z', other)] };
      show(STAGED('a'));
      await screen.findByTestId('staged-change');
      expect(screen.queryByTestId('needs-you-file')).toBeNull();
    }
  });

  it('the headers of a diff are left out, a removed line that looks like one is kept', () => {
    expect(bodyOf('Replace:\n--- now\n+++ staged\n@@ -1,2 +1,2 @@\n keep\n--- old rule\n+new\n@@ -9 +9 @@\n+more')).toEqual(['Replace:', ' keep', '--- old rule', '+new', '+more']);
  });
});

describe('a ToDo said to be done', () => {
  const mine = todo('t1', { review_state: 'completed', description: 'Book it', linked_context: JSON.stringify({ notes: 'the ticket is in the mail' }) });
  beforeEach(() => {
    routes['GET /todos'] = answers([mine], []);
    routes['GET /todos/t1/attachments'] = { attachments: [] };
  });

  it.each([['done', 'Is this done?', 'Yes, done'], ['yours', 'The rest is yours', 'I did it, close it'], ['lapsed', 'Its date has passed', 'Let it go']] as const)(
    'waiting because it is %s, it asks just that', async (wait, kind, verb) => {
      show(waiting('t1', wait));
      await card();
      expect([screen.getByTestId('needs-you-kind').textContent, words(screen.getByTestId('needs-you-todo-confirm'))]).toEqual([kind, verb]);
    });

  it('a change not saved is still there when it comes up again', async () => {
    routes['GET /attention'] = queue(waiting('t1'), item('x', 'ingestion', { kind: 'other' }));
    open();
    await card();
    fireEvent.click(await screen.findByTestId('needs-you-todo-edit'));
    fireEvent.change(screen.getByTestId('todo-edit-title'), { target: { value: 'typed' } });
    click('needs-you-peek');
    expect(screen.queryByTestId('todo-edit')).toBeNull();
    expect(screen.getByTestId('needs-you-peek').textContent).toContain('changes not saved');
    click('needs-you-peek');
    expect((screen.getByTestId('todo-edit-title') as HTMLTextAreaElement).value).toBe('typed');
    click('todo-edit-cancel');
    expect(document.activeElement).toBe(screen.getByTestId('needs-you-head'));
  });

  it('says what it is and what Swarm found; confirming closes it by the person’s route', async () => {
    routes['POST /todos/t1/confirm'] = { ...mine, status: 'handled', review_state: 'confirmed' };
    show(waiting('t1'));
    const c = await card();
    expect(screen.getByTestId('needs-you-head').textContent).toBe('todo t1');
    await waitFor(() => expect(c.textContent).toContain('the ticket is in the mail'));
    expect(c.textContent).toContain('Book it');
    click('needs-you-todo-confirm');
    await gone();
    expect(sent('POST', '/todos/t1/confirm')).toHaveLength(1);
    expect(sent('POST', '/todos/t1/mark-handled')).toHaveLength(0);
  });

  it('reopening puts it back on the person’s list', async () => {
    const back = todo('t1');
    routes['GET /todos'] = answers([mine], [back]);
    routes['POST /todos/t1/reopen'] = back;
    show(waiting('t1'));
    await card();
    click('needs-you-todo-reopen');
    await gone();
    expect(await within(screen.getByTestId('own-list')).findByText('todo t1')).toBeTruthy();
  });

  it('can be decided when the ToDos cannot be read; deleting is confirmed', async () => {
    routes['GET /todos'] = refused('down');
    routes['DELETE /todos/t1'] = {};
    show(waiting('t1'));
    await card();
    click('needs-you-todo-delete');
    expect(sent('DELETE', '/todos/t1')).toHaveLength(0);
    click('needs-you-todo-delete-confirm-yes');
    await gone();
    expect(sent('DELETE', '/todos/t1')).toHaveLength(1);
  });
});

describe('on the Welcome card', () => {
  it.each([['governance', { kind: 'governance', proposal_id: 'GC1' }], ['context_staging', { kind: 'context_staged', file: 'TOOLS.md', ids: ['a'] }], ['todo', { kind: 'todo_confirm', todo_id: 't1' }]])(
    'a %s item opens this page instead of filling the chat', (source, context) => {
      const onFill = vi.fn(), seen = vi.fn();
      window.addEventListener('swarm:show-needs-you', seen);
      render(<NeedsYouRow item={item('x', source, context) as unknown as AttentionEntry} onFill={onFill} onSend={() => undefined} />);
      click('needs-you-row-fill');
      window.removeEventListener('swarm:show-needs-you', seen);
      expect(seen).toHaveBeenCalledTimes(1);
      expect(onFill).not.toHaveBeenCalled();
      expect(screen.queryByTestId('needs-you-row-send')).toBeNull();
    });
});

it('sizes read as people read them', () => {
  expect([sizeText(512), sizeText(12 * 1024), sizeText(1.3 * 1024 * 1024), sizeText(null)]).toEqual(['512 B', '12 KB', '1.3 MB', '']);
});
