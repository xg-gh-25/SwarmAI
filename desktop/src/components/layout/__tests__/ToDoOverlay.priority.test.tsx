import type React from 'react';
/**
 * The New ToDo form needs a priority (design 2026-12-24-todo-admission-and-close-judge §3.1,
 * §9 row 1): without one it shows an error and creates nothing; with one it creates the
 * person's own ToDo (owner person). A ToDo Swarm closed on the close judge's verdict shows
 * the judge's evidence in its drawer.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, waitFor, render } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToDoContent } from '../ToDoOverlay';
import { todosService, toCamelCase } from '../../../services/todos';
import type { ToDo } from '../../../types/todo';

vi.mock('../../../services/todos', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../../services/todos')>();
  return {
    ...real,
    todosService: {
      list: vi.fn(), history: vi.fn(), create: vi.fn(), update: vi.fn(), delete: vi.fn(),
      dispatch: vi.fn(), retreat: vi.fn(), markHandled: vi.fn(), markCancelled: vi.fn(),
      confirm: vi.fn(), reopen: vi.fn(), listAttachments: vi.fn(), uploadAttachment: vi.fn(),
      deleteAttachment: vi.fn(),
    },
  };
});

const renderQ = (ui: React.ReactElement) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);

const RECENT = new Date().toISOString();

function mkTodo(over: Partial<ToDo> = {}): ToDo {
  return {
    id: 't1', workspaceId: 'swarmws', title: 'Seeded todo', description: null, source: null,
    sourceType: 'chat', status: 'pending', priority: 'high', dueDate: null,
    linkedContext: JSON.stringify({ next_step: 'do the thing' }), taskId: null, reviewState: null,
    reviewKind: null, dispatchedSessionId: null, dispatchedTabLabel: null, dispatchedAt: null,
    completedAt: null, reviewedAt: null, sourceRef: null, doneWhen: null, closedBy: null,
    closedByJudge: null, owner: 'person', createdAt: RECENT, updatedAt: RECENT, ...over,
  };
}

describe('New ToDo priority', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (todosService.list as ReturnType<typeof vi.fn>).mockResolvedValue([mkTodo()]);
    (todosService.history as ReturnType<typeof vi.fn>).mockResolvedValue({ todos: [], count: 0 });
    (todosService.create as ReturnType<typeof vi.fn>).mockResolvedValue(mkTodo({ id: 'new' }));
    (todosService.listAttachments as ReturnType<typeof vi.fn>).mockResolvedValue([]);
  });

  it('the New ToDo form needs a priority', async () => {
    renderQ(<ToDoContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('todo-overlay');
    fireEvent.click(screen.getByTestId('todo-new-btn'));
    fireEvent.change(await screen.findByTestId('todo-form-title'), { target: { value: 'Book the venue' } });
    expect(screen.queryByTestId('todo-form-pri-none')).toBeNull();      // none is no choice
    fireEvent.click(screen.getByTestId('todo-form-submit'));
    expect(await screen.findByTestId('todo-form-err')).toBeTruthy();
    expect(todosService.create).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('todo-form-pri-low'));
    fireEvent.click(screen.getByTestId('todo-form-submit'));
    await waitFor(() => expect(todosService.create).toHaveBeenCalledTimes(1));
    const arg = (todosService.create as ReturnType<typeof vi.fn>).mock.calls[0][0];
    expect(arg.priority).toBe('low');
    expect(arg.owner).toBe('person');
    expect(arg.sourceType).toBe('manual');
  });

  it('reads the judge record and the owner from the API', () => {
    const t = toCamelCase({
      id: 'x', workspace_id: 'swarmws', title: 't', source_type: 'chat', status: 'handled',
      priority: 'low', owner: 'swarm', created_at: RECENT, updated_at: RECENT,
      closed_by: { by: 'close_judge', verdict: 'close', evidence: ['commit:abc@/r'], judge_session: 's1', at: RECENT },
    });
    expect(t.owner).toBe('swarm');
    expect(t.closedByJudge).toEqual({ verdict: 'close', evidence: ['commit:abc@/r'], judgeSession: 's1', at: RECENT });
    expect(t.closedBy).toBeNull();
  });
});
