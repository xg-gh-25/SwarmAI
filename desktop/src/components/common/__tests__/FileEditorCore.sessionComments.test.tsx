/**
 * FileEditorCore — its review comments in the chat session's one list
 * (services/canvasComments), next to those on other files.
 *
 * Methodology: the real editor, hook, tray and store; the api and the chat input stubbed.
 * What the list does on its own is services/__tests__/canvasComments.test.ts; the editor
 * without a session is FileEditorCore.batchReview.test.tsx.
 *
 * Questions: does the bar count and send the comments of every file; does a gutter, a
 * selection and a "Send now" comment go through the list; what becomes of comments written
 * before the tab's first message; does a file beside a page show none?
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, within, act } from '@testing-library/react';
import FileEditorCore from '../FileEditorCore';
import api from '../../../services/api';
import { noteChatSend } from '../../../services/chatSends';
import { addCanvasComment, adoptTabList, resetCanvasComments } from '../../../services/canvasComments';
import { CanvasChat } from '../../file-viewer/canvasChat';
import { pressEscape } from '../../../hooks/useLayer';
import { INJECT_CHAT_INPUT, type InjectChatInputDetail } from '../../../pages/chat/injectChatInput';

vi.mock('../../../services/api', () => ({ default: { get: vi.fn(), put: vi.fn(), post: vi.fn(), delete: vi.fn() } }));

const md = { filePath: 'docs/b.md', fileName: 'b.md', workspaceId: '', initialContent: '# Title\n\nalpha beta\ngamma\n', variant: 'panel' as const,
  onSave: vi.fn().mockResolvedValue(undefined), onClose: vi.fn() };
let injected: InjectChatInputDetail[];
let reply: InjectChatInputDetail['outcome'];
const onInject = (e: Event) => { const d = (e as CustomEvent<InjectChatInputDetail>).detail; injected.push({ ...d }); d.outcome = reply; };

beforeEach(() => {
  localStorage.clear(); sessionStorage.clear(); resetCanvasComments();
  injected = []; reply = 'sent';
  vi.mocked(api.get).mockResolvedValue({ data: {} });
  vi.mocked(api.post).mockReset().mockImplementation(async (url: string, body: unknown) => (url.endsWith('/sent')
    ? { data: { comments: (body as { ids: string[] }).ids.map((id) => ({ id, state: 'sent' })) } } : { data: {} }));
  vi.mocked(api.delete).mockReset().mockResolvedValue({ data: {} });
  window.addEventListener(INJECT_CHAT_INPUT, onInject);
});
afterEach(() => { window.removeEventListener(INJECT_CHAT_INPUT, onInject); cleanup(); resetCanvasComments(); });

const ui = (sessionId: string | null, tabId = 't1', props = {}) => (
  <CanvasChat.Provider value={{ sessionId, tabId }}><FileEditorCore {...md} {...props} /></CanvasChat.Provider>
);
function select(text: string) {
  const ta = screen.getByTestId('file-editor-textarea') as HTMLTextAreaElement;
  const at = md.initialContent.indexOf(text);
  ta.setSelectionRange(at, at + text.length);
  fireEvent.select(ta);
  fireEvent.click(screen.getByTestId('selection-comment-btn'));
}
const type = (id: string, text: string) => fireEvent.change(screen.getByTestId(id), { target: { value: text } });
const count = () => screen.queryByTestId('review-tray-count')?.getAttribute('aria-label');
const saved = () => vi.mocked(api.post).mock.calls.filter(([u]) => u === '/canvas/session/s1/comments')
  .map(([, b]) => (b as { comment: { path: string; text: string; anchor: object } }).comment);

it('the bar counts and sends the comments of every file of the session', async () => {
  render(ui('s1'));
  act(() => { addCanvasComment('s1', 'Reports/a.html', 'which market', { kind: 'block', quote: 'Revenue', element_path: 'body > p' }); });
  fireEvent.click(screen.getByTestId('review-tray-count'));
  expect(screen.getAllByTestId('review-tray-mark').map((m) => m.textContent)).toEqual(['1']);      // its number on the page
  fireEvent.click(screen.getByTestId('review-tray-count'));
  fireEvent.click(screen.getByTestId('editor-view-source'));
  select('gamma');
  type('selection-comment-input', 'drop this');
  fireEvent.click(screen.getByTestId('selection-comment-add'));
  expect(count()).toBe('2 comments');
  expect(saved()[1]).toMatchObject({ path: 'docs/b.md', text: 'drop this', anchor: { kind: 'text', quote: 'gamma', line_start: 4, line_end: 4, heading: 'Title' } });
  fireEvent.click(screen.getByTestId('review-tray-count'));
  expect(within(screen.getByTestId('review-tray-list')).getAllByTestId('review-tray-file').map((f) => f.textContent)).toEqual(['a.html', 'b.md']);
  expect(within(screen.getByTestId('review-tray-list')).getAllByTestId('review-tray-item').map((i) => i.textContent))
    .toEqual([expect.stringContaining('A part of the page'), expect.stringContaining('Line 4')]);

  fireEvent.click(screen.getByTestId('review-tray-send'));
  expect(injected).toHaveLength(1);
  expect(injected[0].text).toContain('which market');
  expect(injected[0].text).toContain('drop this');
  expect(count()).toBeUndefined();
  expect(screen.getByTestId('review-tray-going').textContent).toBe('2 going out');
  await act(async () => { noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: false }); });
  expect(screen.queryByTestId('review-tray')).toBeNull();
});

it('a gutter comment: kept with its line, changed there, sent alone, and kept when the chat has a draft', () => {
  render(ui('s1'));
  fireEvent.click(screen.getByTestId('review-mode-toggle'));
  const line = (n: number) => within(screen.getByTestId('review-gutter-line-numbers')).getAllByRole('button')[n - 1];
  fireEvent.click(line(3));
  type('comment-input', 'on three');
  fireEvent.click(screen.getByTestId('comment-submit'));
  expect(saved()[0]).toMatchObject({ text: 'on three', anchor: { kind: 'block', quote: 'alpha beta', line_start: 3 } });
  reply = 'appended';
  fireEvent.click(line(3));
  type('comment-input', 'on three, again');
  fireEvent.click(screen.getByTestId('comment-send-single'));
  expect(injected[0].text).toContain('on three, again');
  expect(count()).toBe('1 comment');                              // in the draft, not sent
  reply = 'sent';
  fireEvent.click(line(3));
  fireEvent.click(screen.getByTestId('comment-send-single'));
  expect(count()).toBeUndefined();
  expect(vi.mocked(api.delete)).not.toHaveBeenCalled();
});

it('Send now on a selection: this comment alone, the others stay', () => {
  render(ui('s1'));
  act(() => { addCanvasComment('s1', 'Reports/a.html', 'later', { kind: 'file' }); });
  fireEvent.click(screen.getByTestId('editor-view-source'));
  select('gamma');
  type('selection-comment-input', 'now please');
  fireEvent.click(screen.getByTestId('selection-comment-send'));
  expect(injected[0].text).toContain('now please');
  expect(injected[0].text).not.toContain('later');
  expect(count()).toBe('1 comment');
});

it('a framed page that takes the focus or reports Escape closes the list, but not over words being changed', async () => {
  render(<>{ui('s1')}<iframe title="page" data-testid="page" /></>);
  act(() => { addCanvasComment('s1', 'Reports/a.html', 'which market', { kind: 'file' }); });
  const list = () => screen.queryByTestId('review-tray-list');
  const taken = () => act(async () => { screen.getByTestId('page').focus(); window.dispatchEvent(new Event('blur')); await new Promise((r) => { setTimeout(r, 5); }); });
  fireEvent.click(screen.getByTestId('review-tray-count'));
  fireEvent.click(screen.getByTestId('review-tray-edit'));
  type('review-tray-edit-input', 'half typed');
  await taken();
  act(() => { pressEscape(); });
  expect((screen.getByTestId('review-tray-edit-input') as HTMLTextAreaElement).value).toBe('half typed');
  fireEvent.click(screen.getByTestId('review-tray-edit-save'));
  act(() => { pressEscape(); });
  expect(list()).toBeNull();
  fireEvent.click(screen.getByTestId('review-tray-count'));
  await taken();
  expect(list()).toBeNull();
});

describe('before the first message of a tab', () => {
  function commentWithoutSession(tab: string) {
    const r = render(ui(null, tab));
    fireEvent.click(screen.getByTestId('editor-view-source'));
    select('gamma');
    type('selection-comment-input', `from ${tab}`);
    fireEvent.click(screen.getByTestId('selection-comment-add'));
    expect(count()).toBe('1 comment');
    expect(saved()).toEqual([]);
    return r;
  }

  it('they wait in the tab\'s list, and join the session\'s when the tab gets one', async () => {
    const { rerender } = commentWithoutSession('t1');
    adoptTabList('s1', 't1');                                      // FileViewerPanel does it
    rerender(ui('s1'));
    await act(async () => {});
    expect(saved()).toMatchObject([{ path: 'docs/b.md', text: 'from t1' }]);
    expect(count()).toBe('1 comment');
  });

  it('the comments on other files are counted and sent with it', () => {
    commentWithoutSession('t1');
    act(() => { addCanvasComment('tab:t1', 'Attachments/shot.png', 'too tight', { kind: 'file' }); });
    expect(count()).toBe('2 comments');
    fireEvent.click(screen.getByTestId('review-tray-send'));
    expect(injected[0].text).toContain('from t1');
    expect(injected[0].text).toContain('too tight');
  });

  it('another tab\'s session never takes them, on the same file', () => {
    const { rerender } = commentWithoutSession('t1');
    rerender(ui('s2', 't2'));
    expect(vi.mocked(api.post)).not.toHaveBeenCalled();
    expect(count()).toBeUndefined();
    rerender(ui(null, 't1'));
    expect(count()).toBe('1 comment');
  });
});

it('a file beside a page belongs to no chat: no comments in it', () => {
  addCanvasComment('s1', 'docs/b.md', 'x', { kind: 'file' });
  render(ui('s1', 't1', { noChat: true }));
  expect(screen.queryByTestId('review-tray')).toBeNull();
});
