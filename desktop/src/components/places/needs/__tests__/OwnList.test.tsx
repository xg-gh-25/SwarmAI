/**
 * The person's own list on the Needs You page (../OwnList, ../TodoRow, ../TodoEdit, the
 * finished ones in ../QuietLists): a line typed is a ToDo and is never lost, a row holds what a
 * ToDo carries with every action its state allows, each by its own route, and a list that
 * cannot be read says so.
 */
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { answers, routes, sent, todo } from './backend';

vi.mock('../../../../services/api', async (orig) => ({ ...(await orig<Record<string, unknown>>()), default: (await import('./backend')).http }));
vi.mock('../../../swarm-out/useSwarmOutActivity', () => ({ useSwarmOutActivity: () => ({ waiting: 0, running: 0, known: true }) }));
vi.mock('../../../file-viewer/FileViewer', () => ({ default: ({ initialFile }: { initialFile: { filePath: string } }) => <div data-testid="viewer">{initialFile.filePath}</div> }));

import { ApiError } from '../../../../services/api';
import { end, open, start, words } from './harness';

const line = () => screen.getByTestId('todo-line') as HTMLInputElement;
const type = (text: string, key: object = { key: 'Enter' }) => { fireEvent.change(line(), { target: { value: text } }); fireEvent.keyDown(line(), key); };
const rows = () => screen.queryAllByTestId('todo-row').map((r) => r.dataset.id);
const row = (id: string) => screen.getAllByTestId('todo-row').find((r) => r.dataset.id === id)!;
const inRow = (id: string, what: string) => within(row(id)).getByTestId(what);
const none = (id: string, what: string) => within(row(id)).queryByTestId(what);
const openRow = async (id: string) => { await waitFor(() => expect(rows()).toContain(id)); fireEvent.click(inRow(id, 'todo-title')); };
const finished = async () => { fireEvent.click(await screen.findByTestId('needs-quiet-finished')); };
const long = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString();

beforeEach(async () => {
  await start();
  for (const id of ['t1', 't2', 'd1', 'd2']) routes[`GET /todos/${id}/attachments`] = { attachments: [] };
});
afterEach(() => { cleanup(); end(); });

describe('a line typed', () => {
  it('and Enter is a ToDo of the person’s, priority medium; the line is free and keeps the focus', async () => {
    routes['GET /todos'] = answers([todo('t1', { priority: 'low' })], [todo('t1', { priority: 'low' }), todo('n', { title: 'Call Bo' })]);
    routes['POST /todos'] = todo('n', { title: 'Call Bo' });
    open({ at: 'todo' });
    await waitFor(() => expect(rows()).toEqual(['t1']));
    type('  Call Bo ');
    expect(line().value).toBe('');
    // right above the line, though its priority would put it higher
    await waitFor(() => expect(rows()).toEqual(['t1', 'n']));
    expect(sent('POST', '/todos')[0].body).toEqual({ workspace_id: 'swarmws', title: 'Call Bo', source_type: 'manual', priority: 'medium', owner: 'person' });
    expect(document.activeElement).toBe(line());
  });

  it('and the button beside it is the same; with nothing typed it leads to the field', async () => {
    routes['POST /todos'] = todo('n', { title: 'Call Bo' });
    open();
    await screen.findByTestId('todo-none');
    fireEvent.click(screen.getByTestId('todo-write'));
    expect(sent('POST', '/todos')).toHaveLength(0);
    expect(document.activeElement).toBe(line());
    routes['GET /todos'] = [todo('n', { title: 'Call Bo' })];
    fireEvent.change(line(), { target: { value: ' Call Bo ' } });
    screen.getByTestId('todo-write').focus();
    fireEvent.click(screen.getByTestId('todo-write'));
    expect(line().value).toBe('');
    expect(document.activeElement).toBe(line());
    await waitFor(() => expect(rows()).toEqual(['n']));
    expect(sent('POST', '/todos').map((c) => (c.body as { title: string }).title)).toEqual(['Call Bo']);
  });

  it('nothing typed makes nothing; Enter that picks a word of an input method is not the end of the line', async () => {
    routes['POST /todos'] = todo('n');
    open();
    await screen.findByTestId('todo-none');
    type('   ');
    type('报xiao', { key: 'Enter', isComposing: true });
    type('报xiao', { key: 'Enter', keyCode: 229 });
    expect(sent('POST', '/todos')).toHaveLength(0);
    expect(line().value).toBe('报xiao');
  });

  it('one that was not saved is back in the line, with the reason', async () => {
    routes['POST /todos'] = () => { throw new ApiError({ code: 'VALIDATION_FAILED', message: 'a ToDo needs a priority' }, 400); };
    open();
    await screen.findByTestId('todo-none');
    type('Call Bo');
    await waitFor(() => expect(line().value).toBe('Call Bo'));
    expect(screen.getByTestId('todo-lost').textContent).toContain('a ToDo needs a priority');
  });

  it('when something else was typed meanwhile, it waits under the line and can be tried again', async () => {
    let fail: (e: Error) => void = () => undefined;
    routes['POST /todos'] = answers(new Promise((_, no) => { fail = no; }), todo('n', { title: 'Call Bo' }));
    open();
    await screen.findByTestId('todo-none');
    type('Call Bo');
    fireEvent.change(line(), { target: { value: 'Book the' } });
    await act(async () => { fail(new Error('down')); });
    expect(line().value).toBe('Book the');
    expect(screen.getByTestId('todo-lost').textContent).toContain('Call Bo');
    routes['GET /todos'] = [todo('n', { title: 'Call Bo' })];
    fireEvent.click(screen.getByTestId('todo-lost-retry'));
    await waitFor(() => expect(rows()).toEqual(['n']));
    expect(screen.queryByTestId('todo-lost')).toBeNull();
    expect(line().value).toBe('Book the');
  });

  it('one of the same name is not made twice: it says so, and stands once', async () => {
    routes['GET /todos'] = [todo('t1', { title: 'Call Bo' }), todo('t2')];
    routes['POST /todos'] = todo('t1', { title: 'Call Bo' });
    open();
    await waitFor(() => expect(rows()).toHaveLength(2));
    type('Call Bo');
    await waitFor(() => expect(screen.getByTestId('todo-said').textContent).toContain('Already on your list: Call Bo'));
    fireEvent.click(screen.getByTestId('todo-said-close'));
    expect(screen.getByTestId('todo-said').textContent).toBe('');
    type('Call Bo');
    await waitFor(() => expect(sent('POST', '/todos')).toHaveLength(2));
    await waitFor(() => expect(rows()).toEqual(['t2', 't1']));
  });

  it('Escape clears the line first', async () => {
    open();
    await screen.findByTestId('todo-none');
    fireEvent.change(line(), { target: { value: 'x' } });
    fireEvent.keyDown(line(), { key: 'Escape' });
    expect(line().value).toBe('');
  });
});

describe('a row', () => {
  it('the round closes it by its own route, with a way back, and the focus goes to the next one', async () => {
    const done = todo('t1', { status: 'handled', completed_at: long(0) });
    routes['GET /todos'] = answers([todo('t1'), todo('t2')], [done, todo('t2')], [todo('t1'), todo('t2')]);
    routes['POST /todos/t1/mark-handled'] = { status: 'handled', todo_id: 't1' };
    routes['POST /todos/t1/reopen'] = todo('t1');
    open();
    await waitFor(() => expect(rows()).toHaveLength(2));
    inRow('t1', 'todo-round').focus();
    fireEvent.click(inRow('t1', 'todo-round'));
    await waitFor(() => expect(rows()).toEqual(['t2']));
    expect(sent('PUT', '/todos/t1')).toHaveLength(0);          // never by an edit of its status
    expect(document.activeElement).toBe(inRow('t2', 'todo-title'));
    expect(screen.getByTestId('todo-said').textContent).toContain('Done: todo t1');
    fireEvent.click(screen.getByTestId('todo-undo'));
    await waitFor(() => expect(rows().sort()).toEqual(['t1', 't2']));
    expect(sent('POST', '/todos/t1/reopen')).toHaveLength(1);
  });

  it('one that was handed over is with the same chat again after undo; one that waited for something is reopened', async () => {
    const with_ = todo('t1', { dispatched_tab_label: 'Tab 2', dispatched_session_id: 's9', dispatched_at: long(0) });
    const t2 = todo('t2', { done_when: { kind: 'date', at: '2099-01-01', then: 'done' } });
    routes['GET /todos'] = answers([with_, t2], [t2], [with_, t2]);
    routes['POST /todos/t1/mark-handled'] = {}; routes['POST /todos/t2/mark-handled'] = {};
    routes['POST /todos/t1/reopen'] = todo('t1');
    routes['POST /todos/t1/dispatch'] = with_;
    open();
    await waitFor(() => expect(rows()).toHaveLength(2));
    fireEvent.click(inRow('t1', 'todo-round'));
    expect(words(await screen.findByTestId('todo-undo'))).toBe('Undo');
    screen.getByTestId('todo-undo').focus();
    fireEvent.click(screen.getByTestId('todo-undo'));
    await waitFor(() => expect(sent('POST', '/todos/t1/dispatch')[0]?.body).toEqual({ tab_label: 'Tab 2', session_id: 's9' }));
    await waitFor(() => expect(document.activeElement).toBe(inRow('t1', 'todo-title')));
    fireEvent.click(inRow('t2', 'todo-round'));
    await waitFor(() => expect(words(screen.getByTestId('todo-undo'))).toBe('Reopen'));
  });

  it('the second click of a double click on a round does not finish the next one', async () => {
    routes['GET /todos'] = answers([todo('t1'), todo('t2')], [todo('t2')]);
    routes['POST /todos/t1/mark-handled'] = {}; routes['POST /todos/t2/mark-handled'] = {};
    open();
    await waitFor(() => expect(rows()).toHaveLength(2));
    fireEvent.click(inRow('t1', 'todo-round'), { detail: 1 });
    await waitFor(() => expect(rows()).toEqual(['t2']));
    fireEvent.click(inRow('t2', 'todo-round'), { detail: 2 });
    expect(sent('POST', '/todos/t2/mark-handled')).toHaveLength(0);
  });

  it('an undo that is refused can be tried again', async () => {
    routes['GET /todos'] = answers([todo('t1')], []);
    routes['POST /todos/t1/mark-handled'] = {};
    routes['POST /todos/t1/reopen'] = () => { throw new Error('down'); };
    open();
    await waitFor(() => expect(rows()).toEqual(['t1']));
    fireEvent.click(inRow('t1', 'todo-round'));
    fireEvent.click(await screen.findByTestId('todo-undo'));
    // beside its button, which is in sight however long the list is
    expect(within(screen.getByTestId('todo-said')).queryByTestId('todo-undo-error') ?? await within(screen.getByTestId('todo-said')).findByTestId('todo-undo-error')).toBeTruthy();
    expect(screen.getByTestId('todo-undo')).toBeTruthy();
  });

  it('a change that is refused leaves the row and says why', async () => {
    routes['GET /todos'] = [todo('t1')];
    routes['POST /todos/t1/mark-handled'] = () => { throw new Error('network'); };
    open();
    await waitFor(() => expect(rows()).toEqual(['t1']));
    fireEvent.click(inRow('t1', 'todo-round'));
    expect((await screen.findByTestId('todo-error')).textContent).toMatch(/did not work/);
    expect(rows()).toEqual(['t1']);
  });

  it('is handed to Swarm, or into a chat: each by its own way, and only what landed in a tab closes the page', async () => {
    routes['GET /todos'] = [todo('t1')];
    const { dispatchTodo, dispatchTodoToTab, close } = open();
    await waitFor(() => expect(rows()).toEqual(['t1']));
    fireEvent.click(inRow('t1', 'todo-title'));
    fireEvent.click(inRow('t1', 'todo-hand-open'));
    expect(dispatchTodo).toHaveBeenCalledWith(expect.objectContaining({ id: 't1' }));
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(close).not.toHaveBeenCalled();
    fireEvent.click(inRow('t1', 'todo-chat'));
    expect(dispatchTodoToTab).toHaveBeenCalledWith(expect.objectContaining({ id: 't1' }));
    expect(dispatchTodo).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(close).toHaveBeenCalledTimes(1));
  });

  it('one Swarm Out holds is not handed over a second time; back to pending, it can be', async () => {
    routes['GET /todos'] = answers([todo('t1', { dispatched_tab_label: 'Swarm Out', dispatched_at: long(0) })], [todo('t1')]);
    routes['POST /todos/t1/retreat'] = todo('t1');
    open();
    await openRow('t1');
    for (const x of ['todo-hand-open', 'todo-chat']) expect(none('t1', x)).toBeNull();
    expect(inRow('t1', 'todo-title').textContent).toContain('with Swarm');
    inRow('t1', 'todo-back').focus();
    fireEvent.click(inRow('t1', 'todo-back'));
    await waitFor(() => expect(none('t1', 'todo-hand-open')).toBeTruthy());
    // the button went with what it did: the focus is on the row, not lost
    expect(document.activeElement).toBe(inRow('t1', 'todo-title'));
    expect(sent('POST', '/todos/t1/retreat')).toHaveLength(1);
  });

  it('one being discussed goes back to pending by retreat, and can still go into a chat', async () => {
    routes['GET /todos'] = [todo('t1', { status: 'in_discussion', dispatched_tab_label: 'Tab 2' })];
    routes['POST /todos/t1/retreat'] = todo('t1');
    open();
    await openRow('t1');
    expect(inRow('t1', 'todo-chat')).toBeTruthy();
    fireEvent.click(inRow('t1', 'todo-back'));
    await waitFor(() => expect(sent('POST', '/todos/t1/retreat')).toHaveLength(1));
  });

  it('not needed: cancelled by its route; deleting asks first', async () => {
    routes['GET /todos'] = answers([todo('t1'), todo('t2')], [todo('t1', { status: 'cancelled' }), todo('t2')], [todo('t1', { status: 'cancelled' })]);
    routes['POST /todos/t1/mark-cancelled'] = { status: 'cancelled', todo_id: 't1' };
    routes['DELETE /todos/t2'] = { status: 'deleted', todo_id: 't2' };
    open();
    await openRow('t1');
    fireEvent.click(inRow('t1', 'todo-cancel'));
    await waitFor(() => expect(rows()).toEqual(['t2']));
    fireEvent.click(inRow('t2', 'todo-title'));
    fireEvent.click(inRow('t2', 'todo-delete'));
    expect(sent('DELETE', '/todos/t2')).toHaveLength(0);
    fireEvent.click(screen.getByTestId('todo-delete-confirm-yes'));
    await waitFor(() => expect(rows()).toEqual([]));
    expect(document.activeElement).toBe(line());
  });

  it('shows everything it carries: what it waits for, next step, description, its packet, where it comes from', async () => {
    routes['GET /todos'] = [todo('t1', { source_type: 'ai_detected', description: 'the background', due_date: '2099-01-02', priority: 'high',
      done_when: { kind: 'date', at: '2026-12-20', then: 'expire' }, linked_context: JSON.stringify({ next_step: 'do the thing', acceptance: 'green', files: ['a.ts'], design_docs: ['d.md'],
        commits: ['abc123'], sessions: ['s1'], memory_refs: ['m1'], blockers: ['x'], notes: 'a note' }) })];
    open();
    await openRow('t1');
    const text = row('t1').textContent ?? '';
    for (const part of ['the background', 'do the thing', 'green', 'a.ts', 'd.md', 'abc123', 's1', 'm1', 'a note', '2026-12-20', 'Found by Swarm', 'important', 'Jan 2, 2099']) expect(text).toContain(part);
    expect(text).not.toContain('ai_detected');
    expect(inRow('t1', 'todo-title').getAttribute('aria-expanded')).toBe('true');
  });

  it('its files open beside the page, never by leaving it', async () => {
    routes['GET /todos'] = [todo('t1')];
    routes['GET /todos/t1/attachments'] = { attachments: [{ id: 'a', todo_id: 't1', filename: 'shot.png', rel_path: 'Attachments/todos/t1/shot.png', size: 1234, created_at: long(0) }] };
    const fired = vi.fn();
    document.addEventListener('swarm:open-file', fired);
    const { close } = open();
    await openRow('t1');
    fireEvent.click(await screen.findByTestId('todo-attachment-open'));
    expect((await screen.findByTestId('viewer')).textContent).toBe('Attachments/todos/t1/shot.png');
    document.removeEventListener('swarm:open-file', fired);
    expect(fired).not.toHaveBeenCalled();
    expect(close).not.toHaveBeenCalled();
  });
});

describe('editing', () => {
  const PACKET = { next_step: 'old step', files: ['a.ts', 'b.ts'], commits: ['abc123'], design_docs: ['d.md'], sessions: ['s1'], memory_refs: ['m1'], blockers: ['x'], acceptance: 'done when green', notes: 'keep me' };
  const edit = async (over = {}) => {
    routes['GET /todos'] = [todo('t1', { linked_context: JSON.stringify(PACKET), ...over })];
    routes['PUT /todos/t1'] = (_c: unknown, body: Record<string, unknown>) => todo('t1', body);
    const page = open();
    await openRow('t1');
    fireEvent.click(inRow('t1', 'todo-edit-open'));
    return page;
  };
  const put = (id: string, value: string) => fireEvent.change(screen.getByTestId(`todo-edit-${id}`), { target: { value } });
  const save = async () => { fireEvent.click(screen.getByTestId('todo-edit-save')); await waitFor(() => expect(sent('PUT', '/todos/t1')).toHaveLength(1)); return sent('PUT', '/todos/t1')[0].body as Record<string, unknown>; };

  it('writes title, priority, day, description and next step, and keeps everything else it carries', async () => {
    await edit();
    put('title', 'New title'); put('desc', 'why'); put('next', 'new step'); put('due', '2026-12-31');
    fireEvent.click(screen.getByTestId('todo-edit-pri-high'));
    const body = await save();
    expect(body).toMatchObject({ title: 'New title', description: 'why', priority: 'high', due_date: new Date(2026, 11, 31, 23, 59, 59).toISOString() });
    expect(JSON.parse(body.linked_context as string)).toEqual({ ...PACKET, next_step: 'new step' });
    await waitFor(() => expect(screen.queryByTestId('todo-edit')).toBeNull());
    expect(document.activeElement).toBe(inRow('t1', 'todo-title'));
  });

  it('a day that was not touched is not sent; one that was emptied is taken off', async () => {
    await edit({ due_date: '2026-12-31T00:00:00' });
    expect((screen.getByTestId('todo-edit-due') as HTMLInputElement).value).toBe('2026-12-31');
    put('title', 'x');
    expect(await save()).not.toHaveProperty('due_date');
    cleanup(); await start();
    routes['GET /todos/t1/attachments'] = { attachments: [] };
    await edit({ due_date: '2026-12-31T00:00:00' });
    put('due', '');
    expect(await save()).toMatchObject({ due_date: null });
  });

  it('an emptied only next step is stored as empty; one saved without a priority keeps none', async () => {
    await edit({ linked_context: JSON.stringify({ next_step: 'old' }), priority: 'none' });
    put('next', '');
    const body = await save();
    expect(body.linked_context).toBe('');
    expect(body).not.toHaveProperty('priority');
  });

  it('what was typed outlives the row, another row and the page; only Save and Cancel end it', async () => {
    const page = await edit();
    put('title', 'typed');
    fireEvent.click(inRow('t1', 'todo-title'));
    expect(inRow('t1', 'todo-title').textContent).toContain('changes not saved');
    page.unmount();
    open({}, page.qc);
    await openRow('t1');
    expect((screen.getByTestId('todo-edit-title') as HTMLTextAreaElement).value).toBe('typed');
    fireEvent.click(screen.getByTestId('todo-edit-cancel'));
    fireEvent.click(inRow('t1', 'todo-edit-open'));
    expect((screen.getByTestId('todo-edit-title') as HTMLTextAreaElement).value).toBe('todo t1');
  });

  it('only what was changed is sent, the next step into what the ToDo holds by then', async () => {
    await edit();
    put('next', 'mine');
    routes['GET /todos'] = [todo('t1', { linked_context: JSON.stringify({ ...PACKET, commits: ['abc123', 'later'] }) })];
    const body = await save();
    expect(Object.keys(body)).toEqual(['linked_context']);
    expect(JSON.parse(body.linked_context as string)).toEqual({ ...PACKET, commits: ['abc123', 'later'], next_step: 'mine' });
  });

  it('one in which nothing was changed ends with its form; what was not touched follows the ToDo', async () => {
    const page = await edit();
    fireEvent.click(inRow('t1', 'todo-title'));
    await act(async () => undefined);
    fireEvent.click(inRow('t1', 'todo-title'));
    expect(inRow('t1', 'todo-body')).toBeTruthy();
    fireEvent.click(inRow('t1', 'todo-edit-open'));
    put('title', 'mine');
    routes['GET /todos'] = [todo('t1', { linked_context: JSON.stringify({ ...PACKET, next_step: 'theirs' }) })];
    await act(async () => { await page.qc.invalidateQueries({ queryKey: ['overlay', 'todo'] }); });
    await waitFor(() => expect((screen.getByTestId('todo-edit-next') as HTMLTextAreaElement).value).toBe('theirs'));
    expect(Object.keys(await save())).toEqual(['title']);
  });

  it('what somebody else changed in the same field is said before it is replaced', async () => {
    await edit();
    put('desc', 'mine');
    routes['GET /todos'] = [todo('t1', { description: 'theirs', linked_context: JSON.stringify(PACKET) })];
    fireEvent.click(screen.getByTestId('todo-edit-save'));
    await waitFor(() => expect(screen.getByTestId('todo-edit-error').textContent).toContain('Description: theirs'));
    expect(sent('PUT', '/todos/t1')).toHaveLength(0);
    expect(await save()).toEqual({ description: 'mine' });
  });

  it('what is typed while a save runs stays, Cancel does not pretend to stop it, and the focus is left where it is', async () => {
    await edit();
    let done: (v: unknown) => void = () => undefined;
    routes['PUT /todos/t1'] = () => new Promise((r) => { done = r; });
    put('title', 'one');
    await save();
    fireEvent.click(screen.getByTestId('todo-edit-cancel'));
    expect(screen.getByTestId('todo-edit')).toBeTruthy();
    put('title', 'one two');
    routes['GET /todos'] = [todo('t1', { title: 'one', linked_context: JSON.stringify(PACKET) })];
    await act(async () => { done(todo('t1', { title: 'one', linked_context: JSON.stringify(PACKET) })); });
    expect((screen.getByTestId('todo-edit-title') as HTMLTextAreaElement).value).toBe('one two');
    fireEvent.click(screen.getByTestId('todo-edit-save'));
    await waitFor(() => expect(sent('PUT', '/todos/t1')).toHaveLength(2));
    line().focus();
    await act(async () => { done(todo('t1', { title: 'one two', linked_context: JSON.stringify(PACKET) })); });
    await waitFor(() => expect(screen.queryByTestId('todo-edit')).toBeNull());
    expect(document.activeElement).toBe(line());
  });

  it('no title, or a save that fails, says so and keeps what was typed', async () => {
    await edit();
    put('title', '  ');
    fireEvent.click(screen.getByTestId('todo-edit-save'));
    expect(screen.getByTestId('todo-edit-error').textContent).toBe('Say what there is to do.');
    expect(sent('PUT', '/todos/t1')).toHaveLength(0);
    routes['PUT /todos/t1'] = () => { throw new Error('down'); };
    put('title', 'typed');
    fireEvent.click(screen.getByTestId('todo-edit-save'));
    await waitFor(() => expect(screen.getByTestId('todo-edit-error').textContent).toContain('Not saved'));
    expect((screen.getByTestId('todo-edit-title') as HTMLTextAreaElement).value).toBe('typed');
  });

  it('Escape leaves an untouched form, not one with something typed in it, and never the page', async () => {
    await edit();
    const reached = vi.fn();
    window.addEventListener('keydown', reached);
    put('title', 'typed');
    fireEvent.keyDown(screen.getByTestId('todo-edit-title'), { key: 'Escape' });
    expect(screen.getByTestId('todo-edit')).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByTestId('todo-edit-cancel'));
    put('title', 'todo t1');
    fireEvent.keyDown(screen.getByTestId('todo-edit-title'), { key: 'Escape' });
    window.removeEventListener('keydown', reached);
    expect(screen.queryByTestId('todo-edit')).toBeNull();
    expect(reached).not.toHaveBeenCalled();
  });

  it('files are added and removed at once; one that is refused is named, the others stay', async () => {
    const att = (id: string, filename: string) => ({ id, todo_id: 't1', filename, rel_path: `Attachments/todos/t1/${filename}`, size: 5, created_at: long(0) });
    await edit();
    let n = 0;
    routes['POST /todos/t1/attachments'] = () => { n += 1; if (n === 1) throw new Error('too big'); return att('b', 'b.txt'); };
    routes['DELETE /todos/t1/attachments/b'] = {};
    fireEvent.change(screen.getByTestId('todo-edit-pick'), { target: { files: [new File(['a'], 'a.txt'), new File(['b'], 'b.txt')] } });
    await waitFor(() => expect(screen.getAllByTestId('todo-edit-file').map((x) => x.textContent)).toEqual([expect.stringContaining('b.txt')]));
    expect(screen.getByTestId('todo-edit-error').textContent).toContain('a.txt');
    fireEvent.click(screen.getByRole('button', { name: 'Remove b.txt' }));
    await waitFor(() => expect(screen.queryByTestId('todo-edit-file')).toBeNull());
  });
});

describe('what is listed', () => {
  it('every open one however old, twelve until all are asked for, in one order', async () => {
    routes['GET /todos'] = Array.from({ length: 300 }, (_, i) => todo(`x${i}`, { created_at: long(400 - i), priority: i === 7 ? 'high' : 'medium' }));
    open();
    await waitFor(() => expect(rows()).toHaveLength(12));
    expect(rows().slice(0, 2)).toEqual(['x7', 'x299']);
    fireEvent.click(screen.getByTestId('todo-all'));
    expect(rows()).toHaveLength(300);
    expect(document.activeElement).toBe(within(screen.getAllByTestId('todo-row')[12]).getByTestId('todo-title'));
    expect(screen.queryByTestId('todo-cut')).toBeNull();
  });

  it('a read that ended at its limit says that not all are here', async () => {
    routes['GET /todos'] = Array.from({ length: 1000 }, (_, i) => todo(`x${i}`));
    open();
    expect((await screen.findByTestId('todo-cut')).textContent).toContain('1000');
  });

  it('one waiting for a confirmation that the queue does not hold is not lost: it is a row, to confirm there', async () => {
    routes['GET /todos'] = answers([todo('t1', { review_state: 'completed' })], []);
    routes['POST /todos/t1/confirm'] = todo('t1', { status: 'handled', review_state: 'confirmed' });
    open();
    await openRow('t1');
    for (const x of ['todo-hand-open', 'todo-chat', 'todo-done', 'todo-round']) expect(none('t1', x)).toBeNull();
    fireEvent.click(inRow('t1', 'todo-confirm'));
    await waitFor(() => expect(rows()).toEqual([]));
    // the queue is read again with it
    await waitFor(() => expect(sent('GET', '/attention')).toHaveLength(2));
  });

  it('while it loads it does not say there is nothing', () => {
    routes['GET /todos'] = new Promise(() => undefined);
    open();
    expect(screen.getByTestId('todo-loading')).toBeTruthy();
    expect(screen.queryByTestId('todo-none')).toBeNull();
  });

  it.each([[400, 'was refused (HTTP 400)'], [503, 'may not be answering']])('a list that cannot be read (%i) says what is wrong, and can be read again', async (status, words) => {
    routes['GET /todos'] = answers(new ApiError({ code: 'X', message: 'm' }, status), [todo('t1')]);
    open();
    expect((await screen.findByTestId('todo-load-error')).textContent).toContain(words);
    expect(line()).toBeTruthy();
    fireEvent.click(screen.getByTestId('todo-load-retry'));
    await waitFor(() => expect(rows()).toEqual(['t1']));
  });
});

describe('the finished ones', () => {
  it('are counted at the end, done and cancelled, the last one first; older ones once asked for', async () => {
    const d1 = todo('d1', { status: 'handled', completed_at: long(2) }), d2 = todo('d2', { status: 'cancelled', updated_at: long(1) });
    routes['GET /todos'] = [todo('t1')];
    routes['GET /todos/history'] = answers({ todos: [d1, d2], count: 2 }, { todos: [d1, d2, todo('old', { status: 'handled', completed_at: long(90) })], count: 3 });
    open();
    expect(words(await screen.findByTestId('needs-quiet-finished'))).toBe('Finished on your list2');
    expect(rows()).toEqual(['t1']);
    await finished();
    expect(rows()).toEqual(['t1', 'd2', 'd1']);
    expect(sent('GET', '/todos/history')).toHaveLength(1);
    expect(sent('GET', '/todos/history')[0].url).toContain('window_days=30');
    fireEvent.click(screen.getByTestId('todo-older'));
    await waitFor(() => expect(rows()).toEqual(['t1', 'd2', 'd1', 'old']));
    expect(sent('GET', '/todos/history')[1].url).not.toContain('window_days');
    expect(screen.queryByTestId('todo-older')).toBeNull();
  });

  it('can be opened again from the row, unopened; the second click of a double click opens no other', async () => {
    const d1 = todo('d1', { status: 'handled', completed_at: long(1) }), d2 = todo('d2', { status: 'cancelled', completed_at: long(2) });
    routes['GET /todos/history'] = { todos: [d1, d2], count: 2 };
    routes['POST /todos/d1/reopen'] = todo('d1'); routes['POST /todos/d2/reopen'] = todo('d2');
    open();
    await finished();
    routes['GET /todos'] = [todo('d1')]; routes['GET /todos/history'] = { todos: [d2], count: 1 };
    fireEvent.click(inRow('d1', 'todo-reopen'), { detail: 1 });
    await waitFor(() => expect(within(screen.getByTestId('own-list')).queryByText('todo d1')).toBeTruthy());
    fireEvent.click(inRow('d2', 'todo-reopen'), { detail: 2 });
    expect(sent('POST', '/todos/d2/reopen')).toHaveLength(0);
  });

  it('one Swarm closed says on which fact, or what a check found, and can be reopened', async () => {
    const fact = { by: 'swarm', condition: { kind: 'swarm_out_run', ref: 'so_0123456789ab', states: ['accepted'], then: 'done' }, observed: 'accepted', source: 'swarm_out_run', then: 'done', checked_at: long(1) };
    routes['GET /todos/history'] = { todos: [todo('d1', { status: 'handled', review_state: 'confirmed', completed_at: long(1), closed_by: fact }),
      todo('d2', { status: 'handled', review_state: 'confirmed', completed_at: long(2), closed_by: { by: 'close_judge', verdict: 'close', evidence: ['commit:abc'], judge_session: 's', at: long(2) } })], count: 2 };
    routes['POST /todos/d1/reopen'] = todo('d1');
    open();
    await finished();
    fireEvent.click(inRow('d2', 'todo-title'));
    expect(inRow('d2', 'todo-closedbyjudge').textContent).toContain('commit:abc');
    fireEvent.click(inRow('d1', 'todo-title'));
    expect(inRow('d1', 'todo-closedby').textContent).toContain('Its work in Swarm Out was accepted.');
    for (const x of ['todo-hand-open', 'todo-chat', 'todo-done', 'todo-cancel']) expect(none('d1', x)).toBeNull();
    routes['GET /todos'] = [todo('d1')];
    fireEvent.click(inRow('d1', 'todo-reopen'));
    await waitFor(() => expect(within(screen.getByTestId('own-list')).queryByText('todo d1')).toBeTruthy());
    expect(sent('POST', '/todos/d1/reopen')).toHaveLength(1);
  });
});
