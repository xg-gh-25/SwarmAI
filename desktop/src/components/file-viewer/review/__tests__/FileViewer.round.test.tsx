/**
 * After a round in the Canvas (docs/design/2026-12-27-canvas-review-in-place.md §4, §6): the
 * versions of the shown file, what the turn changed drawn on the preview, one change taken
 * back, what became of each comment.
 *
 * Methodology: the REAL FileViewer, editor, preview, tray and comment store over a small
 * in-memory backend with the contract of routers/canvas_review and PUT /workspace/file. A turn
 * is the `turnRunning` prop going up and down while the test writes the disk, as an agent does.
 *
 * Questions: does a save carry the chat's session; what does the menu say of each version; can
 * a restore be undone, and is it refused when the file changed; is a changed block marked and
 * an unchanged one not; does taking one back write only its lines; what is asked while a turn
 * streams (nothing); does "Again" put a comment back once; when does the round end; does
 * Escape close what is open in the file's place first, and where is the focus then?
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act, cleanup, within, waitFor } from '@testing-library/react';
import FileViewer from '../../FileViewer';
import { CanvasChat } from '../../canvasChat';
import api from '../../../../services/api';
import { loadCanvasComments, resetCanvasComments, type CanvasComment } from '../../../../services/canvasComments';
import { resetCanvasVersions, type FileVersion } from '../../../../services/canvasVersions';
import { resetOutcomes } from '../outcomes';
import { ToastContext } from '../../../../contexts/ToastContext';
import { useEscape } from '../../../../hooks/useLayer';
import type { ReactNode } from 'react';

vi.mock('../../../../services/api', () => ({ default: { get: vi.fn(), put: vi.fn(), post: vi.fn(), delete: vi.fn() } }));
vi.mock('../../../../services/tauri', async (real) => ({ ...await real<object>(), getApiBaseUrl: () => 'http://localhost:18321' }));

const SID = 's1';
const rev = (s: string) => `rev(${s})`;
let disk: Record<string, string>;
let versions: Record<string, (FileVersion & { text: string })[]>;
let comments: CanvasComment[];
let restorable: boolean;
let readonly: boolean;
let asked: string[];
let clock: number;

const at = () => new Date(Date.UTC(2026, 11, 27, 10, 0, clock++)).toISOString();
/** What the backend's version store does with the file as it is now. */
function keep(path: string, by: FileVersion['by'], why: FileVersion['why']) {
  const list = versions[path] ??= [];
  if (list[0]?.text === disk[path]) return;
  const n = (list[0]?.n ?? 0) + 1;
  list.unshift({ id: `${path}#${n}`, n, by, why, at: at(), size: 1, revision: rev(disk[path]), current: true, text: disk[path] });
}
const refuse = (statusCode: number, detail = 'x') => Object.assign(new Error(detail), { statusCode, detail });
const find = (url: string) => Object.values(versions).flat().find((v) => url.includes(encodeURIComponent(v.id)))!;

beforeEach(() => {
  localStorage.clear(); sessionStorage.clear(); resetCanvasComments(); resetCanvasVersions(); resetOutcomes();
  disk = {}; versions = {}; comments = []; restorable = true; readonly = false; asked = []; clock = 0;
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
  vi.mocked(api.get).mockImplementation((async (url: string, config?: { params?: { path?: string } }) => {
    asked.push(`GET ${url}`);
    const path = config?.params?.path ?? '';
    if (url === '/workspace/file') return { data: { content: disk[path], revision: rev(disk[path]), encoding: 'utf-8', size: 1, readonly } };
    if (url === '/workspace/file/committed') return { data: { content: disk[path] } };
    if (url.endsWith('/versions')) return { data: { versions: structuredClone(versions[path] ?? []), revision: rev(disk[path]), restorable } };
    if (url.endsWith('/content')) return { data: { content: find(url).text } };
    if (url.endsWith('/comments')) return { data: { comments: structuredClone(comments), root: '/ws' } };
    return { data: {} };
  }) as never);
  vi.mocked(api.put).mockClear().mockImplementation((async (_u: string, body: { content: string; expected_revision: string }, config: { params: { path: string; session_id?: string } }) => {
    asked.push('PUT');
    const { path, session_id: sid } = config.params;
    if (body.expected_revision !== rev(disk[path])) throw refuse(409, 'changed_on_disk');
    disk[path] = body.content;
    if (sid === SID) keep(path, 'person', { kind: 'edit' });
    return { data: { revision: rev(disk[path]) } };
  }) as never);
  vi.mocked(api.post).mockImplementation((async (url: string, body: { expected_revision?: string; comment?: CanvasComment }) => {
    asked.push(`POST ${url}`);
    if (url.endsWith('/restore')) {
      const v = find(url);
      const [path] = v.id.split('#');
      if (body.expected_revision !== rev(disk[path])) throw refuse(409);
      disk[path] = v.text;
      versions[path][0].current = false;
      const n = versions[path][0].n + 1;
      versions[path].unshift({ ...v, id: `${path}#${n}`, n, by: 'person', why: { kind: 'restore', n: v.n }, at: at(), current: true });
      return { data: {} };
    }
    if (url.endsWith('/clear')) { comments = comments.filter((c) => !c.settled_at); return { data: { comments } }; }
    if (body.comment) comments = [...comments.filter((c) => c.id !== body.comment!.id), { ...body.comment, state: 'pending', created_at: at() }];
    return { data: {} };
  }) as never);
  vi.mocked(api.delete).mockImplementation((async (url: string) => { comments = comments.filter((c) => !url.endsWith(c.id)); return { data: {} }; }) as never);
});
afterEach(() => { cleanup(); resetCanvasComments(); vi.unstubAllGlobals(); });

const settle = (ms = 0) => act(async () => { await new Promise((r) => { setTimeout(r, ms); }); });
const ui = (path: string, turnRunning = false, sessionId: string | null = SID, extra = {}) => (
  <CanvasChat.Provider value={{ sessionId, tabId: 't1' }}>
    <FileViewer initialFile={{ filePath: path, fileName: path.split('/').pop()! }} onClose={vi.fn()} variant="panel" turnRunning={turnRunning} tabScopeKey="t1" {...extra} />
  </CanvasChat.Provider>
);
const DOC = '# Notes\n\nFirst paragraph is long.\n\n- one\n- two\n\nLast paragraph stays.\n';
const NEXT = '# Notes\n\nFirst paragraph is short.\n\n- one\n- 2\n\nLast paragraph stays.\n';

/** The file open, then a turn in which the agent writes it. */
async function afterTurn(path = 'a.md', before = DOC, next = NEXT, done?: () => void) {
  disk[path] = before;
  keep(path, 'swarm', { kind: 'created' });
  const r = render(ui(path));
  await screen.findByTestId('versions');
  await settle();
  r.rerender(ui(path, true));
  await settle();
  disk[path] = next;
  versions[path][0].current = false;
  keep(path, 'swarm', { kind: 'turn' });
  done?.();
  asked = [];
  r.rerender(ui(path));
  await act(() => loadCanvasComments(SID));                  // the panel does this when the turn ends
  await settle(60);
  return r;
}
const preview = () => screen.getByTestId('markdown-preview-box');
const changesButton = () => screen.getByTestId('editor-view-changes');
const rows = () => screen.getAllByTestId('version-row').map((x) => x.textContent!.replace(x.querySelector('time')!.textContent!, ''));
const openMenu = () => fireEvent.click(screen.getByTestId('versions'));
async function choose(n: number) {
  openMenu();
  fireEvent.click(screen.getAllByTestId('version-row').find((x) => x.textContent!.startsWith(`v${n}`))!);
  await settle();
}

describe('versions', () => {
  it('a save in a chat\'s Canvas says whose chat it is, and is the person\'s version', async () => {
    disk['a.txt'] = 'one';
    keep('a.txt', 'swarm', { kind: 'created' });
    render(ui('a.txt'));
    fireEvent.change(await screen.findByTestId('file-editor-textarea'), { target: { value: 'two' } });
    fireEvent.click(screen.getByTestId('file-editor-save'));
    await waitFor(() => expect(screen.getByTestId('versions').textContent).toContain('v2'));
    expect(vi.mocked(api.put).mock.calls[0][2]).toEqual({ params: { path: 'a.txt', session_id: SID } });
    openMenu();
    expect(rows()).toEqual(['v2You edited it', 'v1Swarm created it']);
  });

  it('the menu says why each was made', async () => {
    disk['a.txt'] = 'x';
    const whys: [FileVersion['by'], FileVersion['why']][] = [
      ['swarm', { kind: 'created' }], ['swarm', { kind: 'turn' }], ['swarm', { kind: 'comments', count: 3 }], ['swarm', { kind: 'comments', count: 1 }],
      ['person', { kind: 'edit' }], ['person', { kind: 'edit', count: 4 }], ['person', { kind: 'restore', n: 2 }]];
    whys.forEach(([by, why], i) => { disk['a.txt'] = `x${i}`; keep('a.txt', by, why); });
    render(ui('a.txt'));
    await screen.findByTestId('versions');
    openMenu();
    expect(rows()).toEqual(['v7You went back to v2', 'v6You edited it 4 times', 'v5You edited it', 'v4Swarm changed it after 1 comment',
      'v3Swarm changed it after 3 comments', 'v2Swarm changed it', 'v1Swarm created it']);
  });

  it('is not there without versions, nor without a chat', async () => {
    disk['a.txt'] = 'x';
    const { unmount } = render(ui('a.txt'));
    await screen.findByTestId('editor-panel-bar');
    await settle();
    expect(screen.queryByTestId('versions')).toBeNull();
    unmount();
    keep('a.txt', 'swarm', { kind: 'created' });
    asked = [];
    render(ui('a.txt', false, null));
    await screen.findByTestId('editor-panel-bar');
    await settle();
    expect(screen.queryByTestId('versions')).toBeNull();
    expect(asked.filter((a) => a.includes('/canvas/'))).toEqual([]);
  });

  it('an older one is shown in the file\'s place, read-only, and the way back', async () => {
    await afterTurn();
    await choose(1);
    expect(screen.getByTestId('version-line').textContent).toContain('You are looking at v1');
    expect(within(screen.getByTestId('version-view')).getByText('First paragraph is long.')).toBeTruthy();
    expect(screen.queryByTestId('editor-view-source')).toBeNull();
    fireEvent.click(screen.getByTestId('version-back'));
    expect(screen.queryByTestId('version-view')).toBeNull();
    expect(preview().textContent).toContain('First paragraph is short.');
  });

  it('a restore puts it back at once, and can itself be undone', async () => {
    await afterTurn();
    await choose(1);
    fireEvent.click(screen.getByTestId('version-restore'));
    await waitFor(() => expect(disk['a.md']).toBe(DOC));
    await waitFor(() => expect(preview().textContent).toContain('First paragraph is long.'));
    await waitFor(() => expect(screen.getByTestId('versions').textContent).toContain('v3'));
    expect(changesButton().textContent).not.toContain('·');
    await choose(2);
    fireEvent.click(screen.getByTestId('version-restore'));
    await waitFor(() => expect(disk['a.md']).toBe(NEXT));
    await waitFor(() => expect(screen.getByTestId('versions').textContent).toContain('v4'));
  });

  it('is refused when the file changed meanwhile, until they say so', async () => {
    await afterTurn();
    await choose(1);
    disk['a.md'] = 'written by another program';
    fireEvent.click(screen.getByTestId('version-restore'));
    await screen.findByText('File Changed on Disk');
    expect(disk['a.md']).toBe('written by another program');
    fireEvent.click(screen.getByText('Restore anyway'));
    await waitFor(() => expect(disk['a.md']).toBe(DOC));
  });

  it('cannot be restored while a turn runs, over unsaved edits, or where the file is read-only', async () => {
    const r = await afterTurn();
    await choose(1);
    r.rerender(ui('a.md', true));
    expect(screen.queryByTestId('version-restore')).toBeNull();
    r.rerender(ui('a.md'));
    await settle();
    expect(screen.getByTestId('version-restore')).toHaveProperty('disabled', false);
    fireEvent.click(screen.getByTestId('version-back'));
    fireEvent.click(screen.getByTestId('editor-view-source'));
    fireEvent.change(screen.getByTestId('file-editor-textarea'), { target: { value: 'typed' } });
    await choose(1);
    expect(screen.getByTestId('version-restore')).toHaveProperty('disabled', true);
    r.unmount();
    restorable = false;
    render(ui('a.md'));
    await screen.findByTestId('versions');
    await choose(1);
    expect(screen.queryByTestId('version-restore')).toBeNull();
  });

  it('says why it cannot be restored now, and after a restore the focus is on the menu', async () => {
    const r = await afterTurn();
    await choose(1);
    expect(screen.getByTestId('version-why').textContent).toBe('');
    r.rerender(ui('a.md', true));
    expect(screen.getByTestId('version-why').textContent).toContain('Swarm is working');
    r.rerender(ui('a.md'));
    await settle();
    screen.getByTestId('version-restore').focus();
    fireEvent.click(screen.getByTestId('version-restore'));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('versions')));
  });

  it('one that is not kept any more says so and offers no restore; one that did not load can be tried again', async () => {
    await afterTurn('a.txt', 'one', 'two');
    const real = vi.mocked(api.get).getMockImplementation()!;
    let status = 500;
    vi.mocked(api.get).mockImplementation((async (url: string, c: never) => { if (url.endsWith('/content') && status) throw refuse(status); return real(url, c); }) as never);
    resetCanvasVersions();
    await choose(1);
    expect(screen.getByTestId('version-note').textContent).toBe('This version could not be loaded.');
    expect(screen.getByTestId('version-restore')).toBeTruthy();
    status = 404;
    fireEvent.click(screen.getByText('Try again'));
    await waitFor(() => expect(screen.getByTestId('version-note').textContent).toBe('This version is not kept any more.'));
    expect(screen.queryByTestId('version-restore')).toBeNull();
  });

  it.each(['a.md', 'p.html'])('Escape goes back to the newest first, then closes the changes, then is the panel\'s (%s)', async (path) => {
    const onEscape = vi.fn(() => true);
    disk[path] = '<p>One.</p>\n'; keep(path, 'swarm', { kind: 'created' });
    disk[path] = '<p>Two.</p>\n'; keep(path, 'swarm', { kind: 'turn' });
    render(ui(path, false, SID, { onEscape }));
    await screen.findByTestId('versions');
    await settle(40);
    await choose(1);
    screen.getByTestId('version-back').focus();
    fireEvent.keyDown(screen.getByTestId('version-back'), { key: 'Escape' });
    expect(screen.queryByTestId('version-view')).toBeNull();
    expect(document.activeElement).toBe(screen.getByTestId('versions'));
    expect(onEscape).not.toHaveBeenCalled();
    if (path !== 'a.md') return;
    fireEvent.click(changesButton());
    screen.getByTestId('change-next').focus();
    fireEvent.keyDown(screen.getByTestId('change-next'), { key: 'Escape' });
    expect(screen.queryByTestId('changes-step')).toBeNull();
    expect(document.activeElement).toBe(changesButton());
    expect(onEscape).not.toHaveBeenCalled();
    fireEvent.keyDown(changesButton(), { key: 'Escape' });
    expect(onEscape).toHaveBeenCalledTimes(1);
  });

  it('an older picture that cannot be drawn says so', async () => {
    disk['p.png'] = 'x'; keep('p.png', 'swarm', { kind: 'created' });
    disk['p.png'] = 'y'; keep('p.png', 'swarm', { kind: 'turn' });
    render(ui('p.png'));
    await screen.findByTestId('versions');
    await choose(1);
    const view = within(screen.getByTestId('version-view'));
    fireEvent.error(await waitFor(() => view.getByRole('img')));
    expect(view.getByTestId('version-note').textContent).toBe("This version can't be shown here.");
  });

  it('an older page is shown in the same sandbox, without the app\'s script or comments', async () => {
    disk['p.html'] = '<p>1</p>';
    keep('p.html', 'swarm', { kind: 'created' });
    disk['p.html'] = '<p>2</p>';
    keep('p.html', 'swarm', { kind: 'turn' });
    render(ui('p.html'));
    await screen.findByTestId('versions');
    await choose(1);
    const frame = await waitFor(() => within(screen.getByTestId('version-view')).getByTestId<HTMLIFrameElement>('html-preview-iframe'));
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts allow-popups');
    expect(frame.src).toBe('http://localhost:18321/api/canvas/versions/p.html%231/raw?session_id=s1');
    expect(screen.queryByTestId('html-comment-mode')).toBeNull();
    fireEvent.click(screen.getByTestId('version-back'));
    expect(screen.getByTestId('html-comment-mode')).toBeTruthy();
  });
});

describe('what the last turn changed', () => {
  it('is read from the disk though nobody said it was written, and offered with its count', async () => {
    await afterTurn();
    expect(preview().textContent).toContain('First paragraph is short.');
    expect(changesButton().textContent).toContain('Changes · 2');
    expect(preview().querySelector('.md-change')).toBeNull();
  });

  it('marks the changed blocks and no other, with the words that went and came', async () => {
    await afterTurn();
    fireEvent.click(changesButton());
    const marked = [...preview().querySelectorAll('.md-change')];
    expect(marked.map((m) => m.querySelector('[data-md-from]')!.getAttribute('data-md-from'))).toEqual(['3', '5']);
    expect(marked.map((m) => [...m.querySelectorAll('del')].map((d) => d.textContent))).toEqual([['long'], ['two']]);
    expect(marked.map((m) => [...m.querySelectorAll('ins')].map((d) => d.textContent))).toEqual([['short'], ['2']]);
    const last = [...preview().querySelectorAll('.md-block')].find((b) => b.textContent === 'Last paragraph stays.')!;
    expect(last.closest('.md-change')).toBeNull();
  });

  it('steps through them', async () => {
    await afterTurn();
    fireEvent.click(changesButton());
    const current = () => preview().querySelector('[data-current]')!.getAttribute('data-change');
    expect([screen.getByTestId('change-at').textContent, current()]).toEqual(['1 / 2', '0']);
    fireEvent.click(screen.getByTestId('change-next'));
    expect([screen.getByTestId('change-at').textContent, current()]).toEqual(['2 / 2', '1']);
    fireEvent.click(screen.getByTestId('change-next'));
    expect(current()).toBe('0');
    fireEvent.click(screen.getByTestId('changes-close'));
    expect(preview().querySelector('.md-change')).toBeNull();
    expect(changesButton().textContent).toContain('Changes · 2');
  });

  it('one is taken back: only its lines are written, the others stay to look at, and Undo', async () => {
    await afterTurn('a.md', DOC.replace(/\n/g, '\r\n'), NEXT.replace(/\n/g, '\r\n'));
    fireEvent.click(changesButton());
    fireEvent.click(screen.getAllByTestId('take-back')[0]);
    await waitFor(() => expect(disk['a.md']).toBe(NEXT.replace('short', 'long').replace(/\n/g, '\r\n')));
    expect(vi.mocked(api.put).mock.calls[0][1]).toMatchObject({ expected_revision: rev(NEXT.replace(/\n/g, '\r\n')) });
    expect(changesButton().textContent).toContain('Changes · 1');
    fireEvent.click(await screen.findByTestId('block-edit-undo'));
    await waitFor(() => expect(disk['a.md']).toBe(NEXT.replace(/\n/g, '\r\n')));
    expect(preview().querySelectorAll('.md-change')).toHaveLength(2);
  });

  it('a take back over a file that changed on disk asks, and writes nothing', async () => {
    await afterTurn();
    fireEvent.click(changesButton());
    disk['a.md'] = 'newer';
    fireEvent.click(screen.getAllByTestId('take-back')[0]);
    await screen.findByTestId('unsaved-warning-overwrite');
    expect(disk['a.md']).toBe('newer');
  });

  it.each([['a running turn', true, false], ['a read-only file', false, true]])('%s takes nothing back', async (_n, running, ro) => {
    readonly = ro;
    const r = await afterTurn();
    if (running) { fireEvent.click(changesButton()); r.rerender(ui('a.md', true)); await settle(); } else fireEvent.click(changesButton());
    expect(screen.queryAllByTestId('take-back')).toEqual([]);
  });

  it('is over with an edit, and when the next turn starts; a turn that left the file alone brings nothing', async () => {
    const r = await afterTurn();
    fireEvent.click(changesButton());
    r.rerender(ui('a.md', true));
    await settle();
    expect(preview().querySelector('.md-change')).toBeNull();
    expect(changesButton().textContent).not.toContain('·');
    r.rerender(ui('a.md'));
    await settle(60);
    expect(changesButton().textContent).not.toContain('·');
    r.unmount();
    render(ui('a.md'));                                      // opened later: not seen yet
    await waitFor(() => expect(changesButton().textContent).toContain('Changes · 2'));
    fireEvent.click(screen.getByTestId('editor-view-source'));
    fireEvent.change(screen.getByTestId('file-editor-textarea'), { target: { value: `${NEXT}typed\n` } });
    fireEvent.click(screen.getByTestId('editor-view-preview'));
    expect(changesButton().textContent).not.toContain('·');
  });

  it('in Edit the comparison with the original stays', async () => {
    await afterTurn();
    fireEvent.click(screen.getByTestId('editor-view-source'));
    expect(changesButton().textContent).toBe('Changes');
  });

  it('a text without a preview has them line by line, each with its Take back', async () => {
    await afterTurn('a.txt', 'one\ntwo\nthree\nfour\n', 'one\n2\nthree\nfour\nfive\n');
    expect(changesButton().textContent).toContain('Changes · 2');
    fireEvent.click(changesButton());
    expect(screen.getByTestId('diff-view').querySelectorAll('[data-diff="removed"], [data-diff="added"]')).toHaveLength(3);
    fireEvent.click(screen.getAllByTestId('take-back')[1]);
    await waitFor(() => expect(disk['a.txt']).toBe('one\n2\nthree\nfour\n'));
    fireEvent.click(screen.getByTestId('take-back'));
    await waitFor(() => expect(disk['a.txt']).toBe('one\ntwo\nthree\nfour\n'));
    await waitFor(() => expect(screen.queryByTestId('diff-view')).toBeNull());
  });
});

describe('the round\'s first version', () => {
  it('the person\'s own save while the turn ran is what they saw last', async () => {
    disk['a.md'] = DOC;
    keep('a.md', 'swarm', { kind: 'created' });
    const r = render(ui('a.md'));
    await screen.findByTestId('versions');
    r.rerender(ui('a.md', true));
    await settle();
    const mine = DOC.replace('Last paragraph', 'My last paragraph');
    disk['a.md'] = mine; keep('a.md', 'person', { kind: 'edit' });
    disk['a.md'] = mine.replace('long', 'short'); keep('a.md', 'swarm', { kind: 'turn' });
    r.rerender(ui('a.md'));
    await settle(60);
    expect(changesButton().textContent).toContain('Changes · 1');
    fireEvent.click(changesButton());
    expect(preview().querySelector('.md-change')!.textContent).toContain('short');
  });

  it('a table written again after the list was read is read once more, not for good', async () => {
    disk['t.csv'] = 'a,b\n1,2\n'; keep('t.csv', 'swarm', { kind: 'created' });
    const real = vi.mocked(api.get).getMockImplementation()!;
    // another program keeps writing it: every read is another text than the list's
    let n = 0;
    vi.mocked(api.get).mockImplementation((async (url: string, c: never) => {
      const r = await real(url, c) as { data: { revision?: string } };
      if (url === '/workspace/file') r.data.revision = `other${n++}`;
      return r;
    }) as never);
    render(ui('t.csv'));
    await screen.findByTestId('versions');
    await settle(150);
    expect(n).toBeLessThanOrEqual(2);
  });
});

describe('taking back in the line view', () => {
  it('the next one has the focus, and Undo stays after the last one closed the view', async () => {
    await afterTurn('a.txt', 'one\ntwo\nthree\n', 'one\n2\nthree\nfour\n');
    fireEvent.click(changesButton());
    fireEvent.click(screen.getAllByTestId('take-back')[0]);
    await waitFor(() => expect(screen.getAllByTestId('take-back')).toHaveLength(1));
    expect(document.activeElement).toBe(screen.getByTestId('take-back'));
    fireEvent.click(screen.getByTestId('take-back'));
    await waitFor(() => expect(screen.queryByTestId('diff-view')).toBeNull());
    expect(document.activeElement!.getAttribute('role')).toBe('radio');
    fireEvent.click(await screen.findByTestId('block-edit-undo'));
    await waitFor(() => expect(disk['a.txt']).toBe('one\ntwo\nthree\nfour\n'));
  });

  it('a line with a Take back in it is no button round a button', async () => {
    await afterTurn('a.txt', 'one\ntwo\n', 'one\n2\n');
    fireEvent.click(changesButton());
    expect(screen.getByTestId('take-back').closest('[role="button"]')).toBeNull();
  });
});

describe('what became of each comment', () => {
  const sent = (m: Partial<CanvasComment>): CanvasComment => ({
    id: 'c1', path: 'a.md', text: 'do it', state: 'sent', created_at: at(), anchor: { kind: 'text', quote: 'q' },
    batch: { client_id: 'm1', sent_at: at(), version_id: 'a.md#1' }, settled_at: at(), ...m });
  const two = () => {
    const settled_at = at();
    comments = [
      sent({ id: 'c1', text: 'shorter', state: 'changed', settled_at, anchor: { kind: 'text', quote: 'First paragraph is long.', line_start: 3, line_end: 3 } }),
      sent({ id: 'c2', text: 'drop this', state: 'unchanged', settled_at, anchor: { kind: 'text', quote: 'Last paragraph stays.', line_start: 8, line_end: 8 } }),
    ];
  };
  const outcomes = () => screen.getAllByTestId('round-outcome').map((o) => o.textContent!.replace(/^[a-z_]+?(?=changed here|no visible|cannot|open)/, ''));

  it('the bar says the round once, the list each comment, and a click goes to the change', async () => {
    await afterTurn('a.md', DOC, NEXT, two);
    expect(screen.getByTestId('round-words').textContent).toContain('1 changed · 1 not');
    fireEvent.click(screen.getByTestId('round-words'));
    expect(outcomes()).toEqual(['changed here', 'no visible change']);
    fireEvent.click(screen.getAllByTestId('round-go')[0]);
    await waitFor(() => expect(preview().querySelector('[data-current]')?.textContent).toContain('short'));
    expect(screen.queryByTestId('review-tray-list')).toBeNull();
  });

  it('the list has the focus while it is open, and gives it back', async () => {
    await afterTurn('a.md', DOC, NEXT, two);
    fireEvent.click(screen.getByTestId('round-words'));
    const list = await screen.findByTestId('review-tray-list');
    expect(document.activeElement).toBe(list);
    fireEvent.click(screen.getByTestId('round-again'));
    expect(list.contains(document.activeElement)).toBe(true);
    fireEvent.keyDown(list, { key: 'Escape' });
    expect(screen.queryByTestId('review-tray-list')).toBeNull();
    expect(document.activeElement!.tagName).toBe('BUTTON');
  });

  it('a version that could not be read: cannot tell, with Again, and asked again when the list is opened', async () => {
    const real = vi.mocked(api.get).getMockImplementation()!;
    let away = true;
    vi.mocked(api.get).mockImplementation((async (url: string, c: never) => { if (url.endsWith('/content') && away) throw refuse(500); return real(url, c); }) as never);
    await afterTurn('a.md', DOC, NEXT, () => { comments = [sent({ id: 'u', anchor: { kind: 'text', quote: 'First paragraph is long.' } })]; });
    expect(screen.getByTestId('round-words').textContent).toContain('1 unclear');
    away = false;
    fireEvent.click(screen.getByTestId('round-words'));
    await settle(20);
    expect(outcomes()).toEqual(['changed here']);
  });

  it('a click goes to the place though the versions could not be read after the turn', async () => {
    const real = vi.mocked(api.get).getMockImplementation()!;
    let away = false;
    vi.mocked(api.get).mockImplementation((async (url: string, c: never) => { if (url.endsWith('/versions') && away) throw refuse(500); return real(url, c); }) as never);
    await afterTurn('a.md', DOC, NEXT, () => { two(); away = true; });
    fireEvent.click(screen.getByTestId('editor-view-source'));
    fireEvent.click(screen.getByTestId('round-words'));
    fireEvent.click(screen.getAllByTestId('round-go')[1]);
    await settle(20);
    expect(screen.queryByTestId('markdown-preview-box')).toBeTruthy();
  });

  it('"Again" puts an unanswered one back into the list once, at the lines it has now', async () => {
    await afterTurn('a.md', DOC, `New top.\n\n${NEXT}`, two);
    fireEvent.click(screen.getByTestId('round-words'));
    const again = screen.getByTestId('round-again');
    fireEvent.click(again);
    fireEvent.click(again);
    await settle(20);
    expect(comments.filter((c) => c.state === 'pending')).toMatchObject([{ text: 'drop this', anchor: { quote: 'Last paragraph stays.', line_start: 10, line_end: 10 } }]);
    expect(comments.map((c) => c.id)).not.toContain('c2');
    expect(screen.getByTestId('review-tray-count').getAttribute('aria-label')).toBe('1 comment');
    expect(outcomes()).toEqual(['changed here']);
  });

  it('one on another file opens that file, and is decided only when the person looks', async () => {
    disk['b.md'] = 'Beta.\n';
    keep('b.md', 'swarm', { kind: 'created' });
    const opened: string[] = [];
    const onOpen = (e: Event) => opened.push((e as CustomEvent<{ path: string }>).detail.path);
    document.addEventListener('swarm:open-file', onOpen);
    await afterTurn('a.md', DOC, NEXT, () => { comments = [sent({ id: 'o', path: 'b.md', anchor: { kind: 'file' }, batch: { client_id: 'm', sent_at: at(), version_id: 'b.md#1' } })]; });
    expect(screen.getByTestId('round-words').textContent).toContain('1 to look at');
    expect(asked.filter((a) => a.endsWith('/versions'))).toHaveLength(1);
    fireEvent.click(screen.getByTestId('round-words'));
    await settle();
    expect(outcomes()).toEqual(['no visible change']);
    fireEvent.click(screen.getByTestId('round-go'));
    expect(opened).toEqual(['b.md']);
    document.removeEventListener('swarm:open-file', onOpen);
  });

  it('"Done" clears them', async () => {
    await afterTurn('a.md', DOC, NEXT, two);
    fireEvent.click(screen.getByTestId('round-words'));
    fireEvent.click(screen.getByTestId('round-done'));
    await settle();
    expect(comments).toEqual([]);
    expect(screen.queryByTestId('review-tray')).toBeNull();
  });

  it('one on a page is decided from its two versions', async () => {
    const page = (lead: string, top = '') => `<body>${top}<p>${lead}</p><p>Stays.</p></body>`;
    const settled = () => {
      const settled_at = at();
      const on = (id: string, quote: string, n: number) => sent({ id, path: 'p.html', settled_at,
        anchor: { kind: 'block', quote, element_path: `body > p:nth-of-type(${n})` }, batch: { client_id: 'm', sent_at: at(), version_id: 'p.html#1' } });
      comments = [on('h1', 'Revenue grew.', 1), on('h2', 'Stays.', 2)];
    };
    await afterTurn('p.html', page('Revenue grew.'), page('Revenue grew by 12%.', '<h1>New</h1>'), settled);
    await waitFor(() => expect(screen.getByTestId('round-words').textContent).toContain('1 changed · 1 not'));
    fireEvent.click(screen.getByTestId('round-words'));
    expect(outcomes()).toEqual(['changed here', 'no visible change']);
  });
});

/** The page says hello, as its script does once it runs. What the app tells it. */
async function greet() {
  const told: { t: string; items?: { path: string; text: string }[]; at?: { path: string; text: string } | null }[] = [];
  const frame = screen.getByTestId<HTMLIFrameElement>('html-preview-iframe');
  vi.spyOn(frame.contentWindow!, 'postMessage').mockImplementation(((m: never) => { told.push(m); }) as never);
  const n = /&canvas=([0-9a-f]+)/.exec(frame.src)![1];
  const say = (m: object) => act(() => { window.dispatchEvent(new MessageEvent('message', { data: { swarmCanvas: 1, n, x: 0, y: 0, hash: '', inner: [], ...m }, source: frame.contentWindow })); });
  say({ t: 'hello' });
  await settle(40);
  return { told, frame, say };
}

it('words that are only gone from a page: the first click opens the list, which does not open by itself later', async () => {
  const r = await afterTurn('p.html', '<body><p>Stays.</p><p>Gone.</p></body>', '<body><p>Stays.</p></body>');
  await greet();
  expect(screen.queryByTestId('page-changes')).toBeNull();
  fireEvent.click(screen.getByTestId('page-gone'));
  await settle();
  expect(within(screen.getByTestId('round-gone')).getAllByRole('listitem').map((x) => x.textContent)).toEqual(['Gone.']);
  fireEvent.keyDown(screen.getByTestId('review-tray-list'), { key: 'Escape' });
  await settle();
  expect(screen.queryByTestId('review-tray-list')).toBeNull();
  r.rerender(ui('p.html', true));
  await settle();
  expect(screen.queryByTestId('review-tray-list')).toBeNull();
});

it('Escape in a page, or with the focus nowhere, closes its changes before the Canvas leaves the full row', async () => {
  const leave = vi.fn();
  const FullRow = ({ children }: { children: ReactNode }) => {
    useEscape(true, leave, undefined, { lasting: true, fromPage: () => true });       // as CanvasBeside does
    return children;
  };
  disk['p.html'] = '<body><p>Old.</p></body>'; keep('p.html', 'swarm', { kind: 'created' });
  disk['p.html'] = '<body><p>New.</p></body>'; keep('p.html', 'swarm', { kind: 'turn' });
  render(<FullRow>{ui('p.html')}</FullRow>);
  await screen.findByTestId('versions');
  await settle(40);
  const { frame, say } = await greet();
  fireEvent.click(screen.getByTestId('page-changes'));
  frame.focus();
  say({ t: 'esc' });
  await settle(40);
  expect(screen.queryByTestId('changes-step')).toBeNull();
  await choose(1);
  (document.activeElement as HTMLElement).blur();
  fireEvent.keyDown(document.body, { key: 'Escape' });
  expect(screen.queryByTestId('version-view')).toBeNull();
  expect(leave).not.toHaveBeenCalled();
  (document.activeElement as HTMLElement).blur();
  fireEvent.keyDown(document.body, { key: 'Escape' });
  expect(leave).toHaveBeenCalledTimes(1);
});

it('a comment whose paragraph is gone from the page says so, and its neighbour is not pointed at', async () => {
  const addToast = vi.fn();
  comments = [];
  disk['p.html'] = '<body><p>Revenue grew.</p><p>Stays.</p></body>'; keep('p.html', 'swarm', { kind: 'created' });
  disk['p.html'] = '<body><p>Stays.</p></body>'; keep('p.html', 'swarm', { kind: 'turn' });
  comments = [{ id: 'g', path: 'p.html', text: 'drop it', state: 'sent', created_at: at(), settled_at: at(),
    anchor: { kind: 'block', quote: 'Revenue grew.', element_path: 'body > p:nth-of-type(1)' }, batch: { client_id: 'm', sent_at: at(), version_id: 'p.html#1' } }];
  render(<ToastContext.Provider value={{ addToast } as never}>{ui('p.html')}</ToastContext.Provider>);
  await screen.findByTestId('versions');
  await act(() => loadCanvasComments(SID));
  await settle(40);
  const { told } = await greet();
  fireEvent.click(screen.getByTestId('round-words'));
  fireEvent.click(screen.getByTestId('round-go'));
  await settle(40);
  expect(addToast).toHaveBeenCalledWith(expect.objectContaining({ message: 'This place is not in the file any more.' }));
  expect(told.filter((m) => m.t === 'changes' && m.at)).toEqual([]);
});

it('what a page\'s turn changed is told to the page only while it is looked at, and never the old words', async () => {
  const told: { t: string; items?: { path: string; text: string }[]; at?: unknown }[] = [];
  const r = await afterTurn('p.html', '<body><p>Old words.</p><p>Gone.</p></body>', '<body><p>New words.</p></body>');
  const frame = screen.getByTestId<HTMLIFrameElement>('html-preview-iframe');
  vi.spyOn(frame.contentWindow!, 'postMessage').mockImplementation(((m: never) => { told.push(m); }) as never);
  const n = /&canvas=([0-9a-f]+)/.exec(frame.src)![1];
  act(() => { window.dispatchEvent(new MessageEvent('message', { data: { swarmCanvas: 1, n, t: 'hello', x: 0, y: 0, hash: '', inner: [] }, source: frame.contentWindow })); });
  await settle(40);
  const changes = () => told.filter((m) => m.t === 'changes');
  expect(screen.getByTestId('page-changes').textContent).toContain('Changes · 1');
  expect(changes()).toEqual([]);
  fireEvent.click(screen.getByTestId('page-changes'));
  const part = { path: 'body > p:nth-of-type(1)', text: 'New words.' };
  expect(changes()).toMatchObject([{ items: [part], at: part }]);
  expect(JSON.stringify(told)).not.toMatch(/Old words|Gone/);
  fireEvent.click(screen.getByTestId('page-gone'));
  expect(within(screen.getByTestId('round-gone')).getAllByRole('listitem').map((x) => x.textContent)).toEqual(['Old words.', 'Gone.']);
  r.rerender(ui('p.html', true));                                          // the next turn: it is over
  await settle();
  expect(changes().at(-1)).toMatchObject({ items: [], at: null });
  expect(screen.queryByTestId('page-changes')).toBeNull();
});

it('nothing is asked while a turn streams, and each thing once after it', async () => {
  disk['a.md'] = DOC;
  keep('a.md', 'swarm', { kind: 'created' });
  const r = render(ui('a.md', true));
  await screen.findByTestId('markdown-preview-box');
  await settle(60);
  expect(asked.filter((a) => a.includes('/canvas/'))).toEqual([]);
  r.rerender(ui('a.md'));
  await screen.findByTestId('versions');
  r.rerender(ui('a.md', true));
  asked = [];
  disk['a.md'] = NEXT;
  versions['a.md'][0].current = false;
  keep('a.md', 'swarm', { kind: 'turn' });
  await settle(60);
  expect(asked).toEqual([]);
  r.rerender(ui('a.md'));
  await settle(60);
  expect(asked.filter((a) => a.includes('/canvas/'))).toEqual([`GET /canvas/session/${SID}/versions`, 'GET /canvas/versions/a.md%231/content']);
});
