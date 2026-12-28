/** viewHarness — a view of the Brain page mounted alone, with the frame a file opens in and a
 *  stand-in for the viewer (it only says which file it shows). `swarm:open-file` is counted: a
 *  page never fires it. */
import { act, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi, expect, type Mock } from 'vitest';
import { useState, type ReactElement, type ReactNode } from 'react';
import { PageCanvasFrame } from '../../PageCanvas';
import { pageFiles } from '../../pageFiles';
import { BrainPageContext, makeDrafts } from '../brainPageApi';
import { answer, type Served } from './viewFixtures';

export function serve(get: Mock, data: Served): void {
  get.mockReset().mockImplementation((url: string) => {
    // the client adds /api itself: a path that carries it answers 404 in the app
    if (url.startsWith('/api')) throw new Error(`doubled /api: ${url}`);
    const a = answer(data, url);
    return a === undefined ? Promise.reject(new Error(`no answer for ${url}`)) : a instanceof Error ? Promise.reject(a) : Promise.resolve({ data: a });
  });
}
/** Another answer for the URLs `match` is about; the others as before. */
export function serveInstead(get: Mock, match: RegExp, reply: (url: string) => Promise<unknown>): void {
  const before = get.getMockImplementation()!;
  get.mockImplementation((url: string, ...rest: unknown[]) => (match.test(url) ? reply(url) : before(url, ...rest)));
}
export const asked = (get: Mock, part: string) => get.mock.calls.filter((c) => String(c[0]).includes(part)).length;

/** What BrainPage gives its views, as far as an entry needs it. */
function Page({ children, toChat }: { children: ReactNode; toChat: (prompt: string, send: boolean) => boolean }) {
  const [gone, setGone] = useState<ReadonlySet<string>>(new Set());
  const [drafts] = useState(makeDrafts);
  return <BrainPageContext.Provider value={{ go: () => undefined, toChat, drafts, gone, withdrawn: (a) => setGone((g) => new Set([...g, a])) }}>{children}</BrainPageContext.Provider>;
}

export function mount(view: ReactElement, toChat: (prompt: string, send: boolean) => boolean = () => false) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const fired = vi.fn();
  document.addEventListener('swarm:open-file', fired);
  const r = render(<QueryClientProvider client={qc}><PageCanvasFrame place="brain"><Page toChat={toChat}>{view}</Page></PageCanvasFrame></QueryClientProvider>);
  return { qc, ...r, done: () => { document.removeEventListener('swarm:open-file', fired); expect(fired).not.toHaveBeenCalled(); r.unmount(); act(() => pageFiles.reset()); } };
}
/** What is read in it: an icon's name is part of `textContent`, and of nothing a person reads. */
export function said(el: Element): string {
  const copy = el.cloneNode(true) as Element;
  copy.querySelectorAll('.material-symbols-outlined').forEach((i) => i.remove());
  return copy.textContent ?? '';
}
export const beside = () => pageFiles.of('brain').file?.path ?? null;
export const click = (id: string, at = 0) => act(() => { screen.getAllByTestId(id)[at].click(); });
