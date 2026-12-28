/** The Needs You page as the app draws it: the real strings, the frame a file opens in, and the
 *  answers of ./backend. */
import { act, render } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';
import i18n from '../../../../i18n';
import { PageCanvasFrame, PageFileViewers } from '../../PageCanvas';
import { pageFiles } from '../../pageFiles';
import { decidedLog } from '../deciding';
import { todoDrafts } from '../drafts';
import { NeedsPage, type NeedsPageProps } from '../NeedsPage';
import { calls, queue, routes } from './backend';

export async function start(): Promise<void> {
  await i18n.changeLanguage('en');
  for (const k of Object.keys(routes)) delete routes[k];
  calls.length = 0;
  Object.assign(routes, {
    'GET /attention': queue(), 'GET /todos': [], 'GET /todos/history': { todos: [], count: 0 },
    'GET /bots/attention-count': { bots: [] }, 'GET /pipelines/analytics': { by_project: {} },
  });
}
/** Its text without the icons' names, which are text too. */
export const words = (el: Element): string => {
  const copy = el.cloneNode(true) as Element;
  copy.querySelectorAll('.material-symbols-outlined').forEach((x) => x.remove());
  return copy.textContent ?? '';
};
export function end(): void {
  act(() => { pageFiles.reset(); decidedLog.reset(); todoDrafts.reset(); });
}

/** What the page is given; `view` draws it again with others. */
export function open(over: Partial<NeedsPageProps> = {}, qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  const props = { at: 'needs-you' as const, close: vi.fn(), dispatchPrompt: vi.fn(() => true), dispatchTodo: vi.fn(() => false), dispatchTodoToTab: vi.fn(() => true),
    resumeSession: vi.fn(() => true), openBots: vi.fn(), ...over };
  const ui = (p: Partial<NeedsPageProps> = {}) => (
    <QueryClientProvider client={qc}><PageFileViewers shown="needs-you" /><PageCanvasFrame place="needs-you"><NeedsPage {...props} {...p} /></PageCanvasFrame></QueryClientProvider>
  );
  const drawn = render(ui());
  return { ...props, qc, ...drawn, view: (p: Partial<NeedsPageProps>) => drawn.rerender(ui(p)) };
}
