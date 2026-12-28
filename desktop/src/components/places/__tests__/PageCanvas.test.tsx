/**
 * A file beside its page (../PageCanvas, ../pageFiles; docs/design/2026-12-27-places.md): the
 * page never goes away for it, and unsaved edits are never lost by opening something else or
 * by leaving the page. The viewer is a stand-in: what it shows and asks has its own tests.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useContext, useEffect, useMemo, useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CanvasShown } from '../../file-viewer/CanvasBeside';
import { PlacePage } from '../kit';
import { PageCanvasFrame, PageFileViewers, usePageCanvas, usePageFileOrder } from '../PageCanvas';
import { pageFiles, sameOutput, type PageFile } from '../pageFiles';

const t = (k: string) => k;
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t }) }));
const get = vi.hoisted(() => vi.fn());
vi.mock('../../../services/api', () => ({ default: { get }, isApiError: (e: unknown) => !!(e as { statusCode?: number })?.statusCode }));

let mounts = 0;
vi.mock('../../file-viewer/FileViewer', () => ({
  default: function Viewer({ initialFile, noChat, onClose, onDirtyChange, onEscape }: {
    initialFile: { filePath: string; baseRef?: string }; noChat?: boolean; onClose: () => void; onDirtyChange: (d: boolean) => void; onEscape: () => boolean;
  }) {
    const onScreen = useContext(CanvasShown);
    if (initialFile.filePath === 'broken.md') throw new Error('a renderer that throws');
    const [text, setText] = useState('');
    useEffect(() => { mounts += 1; }, []);
    useEffect(() => { setText(''); }, [initialFile]);
    return (
      <div data-testid="viewer" data-path={initialFile.filePath} data-chat={!noChat} data-base={initialFile.baseRef} data-shown={onScreen}
        onKeyDown={(e) => { if (e.key === 'Escape' && onEscape()) e.preventDefault(); }}>
        <input data-testid="edit" value={text} onChange={(e) => { setText(e.target.value); onDirtyChange(e.target.value !== ''); }} />
        <button data-testid="let-go" onClick={() => { onDirtyChange(false); onClose(); }} />
        <button data-testid="save" onClick={() => onDirtyChange(false)} />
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
  return <>{files.map((f) => <button key={f.path} data-testid={`row-${f.title}`} aria-pressed={sameOutput(file, f)} onClick={() => open(f)}>{f.title}</button>)}<input data-testid="search" /></>;
}
function App({ shown = true }: { shown?: boolean }) {
  return <><PageFileViewers shown={shown ? 'outputs' : null} />{shown && <PageCanvasFrame place="outputs"><PlacePage testid="page"><Page /></PlacePage></PageCanvasFrame>}</>;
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

  it('another file of the same output is still that output: its row stays lit and closes it', async () => {
    render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    fireEvent.change(screen.getByTestId('page-file-parts'), { target: { value: 'Knowledge/a2.md' } });
    expect(screen.getByTestId('row-A').getAttribute('aria-pressed')).toBe('true');
    click('row-A');
    expect(screen.queryByTestId('viewer')).toBeNull();
  });

  it('Escape: full width first, then the file, then nothing here', async () => {
    render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    click('page-file-full');
    act(() => { expect(pageFiles.escape('outputs')).toBe(true); });
    expect(pageFiles.of('outputs').side).toBe('split');
    act(() => { expect(pageFiles.escape('outputs')).toBe(true); });
    expect(screen.queryByTestId('viewer')).toBeNull();
    expect(pageFiles.escape('outputs')).toBe(false);
  });

  const typeIn = (value: string) => fireEvent.change(screen.getByTestId('edit'), { target: { value } });

  it('Escape in the editor keeps that order, and asks about unsaved edits here', async () => {
    render(<App />);
    click('row-A');
    fireEvent.change(await screen.findByTestId('edit'), { target: { value: 'x' } });
    click('page-file-full');
    const esc = () => fireEvent.keyDown(screen.getByTestId('edit'), { key: 'Escape' });
    esc();
    expect(pageFiles.of('outputs').side).toBe('split');
    esc();
    expect(screen.getByTestId('page-file-unsaved')).toBeTruthy();
    expect(path()).toBe(A.path);
  });

  it('beside the page by the Canvas\'s own rules: grip, full row with the page as a strip, folded', async () => {
    render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    const row = document.querySelector('.page-row')!;
    fireEvent.doubleClick(screen.getByTestId('panel-resize-handle'));
    expect(row.hasAttribute('data-canvas-full')).toBe(true);
    // a click on its header puts the focus inside it, so Escape there leaves the full row
    expect(screen.getByTestId('file-viewer-panel').contains(screen.getByTestId('page-file-head').closest('[tabindex]'))).toBe(true);
    expect(screen.getByTestId('canvas-left-strip').textContent).toContain('ui.navTable.outputs');
    click('canvas-left-strip');
    expect(row.hasAttribute('data-canvas-full')).toBe(false);
    expect(pageMounts).toBe(1);
  });

  it('what takes keys knows when it is not seen: folded, or its page left', async () => {
    const { rerender } = render(<App />);
    click('row-A');
    fireEvent.change(await screen.findByTestId('edit'), { target: { value: 'x' } });
    const read = () => screen.getByTestId('viewer').dataset.shown;
    expect(read()).toBe('true');
    click('page-file-fold');
    expect(pageFiles.of('outputs').side).toBe('folded');
    expect(read()).toBe('false');
    click('page-file-rail');
    expect(read()).toBe('true');
    const view = screen.getByTestId('viewer');
    rerender(<App shown={false} />);
    expect(view.dataset.shown).toBe('false');
  });

  it('unsaved edits: another file waits until they are given up', async () => {
    render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    typeIn('mine');
    click('row-B');
    expect(path()).toBe(A.path);
    expect((screen.getByTestId('edit') as HTMLInputElement).value).toBe('mine');
    click('page-file-keep');
    expect(screen.queryByTestId('page-file-unsaved')).toBeNull();
    // what was not wanted then does not come back later
    click('save');
    click('page-file-close');
    expect(screen.queryByTestId('viewer')).toBeNull();
    click('row-A');
    await screen.findByTestId('viewer');
    typeIn('again');
    click('row-B');
    click('page-file-discard');
    expect(path()).toBe(B.path);
    typeIn('more');
    click('page-file-close');
    expect(path()).toBe(B.path);
    click('page-file-discard');
    expect(screen.queryByTestId('viewer')).toBeNull();
  });

  it('unsaved edits saved while it asks: what was asked for goes ahead', async () => {
    render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    typeIn('mine');
    click('row-B');
    click('save');
    expect(path()).toBe(B.path);
  });

  it('left while it asks: the question goes, the edits stay', async () => {
    const { rerender } = render(<App />);
    click('row-A');
    await screen.findByTestId('viewer');
    typeIn('mine');
    click('row-B');
    rerender(<App shown={false} />);
    rerender(<App />);
    expect(screen.queryByTestId('page-file-unsaved')).toBeNull();
    expect((screen.getByTestId('edit') as HTMLInputElement).value).toBe('mine');
  });

  it('a file whose view throws leaves the page, and the next file, working', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    render(<App />);
    act(() => pageFiles.open('outputs', { path: 'broken.md' }));
    await act(async () => undefined);
    expect(screen.queryByTestId('viewer')).toBeNull();
    click('row-B');
    expect((await screen.findByTestId('viewer')).dataset.path).toBe(B.path);
  });

  it('nothing in it writes to a chat', async () => {
    render(<App />);
    click('row-A');
    expect((await screen.findByTestId('viewer')).dataset.chat).toBe('false');
  });

  it('closing it brings back the scroll the page had', async () => {
    render(<App />);
    const scroller = screen.getByTestId('page').querySelector('.pl-work')!;
    scroller.scrollTop = 400;
    fireEvent.scroll(scroller);
    click('row-A');
    await screen.findByTestId('viewer');
    scroller.scrollTop = 20;
    fireEvent.scroll(scroller);
    click('row-A');
    expect(scroller.scrollTop).toBe(400);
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
    // the arrows scroll the page then: nothing is opened by them
    fireEvent.keyDown(screen.getByTestId('row-A'), { key: 'ArrowDown' });
    expect(pageFiles.of('outputs')).toMatchObject({ side: 'folded', file: { path: A.path } });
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

  it('a link answered after a row was chosen, or after the page was left, opens nothing', async () => {
    let answer: () => void = () => undefined;
    get.mockImplementation(() => new Promise((r) => { answer = () => r({ data: { resolved_path: 'late.md' } }); }));
    const link = () => act(() => { document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path: 'late.md' } })); });
    const { rerender } = render(<App />);
    link();
    click('row-B');
    await act(async () => answer());
    expect(path()).toBe(B.path);
    link();
    rerender(<App shown={false} />);
    await act(async () => answer());
    expect(pageFiles.of('outputs').file?.path).toBe(B.path);
  });

  it('a link keeps what it says about the file, and what the page knew of it', async () => {
    get.mockResolvedValue({ data: { resolved_path: A.path } });
    render(<App />);
    click('row-A');
    await act(async () => { document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path: 'a.md', baseRef: 'abc^' } })); });
    expect((await screen.findByTestId('viewer')).dataset.base).toBe('abc^');
    expect(screen.getByTestId('page-file-parts')).toBeTruthy();
  });
});
