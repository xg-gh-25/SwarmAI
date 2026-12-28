/** Shared test harness for Quality: a render with a fresh query client plus the page's two
 *  contexts, and the routed fake of services/api (./fakeApi). */
import { vi } from 'vitest';
import { render } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { EvalActionsContext, GoContext } from '../ui';

export { routes, calls, failNext, reset } from './fakeApi';

export function show(ui: ReactNode, actions = { askSwarm: vi.fn(), openSession: vi.fn() }, go = vi.fn()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = render(
    <QueryClientProvider client={client}>
      <EvalActionsContext.Provider value={actions}>
        <GoContext.Provider value={go}>{ui}</GoContext.Provider>
      </EvalActionsContext.Provider>
    </QueryClientProvider>,
  );
  return { ...r, actions, go, client };
}

export const check = (id: string, passed: boolean, extra: Record<string, unknown> = {}) => ({ id, passed, cases: [], ...extra });
