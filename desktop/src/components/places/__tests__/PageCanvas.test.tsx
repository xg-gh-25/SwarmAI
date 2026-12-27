/**
 * A file beside its page (../PageCanvas, ../pageFiles; docs/design/2026-12-27-places.md): the
 * page never goes away for it, and unsaved edits are never lost by opening something else or
 * by leaving the page. The viewer is a stand-in: what it shows and asks has its own tests.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useEffect, useMemo, useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PageCanvasFrame, PageFileViewers, usePageCanvas, usePageFileOrder } from '../PageCanvas';
import { pageFiles, type PageFile } from '../pageFiles';

const t = (k: string) => k;
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t }) }));
const get = vi.hoisted(() => vi.fn());
vi.mock('../../../services/api', () => ({ default: { get }, isApiError: (e: unknown) => !!(e as { statusCode?: number })?.statusCode }));

let mounts = 0;
vi.mock('../../file-viewer/FileViewer', () => ({
  default: function Viewer({ initialFile, closeRequest, onClose, onDirtyChange }: {
    initialFile: { filePath: string }; closeRequest: number; onClose: () => void; onDirtyChange: (d: boolean) => void;
  }) {
    const [text, setText] = useState('');
    useEffect(() => { mounts += 1; }, []);
    useEffect(() => { setText(''); }, [initialFile]);
    return (
      <div data-testid="viewer" data-path={initialFile.filePath} data-asked={closeRequest}>
        <input data-testid="edit" value={text} onChange={(e) => { setText(e.target.value); onDirtyChange(e.target.value !== ''); }} />
        <button data-testid="let-go" onClick={() => { onDirtyChange(false); onClose(); }} />
      </div>
    );
  },
}));

const A: PageFile = { path: 'Knowledge/a.md', title: 'A', parts: [{ path: 'Knowledge/a.md', label: 'a' }, { path: 'Knowledge/a2.md', label: 'a2' }] };
const B: PageFile = { path: 'Knowledge/b.md', title: 'B' };

let pageMounts = 0;
function Page({ files = [A, B] }: { files?: PageFile[] }) {
  const { file, open } = usePageCanvas();
  useEffect(() => { pageMounts += 1; }, []);
  usePageFileOrder(useMemo(() => files, [files]));
  return <>{files.map((f) => <button key={f.path} data-testid={`row-${f.title}`} aria-pressed={file?.path === f.path} onClick={() => open(f)}>{f.title}</button>)}<input data-testid="search" /></>;
}
function App({ shown = true }: { shown?: boolean }) {
  return <><PageFileViewers shown={shown ? 'outputs' : null} />{shown && <PageCanvasFrame place="outputs"><Page /></PageCanvasFrame>}</>;
}
const click = (id: string) => fireEvent.click(screen.getByTestId(id));
const path = () => screen.queryByTestId('viewer')?.dataset.path;
const inFrame = () => screen.queryByTestId('page-file')?.contains(screen.queryByTestId('viewer')) ?? false;

beforeEach(() => { mounts = 0; pageMounts = 0; get.mockReset(); });
afterEach(() => { cleanup(); act(() => pageFiles.reset()); });

describe('a file beside its page', () => {
  it('opens beside the page, which stays as it was; the same row closes it', async () => {
    render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    expect(inFrame()).toBe(true);
    expect(pageMounts).toBe(1);
    expect(screen.getByTestId('row-A').getAttribute('aria-pressed')).toBe('true');
    click('row-B');
    expect(path()).toBe(B.path);
    click('row-B');
    expect(screen.queryByTestId('viewer')).toBeNull();
    expect(pageMounts).toBe(1);
  });

  it('arrows walk the list, not while typing', async () => {
    render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    fireEvent.keyDown(screen.getByTestId('search'), { key: 'ArrowDown' });
    expect(path()).toBe(A.path);
    fireEvent.change(screen.getByTestId('page-file-parts'), { target: { value: 'Knowledge/a2.md' } });
    expect(path()).toBe('Knowledge/a2.md');
    fireEvent.keyDown(screen.getByTestId('row-A'), { key: 'ArrowDown' });
    expect(path()).toBe(B.path);
    fireEvent.keyDown(screen.getByTestId('row-A'), { key: 'ArrowDown' });
    expect(path()).toBe(B.path);
  });

  it('Escape closes the file and leaves the page', async () => {
    render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(screen.queryByTestId('viewer')).toBeNull();
    expect(screen.getByTestId('row-A')).toBeTruthy();
  });

  it('unsaved edits: another file waits for the editor\'s own question', async () => {
    render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    fireEvent.change(screen.getByTestId('edit'), { target: { value: 'mine' } });
    click('row-B');
    expect(path()).toBe(A.path);
    expect((screen.getByTestId('edit') as HTMLInputElement).value).toBe('mine');
    expect(screen.getByTestId('viewer').dataset.asked).toBe('1');
    click('let-go');
    expect(path()).toBe(B.path);
    fireEvent.change(screen.getByTestId('edit'), { target: { value: 'more' } });
    click('page-file-close');
    expect(path()).toBe(B.path);
    click('let-go');
    expect(screen.queryByTestId('viewer')).toBeNull();
  });

  it('the page left and opened again: the same viewer, with what was being written', async () => {
    const { rerender } = render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    fireEvent.change(screen.getByTestId('edit'), { target: { value: 'half' } });
    rerender(<App shown={false} />);
    expect(screen.queryByTestId('row-A')).toBeNull();
    rerender(<App />);
    expect(inFrame()).toBe(true);
    expect((screen.getByTestId('edit') as HTMLInputElement).value).toBe('half');
    expect(mounts).toBe(1);
  });

  it('folded away it is still open; its row brings it back', async () => {
    render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    click('page-file-fold');
    expect(pageFiles.of('outputs').side).toBe('folded');
    click('row-A');
    expect(pageFiles.of('outputs').side).toBe('split');
    expect(path()).toBe(A.path);
  });

  it('a link clicked inside the page opens here, and the chat behind it is left alone', async () => {
    const seen: Array<Record<string, unknown>> = [];
    const chat = (e: Event) => { seen.push({ ...(e as CustomEvent).detail }); };
    document.addEventListener('swarm:open-file', chat);
    get.mockImplementation((_u: string, { params }: { params: { path: string } }) => Promise.resolve({ data: { resolved_path: `Knowledge/${params.path}` } }));
    const fire = (detail: Record<string, unknown>) => act(async () => { document.dispatchEvent(new CustomEvent('swarm:open-file', { detail })); });
    render(<App />);
    await fire({ path: 'b.md' });
    expect(path()).toBe('Knowledge/b.md');
    // a chat's own opens and the agent's go to that chat
    for (const d of [{ tabId: 't1' }, { auto: true }, { by: 'agent', cmdId: 'c' }]) await fire({ path: 'x.md', ...d });
    expect(path()).toBe('Knowledge/b.md');
    expect(seen.map((d) => !!d.page)).toEqual([true, false, false, false]);
    document.removeEventListener('swarm:open-file', chat);
  });

  it('two links clicked in a row: the last one is shown, whichever is found first', async () => {
    const answer: Record<string, (v: unknown) => void> = {};
    get.mockImplementation((_u: string, { params }: { params: { path: string } }) => new Promise((r) => { answer[params.path] = () => r({ data: { resolved_path: params.path } }); }));
    render(<App />);
    act(() => { for (const path of ['one.md', 'two.md']) document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path } })); });
    await act(async () => { answer['two.md'](0); });
    await act(async () => { answer['one.md'](0); });
    expect(path()).toBe('two.md');
  });
});
