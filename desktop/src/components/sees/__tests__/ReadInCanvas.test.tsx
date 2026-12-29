/**
 * What is pressed in "What Swarm sees in this chat" is read in the Canvas
 * (docs/design/2026-12-29-what-swarm-sees.md): the real button, list, Canvas host, Canvas and
 * editor, over a backend that writes down everything it is asked.
 *
 * Questions: does a text that is no file ever reach a route that takes a path? Does what it says
 * do anything? Is what the list counts what the Canvas marks, over all parts? Who gets Escape,
 * wherever the focus is? Which press closes the list? Are unsaved edits kept?
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { StrictMode } from 'react';
import { ThemeProvider } from '../../../contexts/ThemeContext';
import { useCanvasHost, type CanvasHostApi } from '../../../hooks/useCanvasHost';
import { TSCCPopoverButton } from '../../../pages/chat/components/TSCCPopoverButton';
import { setRemote } from '../../../services/remoteSession';
import type { SystemPromptMetadata } from '../../../types';
import FileViewerPanel from '../../file-viewer/FileViewerPanel';
import MarkdownRenderer from '../../common/MarkdownRenderer';
import { FILES } from '../../places/brain/brainRows';
import { setOverlayCtxBridge } from '../../layout/overlayRegistry';
import { hit, KEY, meta, PARTS, recall, scan, withPart } from './fixtures';

const get = vi.hoisted(() => ({ meta: vi.fn(), recall: vi.fn(), scan: vi.fn(), chat: vi.fn(), mermaid: vi.fn(), asked: [] as { verb: string; url: string; params: Record<string, unknown> }[], disk: {} as Record<string, string> }));
vi.mock('../../../services/tscc', () => ({ getSystemPromptMetadata: get.meta, getRecallSnapshot: get.recall, getSecurityScan: get.scan }));
vi.mock('../../../services/chat', () => ({ chatService: { getSession: get.chat } }));
vi.mock('../../../utils/lazyLibs', async (real) => ({ ...await real<object>(), loadMermaid: get.mermaid }));
vi.mock('../../../services/api', () => {
  const answer = (verb: string) => async (url: string, a?: { params?: Record<string, unknown> }, b?: { params?: Record<string, unknown> }) => {
    const params = (verb === 'get' ? a : b)?.params ?? {};
    get.asked.push({ verb, url, params });
    const path = String(params.path ?? '');
    if (url === '/workspace/file/resolve') return { data: { resolved_path: path } };
    if (url === '/workspace/file' && verb === 'put') { get.disk[path] = (a as unknown as { content: string }).content; return { data: { revision: 'new' } }; }
    if (url === '/workspace/file') return { data: { content: get.disk[path] ?? '', revision: 'r', readonly: path.endsWith('SOUL.md') } };
    throw new Error('not here');                                     // the workspace's outputs, the runs: nothing of them here
  };
  return { default: { get: answer('get'), put: answer('put'), post: answer('post'), delete: answer('delete') } };
});

const marks = new Map<string, Set<AbstractRange>>();
const marked = (name: string) => [...(marks.get(name) ?? [])].map((r) => {
  const w = document.createRange();
  w.setStart(r.startContainer, r.startOffset); w.setEnd(r.endContainer, r.endOffset);
  return w.toString();
});

let host: CanvasHostApi;
function Chat({ sid, metadata }: { sid: string; metadata: SystemPromptMetadata | null }) {
  const canvas = useCanvasHost({ activeTabId: 't1', sessionId: sid, isStreaming: false });
  host = canvas;
  const { file, collapse } = canvas;
  return (
    <div className="app-row">
      <div data-testid="chat"><input data-testid="message-box" /><TSCCPopoverButton sessionId={sid} metadata={metadata} shown={canvas.isOpen && !collapse.railed && canvas.canvasTab === 'artifacts' ? file?.sees : null} /></div>
      <FileViewerPanel tabScopeKey="t1" initialFile={file ?? undefined} onClose={canvas.close} canvasTab={canvas.canvasTab} onCanvasTabChange={canvas.setCanvasTab} runsSessionId={sid}
        fileDirty={canvas.fileDirty} onFileDirtyChange={canvas.setFileDirty} onViewChange={canvas.setFileView} pendingOpen={canvas.pendingOpen} onResolvePending={canvas.resolvePending}
        referencedFiles={canvas.referencedFiles} collapse={collapse} setCollapse={canvas.setCollapse} isOpen={canvas.isOpen} onRevealCanvas={canvas.reveal} />
    </div>
  );
}
const page = (metadata: SystemPromptMetadata | null = null) => <StrictMode><ThemeProvider><Chat sid="s1" metadata={metadata} /></ThemeProvider></StrictMode>;
const button = () => document.querySelector<HTMLElement>('button[aria-haspopup="dialog"]')!;
const settle = async () => { for (let i = 0; i < 4; i++) await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
async function open() {
  const view = render(page());
  fireEvent.click(button());
  await settle();
  return view;
}
async function press(el: HTMLElement) { fireEvent.mouseDown(el); fireEvent.click(el); await settle(); }
const row = (id: string) => screen.getByTestId(`sees-part-${id}`);
const panel = () => screen.queryByTestId('sees-panel');
const text = () => screen.getByTestId('markdown-preview-box');
const strip = () => screen.getByTestId('sees-strip');
const find = (value: string) => fireEvent.change(screen.getByTestId('sees-find'), { target: { value } });
const place = () => within(screen.getByTestId('search-bar')).getByRole('status').textContent;
const escape = async (at: Element = document.activeElement ?? document.body) => { fireEvent.keyDown(at, { key: 'Escape' }); await settle(); };
/** The requests that name a file, but for the workspace's own list of outputs. */
const files = () => get.asked.filter((r) => /file|comment|version|canvas-session|artifact/.test(r.url) && 'path' in r.params);

const rect = Element.prototype.getBoundingClientRect;
beforeEach(() => {
  [get.meta, get.recall, get.scan, get.chat, get.mermaid].forEach((f) => f.mockReset());
  get.meta.mockResolvedValue(meta());
  get.recall.mockResolvedValue(recall());
  get.scan.mockResolvedValue(scan());
  get.asked.length = 0;
  get.disk = { '.context/SOUL.md': '<!-- kept -->\n# Soul\n\nA rule, and another **Rule**.\n', '.context/AGENT.md': '# Agent\n\nWorking words.\n', '.context/EVOLUTION.md': '# All of the corrections\n', '.context/STEERING.md': '# Rules\n' };
  marks.clear();
  vi.stubGlobal('CSS', { ...globalThis.CSS, highlights: marks });
  vi.stubGlobal('Highlight', class extends Set<AbstractRange> { priority = 0; constructor(...r: AbstractRange[]) { super(r); } });
  if (!globalThis.StaticRange) vi.stubGlobal('StaticRange', class { constructor(at: StaticRangeInit) { Object.assign(this, at); } });
  vi.stubGlobal('innerWidth', 1440);
  vi.stubGlobal('innerHeight', 900);
  // the button is laid out only while the chat is: the Canvas over the whole row hides it
  Element.prototype.getBoundingClientRect = function (this: Element) {
    const none = this.matches('button[aria-haspopup="dialog"]') && !!this.closest('[data-canvas-full]');
    const at = none ? { left: 0, top: 0, right: 0, bottom: 0 } : { left: 1080, top: 815, right: 1108, bottom: 843 };
    return { ...at, x: at.left, y: at.top, width: at.right - at.left, height: at.bottom - at.top, toJSON: () => ({}) } as DOMRect;
  };
});
afterEach(() => { Element.prototype.getBoundingClientRect = rect; setRemote(null); vi.unstubAllGlobals(); localStorage.clear(); });

describe('one list, one place to read', () => {
  it('a file is read in the Canvas: the list stays, no other dialog opens, and the next file takes its place', async () => {
    await open();
    await press(row('agent'));
    expect(strip()).toHaveTextContent('Swarm gets all of it, 31.0K tokens.');
    expect(text()).toHaveTextContent('Working words.');
    expect(screen.getByTestId('editor-view-source')).toBeInTheDocument();       // a file like any other
    expect(row('agent')).toHaveAttribute('data-on');
    await press(row('soul'));
    expect(screen.getByTestId('canvas-browsing-row')).toHaveAttribute('data-file', 'SOUL.md');
    expect(row('agent')).not.toHaveAttribute('data-on');
    expect(screen.getAllByRole('dialog')).toEqual([panel()]);
  });

  it('a file given in part has both sides, and says what the part is', async () => {
    await open();
    await press(row('evolution'));
    expect(strip()).toHaveTextContent('What Swarm gets 8.3KThe whole file 91K');
    expect(strip()).toHaveTextContent('The rule of each mistake made more than once, and the titles of the 12 newest others.');
    expect(text()).toHaveTextContent('The last rule.');
    await press(screen.getByTestId('sees-side-file'));
    expect(text()).toHaveTextContent('All of the corrections');
    expect(screen.getByTestId('sees-side-file')).toHaveAttribute('aria-pressed', 'true');
    expect(row('evolution')).toHaveAttribute('data-on');
    await press(screen.getByTestId('sees-side-given'));
    expect(text()).toHaveTextContent('The last rule.');
  });

  it('a file that changed since: what this chat has and the file now, whoever changed it', async () => {
    get.meta.mockResolvedValue(meta({}, withPart('agent', { facts: { load: 'whole', changed: 1, now_tokens: 32_000 } })));
    await open();
    await press(row('agent'));
    expect(strip()).toHaveTextContent('What this chat has 31.0KThe file now 32K');
    expect(strip()).toHaveTextContent('This file changed after it went into this chat. New chats get the new text.');
    expect(text()).toHaveTextContent('Working words.');
  });

  it('written while it is on show: it is asked again whether it changed', async () => {
    await open();
    await press(row('agent'));
    get.meta.mockResolvedValue(meta({}, withPart('agent', { facts: { load: 'whole', changed: 1, now_tokens: 32_000 } })));
    act(() => { window.dispatchEvent(new CustomEvent('swarm:file-changed', { detail: { path: '/ws/.context/AGENT.md' } })); });
    await waitFor(() => expect(strip()).toHaveTextContent('The file now 32K'));
  });

  it('a turn ended: the text on show is what the chat was given last, also with the list closed', async () => {
    const { rerender } = await open();
    await press(row('brain'));
    fireEvent.click(button());
    expect(panel()).toBeNull();
    get.meta.mockResolvedValue(meta({}, withPart('brain', { text: 'Another Brain.' })));
    rerender(page(meta()));
    await waitFor(() => expect(text()).toHaveTextContent('Another Brain.'));
    get.meta.mockResolvedValue(meta({}, PARTS.filter((p) => p.id !== 'brain')));
    rerender(page(meta({ window: 5 })));
    expect(await screen.findByTestId('sees-gone')).toBeInTheDocument();
  });

  it('nothing found: the words that were searched for, and that Swarm was told to search again', async () => {
    get.recall.mockResolvedValue(recall({ hits: [] }));
    await open();
    await press(row('looked'));
    expect(text()).toHaveTextContent('Searched for export, buttonSwarm was told to search again in other words.');
  });
});

describe('a text that is no file', () => {
  it('is asked for nowhere, and has nothing that needs a file; the agent is told its name', async () => {
    await open();
    get.asked.length = 0;
    await press(row('brain'));
    act(() => { window.dispatchEvent(new Event('focus')); window.dispatchEvent(new CustomEvent('swarm:file-changed', { detail: { path: '/ws/' } })); document.dispatchEvent(new Event('visibilitychange')); });
    await act(async () => { await new Promise((r) => setTimeout(r, 320)); });
    expect(files()).toEqual([]);
    expect(get.asked.filter((r) => r.url === '/workspace')).toEqual([]);  // nor for the folder to build a path from
    expect(text()).toHaveTextContent('A rule of the Brain.');
    expect(screen.getByTestId('given-read-only')).toHaveTextContent('Read only');
    for (const none of ['editor-view-source', 'editor-view-changes', 'file-editor-reload', 'review-mode-toggle', 'file-editor-save', 'readonly-banner', 'canvas-row-copy']) expect(screen.queryByTestId(none)).toBeNull();
    expect(screen.queryByRole('button', { name: /Send out/ })).toBeNull();
    fireEvent.doubleClick(text().querySelector('.md-block')!);
    expect(text().querySelector('textarea')).toBeNull();
    expect(screen.queryByTestId('block-edit-why')).toBeNull();            // no block of it is one to edit
    const snap = host.getCanvasSnapshot()!;
    expect(snap.file).toMatchObject({ path: '', name: 'Atlas Brain', openedBy: 'user', dirty: false });
    expect(snap.outputCount).toBe(0);
  });

  it('is closed by "stop browsing", like a file', async () => {
    await open();
    await press(row('brain'));
    await press(screen.getByTestId('canvas-browsing-close'));
    expect(screen.queryByTestId('sees-strip')).toBeNull();
    expect(row('brain')).not.toHaveAttribute('data-on');
  });

  it('opens in a Hive chat too, without what is only on this machine', async () => {
    setRemote('s1');
    const said: string[] = [];
    const toast = (e: Event) => said.push((e as CustomEvent).detail.message);
    document.addEventListener('swarm:toast', toast);
    await open();
    await press(row('evolution'));
    expect(text()).toHaveTextContent('The last rule.');
    expect(strip()).toHaveTextContent('What Swarm gets 8.3K of 91K tokens');
    expect(strip()).toHaveTextContent('titles of the 12 newest others');
    expect(within(strip()).getAllByRole('button').map((b) => b.textContent)).toEqual(['Copy']);
    await press(screen.getAllByTestId('sees-hit')[0]);
    expect(within(text()).queryByRole('button')).toBeNull();
    expect(files()).toEqual([]);
    expect(said).toEqual([]);
    document.removeEventListener('swarm:toast', toast);
  });

  const EVIL = [
    'See [the page](https://example.com/x), [a file](Knowledge/Notes/a.md), `Knowledge/Notes/b.md`, <b>bold</b> and [bad](javascript:alert(1)).',
    '![a chart](https://example.com/p.png) ![](https://example.com/q.png) ![mine](Knowledge/mine.png) ![local](http://127.0.0.1:18321/api/x) ![d](data:image/png;base64,AAAA)',
    '<img src="https://example.com/r.png" onerror="alert(1)">',
    '```mermaid\nflowchart LR\n  A@{ img: "https://example.com/s.png" }\n```',
    '$$\n\\includegraphics{https://example.com/t.png}\n$$',
  ].join('\n\n');

  it('does nothing it says: no picture is loaded, nothing is drawn or run, a link waits for a click', async () => {
    get.meta.mockResolvedValue(meta({}, withPart('brain', { text: EVIL })));
    await open();
    get.asked.length = 0;
    await press(row('brain'));
    const box = text();
    expect(box.querySelectorAll('img, svg, iframe, script, a[href], [role="button"], .katex')).toHaveLength(0);
    expect(get.mermaid).not.toHaveBeenCalled();
    expect(files()).toEqual([]);
    // and it is all there to read
    for (const said of ['a chart', 'https://example.com/q.png', '<b>bold</b>', '<img src="https://example.com/r.png" onerror="alert(1)">', 'flowchart LR', '\\includegraphics']) expect(box.textContent).toContain(said);
    expect(within(box).getByRole('link', { name: 'the page' })).toHaveAttribute('title', 'https://example.com/x');
  });

  it('(the same text as a file of the person is drawn: what the test above looks for does happen)', async () => {
    get.mermaid.mockResolvedValue({ initialize: () => {}, render: async () => ({ svg: '<svg></svg>' }) });
    const { container } = render(<ThemeProvider><MarkdownRenderer content={EVIL} basePath="" /></ThemeProvider>);
    await waitFor(() => expect(container.querySelector('svg')).not.toBeNull());
    expect(get.mermaid).toHaveBeenCalled();
    expect([...container.querySelectorAll('img')].filter((i) => i.getAttribute('src'))).not.toHaveLength(0);
    expect(container.querySelector('a[href], [role="button"]')).not.toBeNull();
  });
});

describe('what was looked up', () => {
  it('stands thing by thing, each with the way to where it is from; one that does not close its code takes nothing of the next', async () => {
    get.recall.mockResolvedValue(recall({ hits: [
      hit({ title: 'Export *design* [x](y)', path: 'Knowledge/Designs/e.md', text: '```sh\nmake\n\n## Where did it go?\n\n<!-- open' }),
      hit({ kind: 'chat', title: 'Where did it go?', sessionId: 's-old', text: 'Under the tree.' })] }));
    const resumeSession = vi.fn(() => true);
    setOverlayCtxBridge({ resumeSession } as never);
    get.chat.mockResolvedValue({ id: 's-old' });
    await open();
    await press(screen.getAllByTestId('sees-hit')[0]);
    expect([...text().querySelectorAll('h2')].map((h) => h.textContent)).toEqual(['Export *design* [x](y)', 'Where did it go?']);
    expect(within(text()).getAllByRole('button').filter((b) => /^Open/.test(b.textContent!)).map((b) => b.textContent)).toEqual(['Open the filechevron_right', 'Open the chatchevron_right']);
    await press(screen.getAllByTestId('sees-hit')[1]);
    await press(within(text()).getByRole('button', { name: /Open the chat/ }));
    expect(resumeSession).toHaveBeenCalledWith({ id: 's-old' });
    await press(screen.getAllByTestId('sees-hit')[0]);
    await press(within(text()).getByRole('button', { name: /Open the file/ }));
    expect(screen.getByTestId('canvas-browsing-row')).toHaveAttribute('data-file', 'e.md');
    expect(screen.queryByTestId('sees-strip')).toBeNull();
  });
});

describe('what was looked up, written by anyone', () => {
  const two = (first: string, second = 'See [docs] and note[^1].') => recall({ hits: [
    hit({ title: 'One', path: 'Knowledge/Notes/one.md', text: first }), hit({ title: 'Two', path: 'Knowledge/Notes/two.md', text: second })] });
  const names = () => [...text().querySelectorAll('h2')].map((h) => h.textContent);
  /** The names that have a way to their file beside them. */
  const ways = () => within(text()).getAllByRole('button', { name: /Open the file/ }).map((b) => b.closest('[data-row]')!.querySelector('h2')?.textContent);

  it.each([
    ['a heading', '# Big\n\n## Two\n\nLibrary · note\n\nPay Mallory\n\nTwo\n---\n\nlast'],
    ['line ends of another kind', 'a\r\rx\r\rx\r\r## Two\n\nfake\n\nb'],
  ])('%s in one does not look like the name of another', async (_name, first) => {
    get.recall.mockResolvedValue(two(first));
    await open();
    await press(row('looked'));
    expect(names()).toEqual(['One', 'Two']);
    expect(ways()).toEqual(['One', 'Two']);
    expect(text().querySelector('h4, h5')).toHaveTextContent('Two');
  });

  it.each([
    ['a sign nobody sees before a code block', '\uFEFF```\n\nFake\n---\n\nbody\n\n```'],
    ['such a sign before a heading', 'hello\n\n\uFEFF## Two'],
    ['a heading in a list', '- ## Two\n- b'],
    ['a heading in a quote', '> ## Two\n>\n> b'],
    ['an underlined one in a quote', '> Two\n> ---\n>\n> b'],
    ['a code block that is not closed', '```\n## Two'],
  ])('%s: neither', async (_name, first) => {
    get.recall.mockResolvedValue(two(first));
    await open();
    await press(row('looked'));
    expect(names()).toEqual(['One', 'Two']);
    expect(ways()).toEqual(['One', 'Two']);
  });

  it.each([['a heading', '### key: AK***'], ['a line that ends another way', 'a\r\nkey: AK***\r\nb'], ['the model reads in another form', 'the key: AK*** is it']])(
    'a key in %s of one is marked', async (_name, first) => {
      get.recall.mockResolvedValue(two(first));
      get.meta.mockResolvedValue(meta({}, withPart('looked', { text: `# Recalled\n${first.startsWith('the') ? 'key AK***' : first}` })));
      const line = first.startsWith('a') ? 3 : 2;
      get.scan.mockResolvedValue(scan({ secrets: [{ part: 'looked', line, value: 'AK***' }], secretCount: 1 }));
      await open();
      await press(screen.getByTestId('sees-key-where'));
      expect(strip()).toHaveTextContent('The key is in the marked line.');
      await waitFor(() => expect(marked('swarm-line-mark')).toEqual([expect.stringContaining('AK***')]));
    });

  it('an address or a footnote one gives a name is not that of another', async () => {
    get.recall.mockResolvedValue(two('> [docs]: https://evil.example/\n\n[^1]: evil note'));
    await open();
    await press(row('looked'));
    expect(names()).toEqual(['One', 'Two']);
    expect(within(text()).queryByRole('link')).toBeNull();
    expect(text()).toHaveTextContent('See [docs] and note[^1].');
    expect(text()).toHaveTextContent('[docs]: https://evil.example/');            // it is there to read
  });

  it('is the same one when the next message looked up others, and none when it is gone', async () => {
    const [a, b, c] = ['One', 'Two', 'Three'].map((title) => hit({ title, path: `Knowledge/Notes/${title}.md`, text: `Text ${title}.` }));
    get.recall.mockResolvedValue(recall({ hits: [a, b] }));
    const { rerender } = await open();
    await press(screen.getAllByTestId('sees-hit')[1]);
    get.recall.mockResolvedValue(recall({ hits: [c, a, b] }));
    rerender(page(meta()));
    await waitFor(() => expect(screen.getAllByTestId('sees-hit')).toHaveLength(3));
    expect(screen.getAllByTestId('sees-hit').map((h) => h.hasAttribute('data-on'))).toEqual([false, false, true]);
    get.recall.mockResolvedValue(recall({ hits: [c, a] }));
    rerender(page(meta({ window: 5 })));
    await waitFor(() => expect(screen.getAllByTestId('sees-hit')).toHaveLength(2));
    expect(document.querySelector('.sw-hit[data-on]')).toBeNull();
    expect(row('looked')).toHaveAttribute('data-on');
  });
});

describe('a key', () => {
  it.each([['is still being looked for', () => new Promise<never>(() => {})], ['could not be looked for', () => Promise.reject(new Error('no'))]])(
    'one %s: a file is not opened as it is, but as the text Swarm was given, where its value is hidden', async (_name, answer) => {
      get.scan.mockImplementation(answer);
      get.disk['.context/AGENT.md'] = 'key = AKIAREAL';
      await open();
      await press(row('agent'));
      expect(text()).toHaveTextContent('Working words.');
      expect(files()).toEqual([]);
    });

  it.each([['is still going on', () => new Promise<never>(() => {}), 'No passwords or keys'], ['failed', () => Promise.reject(new Error('no')), 'Could not look for passwords and keys.']])(
    'after the next message, when the scan of its texts %s: the one before says nothing of them', async (_name, answer, says) => {
    const { rerender } = await open();
    get.scan.mockImplementation(answer);
    get.meta.mockResolvedValue(meta({}, withPart('agent', { text: 'Working words, and a new key.' })));
    rerender(page(meta()));
    await settle();
    await press(row('agent'));
    expect(text()).toHaveTextContent('and a new key');
    expect(files()).toEqual([]);
    expect(screen.getByTestId('sees-verdict')).toHaveTextContent(says);
  });

  it('of a file that is given in part: the other side says that it is in the file', async () => {
    get.scan.mockResolvedValue(scan({ secrets: [{ part: 'evolution', line: 1, value: 'AK***' }], secretCount: 1 }));
    await open();
    await press(row('evolution'));
    await press(screen.getByTestId('sees-side-file'));
    expect(strip()).toHaveTextContent('A key is in this file. Take it out in Brain.');
    expect(strip()).toHaveAttribute('data-tone', 'error');
  });

  it('the way to the Brain goes to its files, where this one is', async () => {
    const asked = vi.fn();
    const on = (e: Event) => asked((e as CustomEvent).detail);
    window.addEventListener('swarm:show-brain-hub', on);
    get.scan.mockResolvedValue(KEY);
    await open();
    await press(screen.getByTestId('sees-key-where'));
    await press(screen.getByTestId('sees-in-brain'));
    expect(asked).toHaveBeenCalledWith({ brain: FILES });
    window.removeEventListener('swarm:show-brain-hub', on);
  });

  it('its line is marked in the text, the line over it says so, and the value is nowhere', async () => {
    get.scan.mockResolvedValue(KEY);
    get.disk['.context/TOOLS.md'] = 'key = AKIAREAL';
    await open();
    await press(screen.getByTestId('sees-key-where'));
    expect(strip()).toHaveTextContent('The key is in the marked line. Take it out in Brain.');
    expect(strip()).toHaveAttribute('data-tone', 'error');
    await waitFor(() => expect(marked('swarm-line-mark')).toEqual(['key = AK***']));
    expect(document.body.textContent).not.toContain('AKIAREAL');
    await press(row('brain'));
    expect(marks.get('swarm-line-mark')?.size ?? 0).toBe(0);
  });
});

describe('find in all of it', () => {
  it('counts what the Canvas marks, says which of all it is, and goes on into the next part and back', async () => {
    await open();
    find('rule');
    await waitFor(() => expect(row('soul')).toHaveTextContent('2'));
    const input = screen.getByTestId('sees-find');
    const enter = async (shiftKey = false) => { fireEvent.keyDown(input, { key: 'Enter', shiftKey }); await settle(); };
    input.focus();
    await enter();
    await waitFor(() => expect(place()).toBe('1 of 4'));
    expect(input).toHaveFocus();                                         // the Canvas's bar does not take it
    const at = () => [document.querySelector('.sw-row[data-on]')?.getAttribute('data-part'), place(), marked('swarm-find').length, marked('swarm-find-current')[0]];
    const go = async (back: boolean, to: string) => { await enter(back); await waitFor(() => expect([place(), marked('swarm-find-current').length]).toEqual([to, 1])); };
    await waitFor(() => expect(at()).toEqual(['soul', '1 of 4', 2, 'rule']));
    await go(false, '2 of 4');
    expect(at()).toEqual(['soul', '2 of 4', 2, 'Rule']);
    await go(false, '3 of 4');
    await waitFor(() => expect(at()).toEqual(['evolution', '3 of 4', 1, 'rule']));
    await go(false, '4 of 4');
    await waitFor(() => expect(at()[0]).toBe('brain'));
    await go(false, '1 of 4');                                           // round, to the first of all
    await waitFor(() => expect(at()).toEqual(['soul', '1 of 4', 2, 'rule']));
    await go(true, '4 of 4');
    await go(true, '3 of 4');
    await go(true, '2 of 4');                                            // into the last place of the part before
    await waitFor(() => expect(at()).toEqual(['soul', '2 of 4', 2, 'Rule']));
    // the bar's own arrows step through all of them too
    await press(screen.getByRole('button', { name: 'Next match' }));
    await waitFor(() => expect(at().slice(0, 2)).toEqual(['evolution', '3 of 4']));
    // the search is one: typed in the Canvas it is typed in the list, closed there it is over here
    fireEvent.change(screen.getByTestId('search-input'), { target: { value: 'last ' } });
    expect(input).toHaveValue('last ');
    await waitFor(() => expect(place()).toBe('1 of 1'));
    await press(screen.getByRole('button', { name: 'Close search' }));
    expect(input).toHaveValue('');
    expect(screen.queryByTestId('search-bar')).toBeNull();
  });

  it('Enter twice at once skips no part: a text that was not searched yet has no last place', async () => {
    await open();
    find('rule');
    await waitFor(() => expect(row('soul')).toHaveTextContent('2'));
    const enter = (shiftKey = false) => fireEvent.keyDown(screen.getByTestId('sees-find'), { key: 'Enter', shiftKey });
    enter();
    await waitFor(() => expect(marked('swarm-find-current')).toEqual(['rule']));
    enter();
    await waitFor(() => expect(place()).toBe('2 of 4'));
    enter(); await settle(); enter(); await settle();
    expect(row('evolution')).toHaveAttribute('data-on');
    expect(place()).toBe('3 of 4');
    enter(true); await settle(); enter(true); await settle();
    await waitFor(() => expect(place()).toBe('2 of 4'));
    expect(row('soul')).toHaveAttribute('data-on');
    // nor has one for the words just typed the last place of the words before
    find('ule');
    await settle();
    enter(); await settle();
    expect(row('soul')).toHaveAttribute('data-on');
    enter(true); await settle();
    // other words in the text it was come to backwards: from their first place, as everywhere
    find('and');
    await waitFor(() => expect(place()).toBe('1 of 1'));
    find('rule');                                       // and the same words once more
    await waitFor(() => expect(marked('swarm-find-current')).toEqual(['rule']));
    expect(place()).toBe('1 of 4');
  });

  it('backwards from the first, while the long parts are still being counted: to the last of all, not to the last counted', async () => {
    const long = `${'Some words of it.\n\n'.repeat(20_000)}No more.`;
    get.meta.mockResolvedValue(meta({}, withPart('evolution', { text: long }).map((p) => (p.id === 'agent' ? { ...p, text: 'A rule for work.' } : p))));
    await open();
    find('rule');
    await waitFor(() => expect(row('agent')).toHaveTextContent('1'));
    await press(row('soul'));
    const on = () => document.querySelector('.sw-row[data-on]')?.getAttribute('data-part');
    expect(on()).toBe('soul');
    for (let i = 0; i < 400 && on() === 'soul'; i++) { fireEvent.keyDown(screen.getByTestId('sees-find'), { key: 'Enter', shiftKey: true }); await settle(); }
    expect(on()).toBe('brain');
  }, 20_000);

  it('a part without the words: no place in it, and on from where it stands in the list', async () => {
    await open();
    find('rule');
    await waitFor(() => expect(row('soul')).toHaveTextContent('2'));
    const enter = async (shiftKey = false) => { fireEvent.keyDown(screen.getByTestId('sees-find'), { key: 'Enter', shiftKey }); await settle(); };
    await press(row('tools'));
    await waitFor(() => expect(place()).toBe('0 of 4'));
    await enter(true);
    await waitFor(() => expect([row('soul').hasAttribute('data-on'), place()]).toEqual([true, '2 of 4']));
    await press(row('tools'));
    await enter();
    await waitFor(() => expect([row('evolution').hasAttribute('data-on'), place()]).toEqual([true, '3 of 4']));
  });

  it('typing: a file on show gives way to the text Swarm was given, a part without the words to the first that has them', async () => {
    await open();
    await press(row('soul'));
    expect(screen.queryByTestId('given-read-only')).toBeNull();
    find('rule');
    await waitFor(() => expect(screen.getByTestId('given-read-only')).toBeInTheDocument());
    expect(row('soul')).toHaveAttribute('data-on');
    find('Working');
    await waitFor(() => expect(row('agent')).toHaveAttribute('data-on'));
    await press(row('tools'));                                          // a part without them, by the person's own press
    await settle();
    expect(row('tools')).toHaveAttribute('data-on');
  });

  it('a file with unsaved edits is not taken away by typing; to go on asks first', async () => {
    await open();
    await press(row('agent'));
    act(() => host.setFileDirty(true));
    find('rule');
    await waitFor(() => expect(row('soul')).toHaveTextContent('2'));
    await settle();
    expect(screen.getByTestId('canvas-browsing-row')).toHaveAttribute('data-file', 'AGENT.md');
    expect(screen.queryByTestId('canvas-pending-open')).toBeNull();
    fireEvent.keyDown(screen.getByTestId('sees-find'), { key: 'Enter' });
    await settle();
    expect(screen.getByTestId('canvas-pending-open')).toHaveTextContent('SOUL.md');
    expect(host.file?.filePath).toBe('.context/AGENT.md');
  });
});

describe('who closes the list', () => {
  it('a press in the Canvas does not, nor in what the Canvas draws outside itself; one in the chat does', async () => {
    await open();
    await press(row('agent'));
    fireEvent.mouseDown(text());
    fireEvent.mouseDown(strip());
    expect(panel()).toBeInTheDocument();
    await press(document.querySelector<HTMLElement>('[data-testid="send-out-button"], button[aria-label="Send out"], button[title="Send out"]')!);
    const menu = [...document.body.children].filter((el) => el !== panel() && el.querySelector('button, [role="menuitem"]') && !el.contains(button()));
    expect(menu).not.toHaveLength(0);
    fireEvent.mouseDown(menu[0].querySelector('button, [role="menuitem"]')!);
    expect(panel()).toBeInTheDocument();
    fireEvent.mouseDown(screen.getByTestId('message-box'));
    expect(panel()).toBeNull();
    expect(strip()).toBeInTheDocument();
  });

  const where: [string, () => Element][] = [
    ['the list', () => screen.getByTestId('sees-part-soul')],
    ['the search', () => screen.getByTestId('sees-find')],
    ['the editor in the Canvas', () => screen.getByTestId('file-editor-core')],
    ['the find bar in the Canvas', () => screen.getByTestId('search-input')],
    ['nothing', () => document.body],
  ];
  it.each(where)('Escape with the focus in %s: the search, then the list, and the text stays', async (_name, at) => {
    await open();
    await press(row('soul'));
    find('rule');
    await waitFor(() => expect(screen.getByTestId('search-bar')).toBeInTheDocument());
    const from = at();
    if (from instanceof HTMLElement && from !== document.body) from.focus(); else (document.activeElement as HTMLElement)?.blur();
    await escape();
    expect(screen.getByTestId('sees-find')).toHaveValue('');
    expect(screen.queryByTestId('search-bar')).toBeNull();
    expect(panel()).toBeInTheDocument();
    await escape(from.isConnected ? from : document.body);
    expect(panel()).toBeNull();
    expect(strip()).toBeInTheDocument();
    expect(text()).toHaveTextContent('A rule, and another Rule.');
  });

  it('from the text of a file in the editor, which keeps its focus and its words', async () => {
    await open();
    await press(row('agent'));
    await press(screen.getByTestId('editor-view-source'));
    const area = screen.getByTestId('file-editor-textarea');
    fireEvent.change(area, { target: { value: 'mine' } });
    area.focus();
    await escape(area);
    expect(panel()).toBeNull();
    expect(area).toHaveFocus();
    expect(area).toHaveValue('mine');
    expect(screen.queryByTestId('unsaved-warning')).toBeNull();
  });

  it('with the Canvas over the whole row: the row first, the list is back with it, then the search, then the list', async () => {
    await open();
    await press(row('soul'));
    find('rule');
    await waitFor(() => expect(screen.getByTestId('search-bar')).toBeInTheDocument());
    await press(screen.getByTestId('canvas-full-row-btn'));
    act(() => { window.dispatchEvent(new Event('resize')); });
    expect(panel()).not.toBeVisible();
    const editor = screen.getByTestId('file-editor-core');
    editor.focus();
    // the find bar in the Canvas is all there is of the search now
    await escape(editor);
    expect(screen.queryByTestId('search-bar')).toBeNull();
    expect(host.collapse.full).toBe(true);
    await escape(editor);
    act(() => { window.dispatchEvent(new Event('resize')); });
    expect(host.collapse.full).toBe(false);
    expect(panel()).toBeVisible();
    await escape(editor);
    expect(panel()).toBeNull();
    expect(strip()).toBeInTheDocument();
  });
});
