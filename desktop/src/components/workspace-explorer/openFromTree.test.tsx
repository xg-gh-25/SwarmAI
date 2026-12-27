/**
 * The SwarmWS tree on the Outputs page (VirtualizedTree with the real rows): a click opens a
 * file and is a switch, a double click opens it once, Enter opens it too; the open one is
 * marked, selected and brought into sight, and has the focus when the tree had it; the files are told in the order they are listed; asking Swarm about one, and a
 * terminal in a folder, happen in the chat, so the page is left.
 */
import type { ReactNode } from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TreeNode } from '../../types';

const file = (path: string): TreeNode => ({ name: path.split('/').pop()!, path, type: 'file' });
const TREE: TreeNode[] = [{ name: 'Knowledge', path: 'Knowledge', type: 'directory', children: [
  { name: 'Notes', path: 'Knowledge/Notes', type: 'directory', children: [] }, file('Knowledge/2026-12-01-old.md'), file('Knowledge/2026-12-27-new.md')] }];
const scrollToRow = vi.hoisted(() => vi.fn());
const BARE: TreeNode[] = [{ ...TREE[0], children: [] }];
vi.mock('react-window', () => ({
  List: ({ rowCount, rowComponent: Row, rowProps, listRef }: { rowCount: number; rowComponent: (p: object) => ReactNode; rowProps: object; listRef: { current: object | null } }) =>
    <div ref={(element) => { listRef.current = element && { element, scrollToRow }; }}>{Array.from({ length: rowCount }, (_, index) => <Row key={index} index={index} style={{}} ariaAttributes={{}} {...rowProps} />)}</div>,
}));
vi.mock('../../services/api', () => ({ default: { get: vi.fn(async () => ({ data: {} })) }, isApiError: () => false }));
let collapsed = false;
const toggleExpand = vi.fn(), setSelectedPath = vi.fn();
const folder = vi.hoisted(() => ({ renameItem: vi.fn(async () => {}), moveItem: vi.fn(async () => {}), trashItem: vi.fn(async () => {}) }));
vi.mock('../../services/workspace', () => ({ folderService: folder }));
vi.mock('../../contexts/ExplorerContext', async (importOriginal) => ({ ...await importOriginal<object>(),
  useTreeData: () => ({ treeData: collapsed ? BARE : TREE, refreshTree: vi.fn() }),
  useSelection: () => ({ expandedPaths: new Set(), matchedPaths: new Set(), selectedPath: null, toggleExpand, setSelectedPath, sortMode: 'default' }) }));
import { EXPLORER_ASK_ABOUT_FILE, EXPLORER_OPEN_TERMINAL } from '../../constants/explorerEvents';
import { ToastContext } from '../../contexts/ToastContext';
import VirtualizedTree from './VirtualizedTree';

const onOpenFile = vi.fn(), onShowFile = vi.fn(), onMoved = vi.fn(), onFiles = vi.fn(), onLeave = vi.fn();
const NEW = 'Knowledge/2026-12-27-new.md';
const row = (name: string) => screen.getByText(name).closest('[data-testid="tree-row"]') as HTMLElement;
const heldBy = vi.fn((_: string): string | null => null);
const addToast = vi.fn();
const tree = (openPath: string | null, active = true) => <ToastContext.Provider value={{ addToast } as never}><VirtualizedTree active={active} heldBy={heldBy} height={400} width={300} onOpenFile={onOpenFile} onShowFile={onShowFile} onMoved={onMoved} openPath={openPath} onFiles={onFiles} onLeave={onLeave} /></ToastContext.Provider>;
let again: (openPath: string | null, active?: boolean) => void;
beforeEach(() => {
  vi.clearAllMocks(); collapsed = false;
  const { rerender } = render(tree(NEW));
  again = (p, active) => rerender(tree(p, active));
});
afterEach(cleanup);

describe('the SwarmWS tree', () => {
  it('opens a file by a click or Enter, once by a double click; a folder only unfolds', () => {
    fireEvent.click(row('2026-12-27-new.md'), { detail: 1 });
    fireEvent.click(row('2026-12-27-new.md'), { detail: 2 });
    fireEvent.doubleClick(row('2026-12-27-new.md'));
    expect(onOpenFile.mock.calls).toEqual([[NEW]]);
    fireEvent.keyDown(row('2026-12-01-old.md'), { key: 'Enter' });
    expect(onOpenFile).toHaveBeenLastCalledWith('Knowledge/2026-12-01-old.md');
    fireEvent.click(row('Notes'));
    expect(toggleExpand).toHaveBeenCalledWith('Knowledge/Notes');
    expect(onOpenFile).toHaveBeenCalledTimes(2);
  });

  it('marks the open one, and tells the files as they are listed', () => {
    expect(row('2026-12-27-new.md').dataset.open).toBe('true');
    expect(row('2026-12-01-old.md').dataset.open).toBeUndefined();
    expect(onFiles).toHaveBeenLastCalledWith([NEW, 'Knowledge/2026-12-01-old.md']);
  });

  it.each([['ask-swarm', '2026-12-27-new.md', EXPLORER_ASK_ABOUT_FILE], ['open-terminal', 'Notes', EXPLORER_OPEN_TERMINAL]])('%s goes to the chat', async (item, name, event) => {
    const heard = vi.fn();
    window.addEventListener(event, heard);
    fireEvent.contextMenu(row(name));
    fireEvent.click(await screen.findByTestId(`context-menu-${item}`));
    await waitFor(() => expect(onLeave).toHaveBeenCalledTimes(1));
    expect(heard).toHaveBeenCalledTimes(1);
    window.removeEventListener(event, heard);
  });

  it('walked to another file: it is selected and in sight, and the focus goes with it when the tree had it', () => {
    const OLD = 'Knowledge/2026-12-01-old.md';
    expect(scrollToRow).toHaveBeenLastCalledWith({ index: 2, align: 'auto' });
    row('2026-12-27-new.md').focus();
    again(OLD);
    expect(setSelectedPath).toHaveBeenLastCalledWith(OLD);
    expect(scrollToRow).toHaveBeenLastCalledWith({ index: 3, align: 'auto' });
    expect(document.activeElement).toBe(row('2026-12-01-old.md'));
    const calls = scrollToRow.mock.calls.length;
    again(OLD);
    expect(scrollToRow).toHaveBeenCalledTimes(calls);
    (document.activeElement as HTMLElement).blur();
    again(NEW);
    expect(document.activeElement).toBe(document.body);
  });

  it('unfolding what the open file is in does not take the selection; a hidden tree catches up when it is shown', () => {
    collapsed = true;
    again('Knowledge/2026-12-01-old.md');
    const calls = scrollToRow.mock.calls.length;
    collapsed = false;
    again('Knowledge/2026-12-01-old.md');
    expect(scrollToRow).toHaveBeenCalledTimes(calls);
    again(NEW, false);
    expect(scrollToRow).toHaveBeenCalledTimes(calls);
    again(NEW, true);
    expect(scrollToRow).toHaveBeenLastCalledWith({ index: 2, align: 'auto' });
  });

  it('a file with unsaved edits is not renamed, moved or trashed, and the person is told why', async () => {
    heldBy.mockReturnValue('new.md');
    fireEvent.contextMenu(row('2026-12-27-new.md'));
    fireEvent.click(await screen.findByTestId('context-menu-rename'));
    const name = await screen.findByTestId('inline-rename-input');
    fireEvent.change(name, { target: { value: 'later.md' } });
    fireEvent.keyDown(name, { key: 'Enter' });
    fireEvent.drop(row('Notes'), { dataTransfer: { getData: () => NEW } });
    expect(addToast.mock.calls.map(([x]) => x.message)).toEqual(Array(2).fill('“new.md” is open here with unsaved edits. Save or discard them first.'));
    fireEvent.contextMenu(row('2026-12-27-new.md'));
    fireEvent.click(await screen.findByTestId('context-menu-delete'));
    fireEvent.click(await screen.findByTestId('delete-confirm-button'));
    expect(await screen.findByText(/unsaved edits/)).toBeInTheDocument();
    expect([folder.renameItem, folder.moveItem, folder.trashItem].map((f) => f.mock.calls.length)).toEqual([0, 0, 0]);
    heldBy.mockReturnValue(null);
  });

  it('"Open" in the menu shows the file, open or not; a renamed, moved or trashed one is told', async () => {
    fireEvent.contextMenu(row('2026-12-27-new.md'));
    fireEvent.click(await screen.findByTestId('context-menu-open'));
    expect([onShowFile.mock.calls, onOpenFile.mock.calls]).toEqual([[[NEW]], []]);
    fireEvent.contextMenu(row('2026-12-27-new.md'));
    fireEvent.click(await screen.findByTestId('context-menu-rename'));
    const name = await screen.findByTestId('inline-rename-input');
    fireEvent.change(name, { target: { value: 'later.md' } });
    fireEvent.keyDown(name, { key: 'Enter' });
    await waitFor(() => expect(onMoved).toHaveBeenLastCalledWith(NEW, 'Knowledge/later.md'));
    fireEvent.drop(row('Notes'), { dataTransfer: { getData: () => NEW } });
    await waitFor(() => expect(onMoved).toHaveBeenLastCalledWith(NEW, 'Knowledge/Notes/2026-12-27-new.md'));
    fireEvent.contextMenu(row('2026-12-27-new.md'));
    fireEvent.click(await screen.findByTestId('context-menu-delete'));
    fireEvent.click(await screen.findByTestId('delete-confirm-button'));
    await waitFor(() => expect(onMoved).toHaveBeenLastCalledWith(NEW, null));
    folder.renameItem.mockRejectedValueOnce(new Error('refused'));
    onMoved.mockClear();
    fireEvent.contextMenu(row('2026-12-27-new.md'));
    fireEvent.click(await screen.findByTestId('context-menu-rename'));
    const second = await screen.findByTestId('inline-rename-input');
    fireEvent.change(second, { target: { value: 'no.md' } });
    fireEvent.keyDown(second, { key: 'Enter' });
    await waitFor(() => expect(screen.queryByTestId('inline-rename-input')).toBeNull());
    expect(onMoved).not.toHaveBeenCalled();
  });

  it('attaching keeps the page: several can be attached', async () => {
    fireEvent.contextMenu(row('2026-12-27-new.md'));
    fireEvent.click(await screen.findByTestId('context-menu-attach'));
    expect(onLeave).not.toHaveBeenCalled();
  });
});
