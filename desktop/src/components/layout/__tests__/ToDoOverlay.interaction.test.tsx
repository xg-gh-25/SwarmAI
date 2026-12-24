import type React from 'react';
/**
 * ToDoOverlay interaction tests (run_7ccfe39f — flat-table redesign).
 *
 * Locks the behaviors the todoTable pure-unit tests can't reach — the wired
 * component contract:
 *   1. New ToDo create MUST post workspace_id='swarmws' (else backend 422s).
 *   2. Clicking a row ACTION (Dispatch/Withdraw) must NOT open the detail drawer.
 *   3. Clicking the row BODY DOES open the drawer.
 *   4. Withdraw calls todosService.delete + removes the row optimistically.
 *   5. Status chips filter the table (default 'Open' hides terminal rows).
 *   6. Clicking a column header sorts (toggles direction).
 *   7. Load-error classification (4xx client vs 5xx/network outage).
 *
 * Data source: ToDoContent fetches list() + history() and merges. Both mocked.
 */
import { StrictMode } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { ToDoContent } from '../ToDoOverlay';
import { todosService } from '../../../services/todos';
import { ApiError } from '../../../services/api';
import type { ToDo } from '../../../types/todo';
import { QueryClient as __QC, QueryClientProvider as __QCP } from '@tanstack/react-query';
import { render as __render } from '@testing-library/react';
// The overlay reads its data through TanStack Query (overlayQueries): a fresh client
// per render, so no cache carries over between tests.
const renderQ = (ui: React.ReactElement) =>
  __render(<__QCP client={new __QC({ defaultOptions: { queries: { retry: false } } })}>{ui}</__QCP>);

vi.mock('../../../services/todos', () => ({
  todosService: {
    list: vi.fn(),
    history: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    delete: vi.fn(),
    dispatch: vi.fn(),
    retreat: vi.fn(),
    markHandled: vi.fn(),
    markCancelled: vi.fn(),
    confirm: vi.fn(),
    reopen: vi.fn(),
    listAttachments: vi.fn(),
    uploadAttachment: vi.fn(),
    deleteAttachment: vi.fn(),
  },
}));

const RECENT = new Date().toISOString(); // within any range window

function mkTodo(over: Partial<ToDo> = {}): ToDo {
  return {
    id: 't1', workspaceId: 'swarmws', title: 'Seeded todo', description: 'desc',
    source: null, sourceType: 'ai_detected', status: 'pending', priority: 'high',
    dueDate: null,
    linkedContext: JSON.stringify({ next_step: 'do the thing', files: ['a.ts'] }),
    taskId: null, reviewState: null, reviewKind: null,
    dispatchedSessionId: null, dispatchedTabLabel: null, dispatchedAt: null,
    completedAt: null, reviewedAt: null,
    sourceRef: null, doneWhen: null, closedBy: null, closedByJudge: null, owner: 'person',
    createdAt: RECENT, updatedAt: RECENT,
    ...over,
  };
}

const mockList = (rows: ToDo[]) => (todosService.list as ReturnType<typeof vi.fn>).mockResolvedValue(rows);
const mockHistory = (rows: ToDo[] = []) => (todosService.history as ReturnType<typeof vi.fn>).mockResolvedValue({ todos: rows, count: rows.length });

describe('ToDoOverlay (flat table)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockList([mkTodo()]);
    mockHistory([]);
    (todosService.create as ReturnType<typeof vi.fn>).mockResolvedValue(mkTodo({ id: 'new' }));
    (todosService.delete as ReturnType<typeof vi.fn>).mockResolvedValue(undefined);
    (todosService.markHandled as ReturnType<typeof vi.fn>).mockResolvedValue(undefined);
    (todosService.markCancelled as ReturnType<typeof vi.fn>).mockResolvedValue(undefined);
    (todosService.retreat as ReturnType<typeof vi.fn>).mockResolvedValue(mkTodo({ dispatchedAt: null }));
    (todosService.listAttachments as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    (todosService.uploadAttachment as ReturnType<typeof vi.fn>).mockResolvedValue({ id: 'att1', todoId: 't1', filename: 'x', relPath: 'x', size: 1, createdAt: RECENT });
    (todosService.deleteAttachment as ReturnType<typeof vi.fn>).mockResolvedValue(undefined);
  });

  it('renders a row for each todo', async () => {
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    expect(await screen.findByTestId('todo-row')).toBeTruthy();
  });

  it('New ToDo posts workspace_id=swarmws + encodes next_step', async () => {
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    fireEvent.click(screen.getByTestId('todo-new-btn'));
    fireEvent.change(await screen.findByTestId('todo-form-title'), { target: { value: 'My task' } });
    fireEvent.change(screen.getByTestId('todo-form-nextstep'), { target: { value: 'Read X first' } });
    fireEvent.click(screen.getByTestId('todo-form-pri-medium'));
    fireEvent.click(screen.getByTestId('todo-form-submit'));

    await waitFor(() => expect(todosService.create).toHaveBeenCalledTimes(1));
    const arg = (todosService.create as ReturnType<typeof vi.fn>).mock.calls[0][0];
    expect(arg.workspaceId).toBe('swarmws');
    expect(arg.title).toBe('My task');
    expect(arg.sourceType).toBe('manual');
    expect(JSON.parse(arg.linkedContext).next_step).toBe('Read X first');
  });

  it('New ToDo blocks empty title (no create call)', async () => {
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    fireEvent.click(screen.getByTestId('todo-new-btn'));
    fireEvent.click(await screen.findByTestId('todo-form-submit'));
    expect(await screen.findByTestId('todo-form-err')).toBeTruthy();
    expect(todosService.create).not.toHaveBeenCalled();
  });

  it('clicking a row ACTION does NOT open the drawer (stopPropagation)', async () => {
    renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    const row = await screen.findByTestId('todo-row');
    fireEvent.click(within(row).getByTestId('todo-action-dispatch'));
    expect(screen.queryByTestId('todo-detail-drawer')).toBeNull();
  });

  // Two ways to start a ToDo: hand it to Swarm Out (onDispatch) or do it in a chat tab
  // (onDispatchToTab). Each button calls its own handler, and only a landing closes.
  it('row: "do in a chat tab" calls onDispatchToTab, not onDispatch, and closes once it lands', async () => {
    const onDispatch = vi.fn(() => false);
    const onDispatchToTab = vi.fn(() => true);
    const close = vi.fn();
    renderQ(<ToDoContent onDispatch={onDispatch} onDispatchToTab={onDispatchToTab} close={close} />);
    const row = await screen.findByTestId('todo-row');
    fireEvent.click(within(row).getByTestId('todo-action-dispatch-tab'));
    expect(onDispatchToTab).toHaveBeenCalledWith(expect.objectContaining({ id: 't1' }));
    expect(onDispatch).not.toHaveBeenCalled();
    expect(screen.queryByTestId('todo-detail-drawer')).toBeNull();
    await waitFor(() => expect(close).toHaveBeenCalledTimes(1));
  });

  it('row: a refused tab landing keeps the overlay open', async () => {
    const close = vi.fn();
    renderQ(<ToDoContent onDispatch={() => false} onDispatchToTab={() => false} close={close} />);
    const row = await screen.findByTestId('todo-row');
    fireEvent.click(within(row).getByTestId('todo-action-dispatch-tab'));
    await new Promise((r) => setTimeout(r, 50));
    expect(close).not.toHaveBeenCalled();
  });

  it('drawer: both actions are offered and each calls its own handler', async () => {
    const onDispatch = vi.fn(() => false);
    const onDispatchToTab = vi.fn(() => false);
    renderQ(<ToDoContent onDispatch={onDispatch} onDispatchToTab={onDispatchToTab} close={() => {}} />);
    fireEvent.click(await screen.findByTestId('todo-row'));
    const drawer = await screen.findByTestId('todo-detail-drawer');
    fireEvent.click(within(drawer).getByTestId('todo-drawer-dispatch-tab'));
    expect(onDispatchToTab).toHaveBeenCalledTimes(1);
    expect(onDispatch).not.toHaveBeenCalled();
    fireEvent.click(within(drawer).getByTestId('todo-drawer-dispatch'));
    expect(onDispatch).toHaveBeenCalledTimes(1);
  });

  it('no tab action for a ToDo Swarm Out already holds, nor without a tab handler', async () => {
    // Both rows are In Progress; only the one in a chat tab (not Swarm Out's) offers it,
    // so the absence below is the Swarm Out rule, not the filter.
    mockList([
      mkTodo({ id: 'so', title: 'With Swarm Out', dispatchedTabLabel: 'Swarm Out', dispatchedAt: RECENT }),
      mkTodo({ id: 'tb', title: 'In a tab', dispatchedTabLabel: 'Tab 2', dispatchedAt: RECENT }),
    ]);
    const { unmount } = renderQ(<ToDoContent onDispatch={() => false} onDispatchToTab={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    fireEvent.click(screen.getByTestId('todo-chip-In-Progress'));
    await screen.findByText('In a tab');
    const rows = screen.getAllByTestId('todo-row');
    const row = rows.find((r) => within(r).queryByText('With Swarm Out'))!;
    const tabRow = rows.find((r) => within(r).queryByText('In a tab'))!;
    expect(within(tabRow).getByTestId('todo-action-dispatch-tab')).toBeTruthy();
    expect(within(row).queryByTestId('todo-action-dispatch-tab')).toBeNull();
    fireEvent.click(row);
    const drawer = await screen.findByTestId('todo-detail-drawer');
    expect(within(drawer).queryByTestId('todo-drawer-dispatch-tab')).toBeNull();
    unmount();
    mockList([mkTodo()]);
    renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
    const row2 = await screen.findByTestId('todo-row');
    expect(within(row2).queryByTestId('todo-action-dispatch-tab')).toBeNull();
  });

  it('clicking the row BODY opens the detail drawer with work packet', async () => {
    renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    const row = await screen.findByTestId('todo-row');
    fireEvent.click(row);
    const drawer = await screen.findByTestId('todo-detail-drawer');
    expect(within(drawer).getByText('do the thing')).toBeTruthy();
  });

  it('Withdraw calls delete and removes the row optimistically', async () => {
    renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    const row = await screen.findByTestId('todo-row');
    fireEvent.click(within(row).getByTestId('todo-action-withdraw'));
    await waitFor(() => expect(todosService.delete).toHaveBeenCalledWith('t1'));
    // optimistic removal → row gone
    await waitFor(() => expect(screen.queryByTestId('todo-row')).toBeNull());
  });

  it('drawer status dropdown → Completed routes through the SANCTIONED mark-handled endpoint (NOT a raw PUT)', async () => {
    renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    fireEvent.click(await screen.findByTestId('todo-row'));
    const drawer = await screen.findByTestId('todo-detail-drawer');
    // dropdown options are derived ZONE labels, not raw status values
    fireEvent.change(within(drawer).getByTestId('todo-status-select-input'), { target: { value: 'Completed' } });
    await waitFor(() => expect(todosService.markHandled).toHaveBeenCalledWith('t1'));
    // GOVERNANCE: must NOT bypass the review invariant via PUT status=handled
    expect(todosService.update).not.toHaveBeenCalled();
  });

  it('drawer status dropdown → Cancelled routes through the SANCTIONED mark-cancelled endpoint', async () => {
    renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    fireEvent.click(await screen.findByTestId('todo-row'));
    const drawer = await screen.findByTestId('todo-detail-drawer');
    fireEvent.change(within(drawer).getByTestId('todo-status-select-input'), { target: { value: 'Cancelled' } });
    await waitFor(() => expect(todosService.markCancelled).toHaveBeenCalledWith('t1'));
    expect(todosService.update).not.toHaveBeenCalled();
  });

  it('an In-Progress todo → To Do routes through retreat (NOT a raw PUT, NOT a no-op)', async () => {
    // In Progress via status='in_discussion' (bind-session path) — the exact case
    // the adversarial review flagged as a silent no-op. Filter must show it, so use
    // 'In Progress' chip. Seeded row carries dispatchedTabLabel too so deriveStatus
    // is unambiguous In Progress regardless of which branch fires.
    mockList([mkTodo({ id: 'ip1', status: 'in_discussion', dispatchedTabLabel: 'Tab A', title: 'In prog one' })]);
    renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    fireEvent.click(screen.getByTestId('todo-chip-In-Progress'));
    fireEvent.click(await screen.findByTestId('todo-row'));
    const drawer = await screen.findByTestId('todo-detail-drawer');
    fireEvent.change(within(drawer).getByTestId('todo-status-select-input'), { target: { value: 'Pending' } });
    await waitFor(() => expect(todosService.retreat).toHaveBeenCalledWith('ip1'));
    expect(todosService.update).not.toHaveBeenCalled();
  });

  it('a terminal (Completed) todo shows a READ-ONLY status badge — no dead dropdown', async () => {
    mockList([mkTodo({ id: 'done1', status: 'handled', title: 'Done one' })]);
    renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    // switch filter to Completed so the terminal row is visible, then open it
    fireEvent.click(screen.getByTestId('todo-chip-Completed'));
    fireEvent.click(await screen.findByTestId('todo-row'));
    const drawer = await screen.findByTestId('todo-detail-drawer');
    expect(within(drawer).getByTestId('todo-status-readonly')).toBeTruthy();
    expect(within(drawer).queryByTestId('todo-status-select-input')).toBeNull();
  });

  it('status chip default Open hides a terminal (completed) todo', async () => {
    mockList([
      mkTodo({ id: 'open1', status: 'pending' }),
      mkTodo({ id: 'done1', status: 'handled', title: 'Done one' }),
    ]);
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    await waitFor(() => expect(screen.getAllByTestId('todo-row').length).toBe(1)); // only the open one
    // switch to All → both visible
    fireEvent.click(screen.getByTestId('todo-chip-All'));
    await waitFor(() => expect(screen.getAllByTestId('todo-row').length).toBe(2));
    // switch to Completed → only the done one
    fireEvent.click(screen.getByTestId('todo-chip-Completed'));
    await waitFor(() => expect(screen.getAllByTestId('todo-row').length).toBe(1));
  });

  it('clicking a column header toggles sort direction (+ shows arrow)', async () => {
    mockList([
      mkTodo({ id: 'a', title: 'Apple', createdAt: RECENT }),
      mkTodo({ id: 'z', title: 'Zebra', createdAt: RECENT }),
    ]);
    // Render inside StrictMode (as main.tsx does) — a nested-setState updater is
    // double-invoked here, which is exactly how the Gate-2 HIGH toggle-no-op bug
    // manifests. Rendering without StrictMode would make this test vacuous.
    renderQ(<StrictMode><ToDoContent onDispatch={() => true} close={() => {}} /></StrictMode>);
    await screen.findByTestId('todo-overlay');
    await waitFor(() => expect(screen.getAllByTestId('todo-row').length).toBe(2));
    const titleTh = screen.getByTestId('todo-th-title');
    fireEvent.click(titleTh); // title asc
    let rows = screen.getAllByTestId('todo-row');
    expect(within(rows[0]).getByText('Apple')).toBeTruthy();
    expect(titleTh.textContent).toContain('▲'); // asc arrow on active header
    fireEvent.click(titleTh); // title desc — the toggle MUST fire (Gate-2 HIGH: nested-setState bug)
    rows = screen.getAllByTestId('todo-row');
    expect(within(rows[0]).getByText('Zebra')).toBeTruthy();
    expect(titleTh.textContent).toContain('▼'); // desc arrow after toggle
  });

  it('changing the time range refetches history with the new window + re-filters', async () => {
    // A todo created 60 days ago: in the 90d window, out of the 7d window.
    const old = new Date(Date.now() - 60 * 24 * 60 * 60 * 1000).toISOString();
    mockList([mkTodo({ id: 'old', title: 'Old todo', createdAt: old, updatedAt: old })]);
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    // default 30d → the 60d-old todo is filtered OUT of the table
    await waitFor(() => expect(screen.queryByTestId('todo-row')).toBeNull());
    // switch to 90d → history refetched with window=90, todo now in range
    fireEvent.click(screen.getByTestId('todo-range-90d'));
    await waitFor(() => expect(todosService.history).toHaveBeenCalledWith(1000, 90));
    await waitFor(() => expect(screen.getAllByTestId('todo-row').length).toBe(1));
    // switch to 7d → filtered out again
    fireEvent.click(screen.getByTestId('todo-range-7d'));
    await waitFor(() => expect(screen.queryByTestId('todo-row')).toBeNull());
  });

  it('Withdraw failure undoes the optimistic removal (row restored via refresh)', async () => {
    mockList([mkTodo({ id: 'keep', title: 'Keep me' })]);
    (todosService.delete as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error('network'));
    renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    const row = await screen.findByTestId('todo-row');
    fireEvent.click(within(row).getByTestId('todo-action-withdraw'));
    // delete rejects → error surfaces + refresh() re-fetches (list still returns the row) → row restored
    expect(await screen.findByTestId('todo-action-error')).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId('todo-row')).toBeTruthy());
  });

  it('shows a truncation hint when a fetch hits the 1000-row cap', async () => {
    const many = Array.from({ length: 1000 }, (_, i) => mkTodo({ id: `t${i}` }));
    mockList(many);
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    expect(await screen.findByTestId('todo-truncated')).toBeTruthy();
  });

  it('does NOT show truncation hint under the cap', async () => {
    mockList([mkTodo()]);
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    await screen.findByTestId('todo-row');
    expect(screen.queryByTestId('todo-truncated')).toBeNull();
  });

  it('renders the sortable column headers; Completed only when a listed ToDo has a date in it', async () => {
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-th-priority');   // headers render once rows arrive
    for (const k of ['priority', 'title', 'source', 'status', 'created', 'updated']) {
      expect(screen.getByTestId(`todo-th-${k}`)).toBeTruthy();
    }
    // under Open every Completed cell would be a dash: the column is left out
    expect(screen.queryByTestId('todo-th-completed')).toBeNull();
  });

  it('shows the Completed column once a listed ToDo was completed', async () => {
    const done = mkTodo({ id: 't2', title: 'Done one', status: 'handled', completedAt: RECENT });
    mockList([mkTodo(), done]);
    mockHistory([done]);
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-th-priority');
    fireEvent.click(screen.getByTestId('todo-chip-All'));
    expect(await screen.findByTestId('todo-th-completed')).toBeTruthy();
  });

  it('KPI row + analytics strip are always rendered', async () => {
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    expect(await screen.findByTestId('todo-kpis')).toBeTruthy();
    expect(screen.getByTestId('todo-analytics')).toBeTruthy();
    expect(screen.getByTestId('todo-weekly')).toBeTruthy();
    expect(screen.getByTestId('todo-sources')).toBeTruthy();
  });

  it('the source is named in the bars, the table and the drawer, never the raw value', async () => {
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    const row = (await screen.findAllByTestId('todo-row'))[0];
    expect(row).toHaveTextContent('Found by Swarm');
    expect(screen.getByTestId('todo-sources')).toHaveTextContent('Found by Swarm');
    fireEvent.click(row);
    expect(await screen.findByTestId('todo-detail-drawer')).toHaveTextContent('Found by Swarm');
    expect(screen.getByTestId('todo-overlay').textContent).not.toContain('ai_detected');
  });

  it('guide banner is present', async () => {
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    expect(screen.getByTestId('todo-guide-banner')).toBeTruthy();
  });

  it('Flow load 4xx is labeled a CLIENT error, NOT a backend outage', async () => {
    (todosService.list as ReturnType<typeof vi.fn>).mockRejectedValue(
      new ApiError({ code: 'VALIDATION_FAILED', message: 'bad limit' }, 400),
    );
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    const err = await screen.findByTestId('todo-load-error');
    expect(err.textContent).toContain('HTTP 400');
    expect(err.textContent).toContain('client error');
    expect(err.textContent).not.toContain('backend may be unavailable');
  });

  it('Flow load true outage (5xx) KEEPS the backend-unavailable message', async () => {
    (todosService.list as ReturnType<typeof vi.fn>).mockRejectedValue(
      new ApiError({ code: 'SERVICE_UNAVAILABLE', message: 'down' }, 503),
    );
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    const err = await screen.findByTestId('todo-load-error');
    expect(err.textContent).toContain('backend may be unavailable');
    expect(err.textContent).not.toContain('client error');
  });

  it('Flow load non-ApiError (unexpected throw) defaults to unavailable', async () => {
    (todosService.list as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('boom'));
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    const err = await screen.findByTestId('todo-load-error');
    expect(err.textContent).toContain('backend may be unavailable');
    expect(err.textContent).not.toContain('client error');
  });

  // Gate-1 F6 safety property: editing a system todo (rich work-packet) must
  // PRESERVE every dispatch key the form doesn't expose. A wholesale-overwrite
  // regression (linkedContext = {next_step} only) fails this — the mutation guard.
  it('editing a work-packet todo preserves files/commits, only changes next_step', async () => {
    const rich = mkTodo({
      id: 't1', sourceType: 'ai_detected',
      linkedContext: JSON.stringify({
        next_step: 'old step', files: ['a.ts', 'b.ts'], commits: ['abc123'],
        design_docs: ['d.md'], sessions: ['s1'], memory_refs: ['m1'],
        blockers: ['x'], acceptance: 'done when green', notes: 'keep me',
      }),
    });
    mockList([rich]);
    (todosService.update as ReturnType<typeof vi.fn>).mockResolvedValue(rich);
    renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    // open detail → edit
    fireEvent.click(await screen.findByTestId('todo-row'));
    fireEvent.click(await screen.findByTestId('todo-drawer-edit'));
    const nsField = await screen.findByTestId('todo-form-nextstep');
    fireEvent.change(nsField, { target: { value: 'new step' } });
    fireEvent.click(screen.getByTestId('todo-form-submit'));

    await waitFor(() => expect(todosService.update).toHaveBeenCalledTimes(1));
    const [, payload] = (todosService.update as ReturnType<typeof vi.fn>).mock.calls[0];
    const merged = JSON.parse(payload.linkedContext);
    // the ONE changed field
    expect(merged.next_step).toBe('new step');
    // ALL other dispatch keys survive (this is the whole point — no context loss)
    expect(merged.files).toEqual(['a.ts', 'b.ts']);
    expect(merged.commits).toEqual(['abc123']);
    expect(merged.design_docs).toEqual(['d.md']);
    expect(merged.sessions).toEqual(['s1']);
    expect(merged.memory_refs).toEqual(['m1']);
    expect(merged.blockers).toEqual(['x']);
    expect(merged.acceptance).toBe('done when green');
    expect(merged.notes).toBe('keep me');
  });

  // Gate-2 MED#2: clearing the SOLE packet field must PERSIST the clear (send "",
  // not undefined — undefined is skipped by toSnakeCase → the clear silently
  // wouldn't stick and the old value would remain).
  it('clearing the only next_step persists an empty packet (not a silent no-op)', async () => {
    const one = mkTodo({ id: 't1', linkedContext: JSON.stringify({ next_step: 'old step' }) });
    mockList([one]);
    (todosService.update as ReturnType<typeof vi.fn>).mockResolvedValue(one);
    renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    fireEvent.click(await screen.findByTestId('todo-row'));
    fireEvent.click(await screen.findByTestId('todo-drawer-edit'));
    fireEvent.change(await screen.findByTestId('todo-form-nextstep'), { target: { value: '' } });
    fireEvent.click(screen.getByTestId('todo-form-submit'));

    await waitFor(() => expect(todosService.update).toHaveBeenCalledTimes(1));
    const [, payload] = (todosService.update as ReturnType<typeof vi.fn>).mock.calls[0];
    // linkedContext MUST be present (empty string), not undefined — else the
    // clear is dropped by toSnakeCase and never persisted.
    expect(payload.linkedContext).toBe('');
  });

  // E2E finding P0: attachments were a "black hole" (name shown, not openable).
  // Clicking one must dispatch `swarm:open-file` with its workspace-relative path
  // (the sanctioned in-app open path; window.open is dead in the Tauri webview).
  it('clicking a detail attachment opens it via swarm:open-file', async () => {
    (todosService.listAttachments as ReturnType<typeof vi.fn>).mockResolvedValue([
      { id: 'att1', todoId: 't1', filename: 'shot.png', relPath: 'Attachments/todos/t1/shot.png', size: 1234, createdAt: RECENT },
    ]);
    const openSpy = vi.fn();
    document.addEventListener('swarm:open-file', openSpy as EventListener);
    try {
      renderQ(<ToDoContent onDispatch={() => false} close={() => {}} />);
      await screen.findByTestId('todo-overlay');
      fireEvent.click(await screen.findByTestId('todo-row'));
      const openBtn = await screen.findByTestId('todo-detail-attachment-open');
      fireEvent.click(openBtn);
      expect(openSpy).toHaveBeenCalledTimes(1);
      const ev = openSpy.mock.calls[0][0] as CustomEvent;
      expect(ev.detail.path).toBe('Attachments/todos/t1/shot.png');
    } finally {
      document.removeEventListener('swarm:open-file', openSpy as EventListener);
    }
  });
});

describe('ToDoOverlay: To Confirm, Confirm and Reopen', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockHistory([]);
    (todosService.listAttachments as ReturnType<typeof vi.fn>).mockResolvedValue([]);
  });

  it('a ToDo in review shows To Confirm with Confirm and Reopen, and no dispatch', async () => {
    const waiting = mkTodo({ reviewState: 'completed' });
    mockList([waiting]);
    (todosService.confirm as ReturnType<typeof vi.fn>).mockResolvedValue(
      mkTodo({ status: 'handled', reviewState: 'confirmed', reviewKind: 'manual' }));
    renderQ(<ToDoContent onDispatch={() => true} onDispatchToTab={() => true} close={() => {}} />);
    const row = await screen.findByTestId('todo-row');
    expect(within(row).queryByText('Completed')).toBeNull();
    expect(within(row).queryByTestId('todo-action-dispatch')).toBeNull();
    expect(within(row).queryByTestId('todo-action-dispatch-tab')).toBeNull();
    fireEvent.click(row);
    expect(await screen.findByTestId('todo-drawer-toconfirm')).toBeTruthy();
    expect(screen.queryByTestId('todo-drawer-dispatch')).toBeNull();
    fireEvent.click(screen.getByTestId('todo-drawer-confirm'));
    await waitFor(() => expect(todosService.confirm).toHaveBeenCalledWith('t1'));
    expect(todosService.markHandled).not.toHaveBeenCalled();
  });

  it('Reopen on a ToDo in review calls the reopen endpoint', async () => {
    mockList([mkTodo({ reviewState: 'completed' })]);
    (todosService.reopen as ReturnType<typeof vi.fn>).mockResolvedValue(mkTodo());
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    fireEvent.click(await screen.findByTestId('todo-row'));
    fireEvent.click(await screen.findByTestId('todo-drawer-reopen'));
    await waitFor(() => expect(todosService.reopen).toHaveBeenCalledWith('t1'));
    // the drawer now shows the reopened ToDo: open work again
    expect(await screen.findByTestId('todo-drawer-dispatch')).toBeTruthy();
  });

  it('a ToDo Swarm closed on a fact says which fact, when, and can be reopened', async () => {
    const closed = mkTodo({
      status: 'handled', reviewState: 'confirmed', reviewKind: 'auto',
      closedBy: { by: 'swarm', condition: { kind: 'swarm_out_run', ref: 'so_0123456789ab', states: ['accepted'], then: 'done' },
                  observed: 'accepted', source: 'swarm_out_run', then: 'done', checkedAt: RECENT },
    });
    mockList([]);
    mockHistory([closed]);
    (todosService.reopen as ReturnType<typeof vi.fn>).mockResolvedValue(mkTodo());
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    fireEvent.click(screen.getByTestId('todo-chip-All'));
    fireEvent.click(await screen.findByTestId('todo-row'));
    const fact = await screen.findByTestId('todo-drawer-closedby');
    expect(fact.textContent).toContain('so_0123456789ab');
    expect(fact.textContent).toContain('accepted');
    fireEvent.click(screen.getByTestId('todo-drawer-reopen'));
    await waitFor(() => expect(todosService.reopen).toHaveBeenCalledWith('t1'));
  });

  it('an open ToDo with a condition says what closes it', async () => {
    mockList([mkTodo({ doneWhen: { kind: 'date', at: '2026-12-20', then: 'expire' } })]);
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    fireEvent.click(await screen.findByTestId('todo-row'));
    expect((await screen.findByTestId('todo-drawer-doneWhen')).textContent).toContain('2026-12-20');
  });
});
