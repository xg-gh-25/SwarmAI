/**
 * What is placed or dragged by a pointer or a rect stands right at an app zoom other than 100%:
 * the menus of the file trees, the bee of the runs list, the terminal's height, the expanded
 * message box. (The panel "What Swarm sees" has its own test beside it, and so have the id's
 * tooltip, the chat's reading place, the picture's pan and the welcome bee.)
 *
 * Client px are what a pointer event, a rect and window.innerWidth are in; a style is in CSS
 * px. At zoom 1.25 a pointer at 500 is at `left: 400px`.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { atAppZoom } from './helpers/appZoom';
import { APP_ZOOM_EVENT, menuAt } from '../utils/layoutViewport';
import { RowMenu } from '../components/workspace-explorer/RowMenu';
import FileContextMenu from '../components/workspace-explorer/FileContextMenu';
import TreeNodeRow from '../components/workspace-explorer/TreeNodeRow';
import { flyBee } from '../components/swarm-out/list/useListMotion';
import TerminalPanel from '../components/terminal/TerminalPanel';
import { TerminalProvider } from '../contexts/TerminalContext';
import { ChatInput } from '../pages/chat/components/ChatInput';

vi.mock('../services/api', () => ({ default: { get: vi.fn(async () => ({ data: {} })), post: vi.fn(async () => ({ data: {} })) } }));
vi.mock('../components/terminal/TerminalTab', () => ({ TerminalTab: () => null }));

let back = () => {};
beforeEach(() => {
  back = atAppZoom(1.25);
  vi.stubGlobal('innerWidth', 1000);      // 800 CSS px
  vi.stubGlobal('innerHeight', 750);      // 600 CSS px
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(200);
  // the question before a delete is higher than the menu it replaces
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: HTMLElement) { return this.dataset.testid === 'delete-confirm-dialog' ? 150 : 100; });
});
afterEach(() => { back(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const rect = (left: number, top: number, width = 20, height = 20) =>
  ({ left, top, right: left + width, bottom: top + height, width, height, x: left, y: top, toJSON: () => ({}) }) as DOMRect;

describe('the menus of the file trees', () => {
  it('stand at the pointer, and inside the window', () => {
    const el = document.createElement('div');
    expect(menuAt(el, 500, 250)).toEqual({ left: 400, top: 200, maxHeight: 584 });
    expect(menuAt(el, 990, 740)).toEqual({ left: 800 - 200 - 8, top: 600 - 100 - 8, maxHeight: 584 });
    expect(menuAt(el, 0, 0)).toMatchObject({ left: 8, top: 8 });
  });

  it('a repository row, and a file: both use it, the question before a delete too', () => {
    const { unmount } = render(<RowMenu x={500} y={250} label="Row" items={[{ key: 'a', label: 'Open', onSelect: () => {} }]} onClose={() => {}} />);
    expect(screen.getByRole('menu').style).toMatchObject({ left: '400px', top: '200px' });
    // the zoom changes under it: still at the pointer
    back(); back = atAppZoom(1);
    act(() => { window.dispatchEvent(new Event(APP_ZOOM_EVENT)); });
    expect(screen.getByRole('menu').style).toMatchObject({ left: '500px', top: '250px' });
    back(); back = atAppZoom(1.25);
    unmount();
    const item = { id: 'a.md', name: 'a.md', type: 'file', path: 'a.md', workspaceId: 'w', workspaceName: 'W' } as never;
    render(<FileContextMenu item={item} x={990} y={740} onClose={() => {}} onDelete={() => {}} />);
    expect(screen.getByTestId('file-context-menu').style).toMatchObject({ left: '592px', top: '492px' });
    fireEvent.click(screen.getByTestId('context-menu-delete'));
    expect(screen.getByTestId('delete-confirm-dialog').style).toMatchObject({ left: '592px', top: '442px' });
  });

  it('opened by the keyboard, a row gives the pointer position of its middle', () => {
    const opened = vi.fn();
    render(<TreeNodeRow node={{ name: 'a.md', path: 'a.md', type: 'file' } as never} depth={0} isExpanded={false} isSelected isMatched={false}
      onToggle={() => {}} onSelect={() => {}} onContextMenu={opened} style={{}} />);
    const row = screen.getByRole('treeitem');
    row.getBoundingClientRect = () => rect(100, 200, 300, 20);
    fireEvent.keyDown(row, { key: 'F10', shiftKey: true });
    expect(opened.mock.calls[0][0]).toMatchObject({ clientX: 250, clientY: 210 });
  });
});

it('the bee flies from the one row to the other', () => {
  const frames: Keyframe[][] = [];
  const own = (HTMLElement.prototype as { animate?: unknown }).animate;
  (HTMLElement.prototype as { animate?: unknown }).animate = (f: Keyframe[]) => { frames.push(f); return {}; };
  flyBee(rect(100, 200), rect(500, 600), document.createElement('i'));
  expect(frames[0][0].transform).toContain('translate(88px, 166px)');
  expect(frames[0][3].transform).toContain('translate(406px, 484px)');
  frames.length = 0;
  flyBee(rect(100, 200), rect(500, 751), document.createElement('i'));      // below the window
  expect(frames).toHaveLength(0);
  (HTMLElement.prototype as { animate?: unknown }).animate = own;
});

it('the terminal grows by what the pointer moved', async () => {
  localStorage.clear();
  render(<TerminalProvider><TerminalPanel /></TerminalProvider>);
  await act(async () => {});
  const height = () => parseFloat(screen.getByTestId('terminal-panel').style.height);
  const before = height();
  fireEvent.mouseDown(screen.getByTestId('terminal-resize-handle'), { clientY: 500 });
  fireEvent.mouseMove(window, { clientY: 450 });
  fireEvent.mouseUp(window);
  expect(height() - before).toBe(40);
});

describe('the expanded message box', () => {
  const box = () => document.querySelector('textarea')!;
  const show = () => render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatInput inputValue={'a\nb\nc\nd\ne'} onInputChange={() => {}} onSend={() => {}} onStop={() => {}} isStreaming={false} selectedAgentId="a"
        attachments={[]} onAddFiles={() => {}} onRemoveFile={() => {}} isProcessingFiles={false} fileError={null} canAddMore isExpanded onExpandedChange={() => {}} />
    </QueryClientProvider>);
  const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 160)); });
  beforeEach(() => {
    vi.spyOn(Element.prototype, 'scrollHeight', 'get').mockReturnValue(5000);
    vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(600);      // laid out: the same text is not measured twice
  });

  it('takes 60% of the window, and still does after the zoom changed', async () => {
    show();
    await settle();
    expect(box().style.height).toBe('360px');
    back(); back = atAppZoom(1);
    act(() => { window.dispatchEvent(new Event(APP_ZOOM_EVENT)); });
    await settle();
    expect(box().style.height).toBe('450px');
  });

  it('where CSS sizes it, too', async () => {
    vi.stubGlobal('CSS', { supports: (p: string) => p === 'field-sizing' });
    show();
    expect(box().style.maxHeight).toBe('360px');
    back(); back = atAppZoom(1);
    act(() => { window.dispatchEvent(new Event(APP_ZOOM_EVENT)); });
    await settle();
    expect(box().style.maxHeight).toBe('450px');
  });
});

// jsdom resolves no unit, so this reads the source: a box that floats takes its share of the window
// from --app-vh / --app-vw (index.css), never from vh / vw
it.each([
  'components/common/CommentPopover.tsx', 'components/common/SelectionToolbar.tsx', 'components/common/previewFind/PreviewOutline.tsx',
  'components/file-viewer/barMenu.tsx', 'components/file-viewer/pageEdit/PageEditBox.tsx', 'pages/chat/components/BackgroundWork.tsx',
  'pages/chat/components/RefTip.tsx',
])('%s is limited by the window at any zoom', (file) => {
  expect(readFileSync(join(__dirname, '..', file), 'utf8').match(/\d(?:vh|vw)\b/g)).toBeNull();
});

