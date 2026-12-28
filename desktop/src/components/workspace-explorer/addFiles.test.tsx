/**
 * Files of the computer into a folder of the tree (./addFiles, VirtualizedTree, WorkspaceExplorer):
 * the button names the folder it adds to; the picker and a drop both send every file there, one
 * after the other; a folder in a drop is said, never sent; what came in is unfolded, selected
 * and in sight; a hidden folder offers nothing and takes nothing.
 */
import type { ReactNode } from 'react';
import { act, cleanup, createEvent, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TreeNode } from '../../types';

const file = (path: string): TreeNode => ({ name: path.split('/').pop()!, path, type: 'file' });
const dir = (path: string, children: TreeNode[] | null = []): TreeNode => ({ name: path.split('/').pop()!, path, type: 'directory', children } as TreeNode);
let tree: TreeNode[];
const scrollToRow = vi.hoisted(() => vi.fn());
// every row is drawn; what was scrolled to is told by its path (TreeRows.test has the real one)
vi.mock('./TreeRows', async (importOriginal) => ({ ...await importOriginal<object>(), TreeRows: ({ count, keyOf, Row, rowProps, handle }: { count: number; keyOf: (i: number) => string; Row: (p: object) => ReactNode; rowProps: object; handle: (h: object | null) => void }) =>
  <div role="tree" ref={(el) => handle(el && { scrollToRow: (i: number) => scrollToRow(keyOf(i)) })}>{Array.from({ length: count }, (_, i) => <Row key={keyOf(i)} index={i} style={{}} {...rowProps} />)}</div> }));
const svc = vi.hoisted(() => ({ addFile: vi.fn(), createFolder: vi.fn(), renameItem: vi.fn(), getTree: vi.fn(), refreshTree: vi.fn(), expandDirectory: vi.fn(), setCachedTree: vi.fn() }));
vi.mock('../../services/workspace', () => ({ folderService: svc, workspaceService: svc }));
vi.mock('../../services/api', async (importOriginal) => ({ ...await importOriginal<object>(), default: { get: vi.fn(async () => ({ data: {} })) } }));
import { ApiError } from '../../services/api';
import { ExplorerProvider } from '../../contexts/ExplorerContext';
import { ToastContext } from '../../contexts/ToastContext';
import WorkspaceExplorer from './WorkspaceExplorer';
import { droppedFiles, folderFor } from './addFiles';
import { takesFiles } from './takesFiles';

const addToast = vi.fn();
const said = () => addToast.mock.calls.map(([o]) => [o.severity, o.message]);
const F = (name: string) => new File(['x'], name);
const row = (name: string) => screen.getByText(name).closest('[data-testid="tree-row"]') as HTMLElement;
const button = () => screen.getByTestId('explorer-add-files');
const choose = (...files: File[]) => fireEvent.change(screen.getByTestId('add-files-input'), { target: { files } });
const show = async () => {
  render(<ToastContext.Provider value={{ addToast } as never}><ExplorerProvider><WorkspaceExplorer /></ExplorerProvider></ToastContext.Provider>);
  await screen.findByText('Designs');
};
/** A drag as a browser sends it: `getAsEntry` tells a folder from a file. */
const drag = (type: 'dragOver' | 'drop', el: HTMLElement, files: File[], folders: string[] = []) => {
  const e = createEvent[type](el);
  Object.defineProperty(e, 'dataTransfer', { value: { types: ['Files'], files, dropEffect: '', getData: () => '',
    items: [...files.map((f) => ({ kind: 'file', getAsFile: () => f, webkitGetAsEntry: () => ({ isDirectory: false, name: f.name }) })),
      ...folders.map((name) => ({ kind: 'file', getAsFile: () => F(name), webkitGetAsEntry: () => ({ isDirectory: true, name }) }))] } });
  fireEvent(el, e);
  return e as unknown as { dataTransfer: { dropEffect: string } };
};

beforeEach(() => {
  vi.clearAllMocks(); localStorage.clear(); sessionStorage.clear();
  tree = [dir('Knowledge', [dir('Knowledge/Designs', [file('Knowledge/Designs/old.md')]), file('Knowledge/note.md')]), dir('Attachments'), dir('.config', [])];
  svc.getTree.mockImplementation(async () => tree); svc.refreshTree.mockImplementation(async () => tree);
  // what the backend does: the file is in the folder from then on
  svc.addFile.mockImplementation(async (folder: string, f: File) => {
    const put = (ns: TreeNode[]): TreeNode[] => ns.map((n) => (n.path === folder ? { ...n, children: [...(n.children ?? []), file(`${folder}/${f.name}`)] } : n.children ? { ...n, children: put(n.children) } : n) as TreeNode);
    tree = put(tree);
    return { path: `${folder}/${f.name}`, renamed: null, cleaned: false };
  });
});
afterEach(cleanup);

describe('the button over the tree', () => {
  it('names the folder: the selected one, the one of the selected file, else what the person gave', async () => {
    await show();
    expect(button()).toHaveTextContent('Add files to Attachments');
    fireEvent.click(row('Designs'));
    expect(button()).toHaveTextContent('Add files to Designs');
    fireEvent.click(row('note.md'));
    expect(button()).toHaveTextContent('Add files to Knowledge');
  });

  it('sends each chosen file there, then unfolds, selects and shows the first', async () => {
    await show();
    choose(F('a.pdf'), F('b.pdf'));
    await waitFor(() => expect(row('a.pdf')).toHaveAttribute('aria-selected', 'true'));
    expect(svc.addFile.mock.calls.map(([d, f]) => [d, f.name])).toEqual([['Attachments', 'a.pdf'], ['Attachments', 'b.pdf']]);
    expect(row('Attachments')).toHaveAttribute('aria-expanded', 'true');
    expect(scrollToRow).toHaveBeenCalled();
    expect(said()).toEqual([['success', 'Added 2 files to Attachments.']]);
    fireEvent.click(row('Attachments'));                       // folded by the person: it stays so
    expect(row('Attachments')).toHaveAttribute('aria-expanded', 'false');
  });

  it('says which got another name and which did not get in, with the reason the server gave; the others are in', async () => {
    svc.addFile.mockResolvedValueOnce({ path: 'Attachments/a-1.pdf', renamed: 'taken', cleaned: false })
      .mockRejectedValueOnce(new ApiError({ code: 'SERVER_ERROR', message: 'x', detail: 'An unexpected error', status: 500, data: { detail: 'No space left' } }, 500))
      .mockResolvedValueOnce({ path: 'Attachments/c_.md', renamed: 'unfit', cleaned: true });
    await show();
    choose(F('a.pdf'), F('b.pdf'), F('c?.md'));
    await waitFor(() => expect(said()).toEqual([['warning', 'Added 2 files to Attachments. There was a a.pdf already: the new one is a-1.pdf. c?.md is now called c_.md: a file cannot have that name everywhere. '
      + 'What looked like a secret, or could not be seen, was left out of c_.md. b.pdf was not added: No space left.']]));
    await waitFor(() => expect(button()).toBeEnabled());
  });
});

describe('what is shown afterwards', () => {
  it('a folder made here, and one that got another name, are selected and in sight: in a long folder they can be far away', async () => {
    const has = (...names: string[]) => { tree = [dir('Attachments', names.map((n) => dir(`Attachments/${n}`))), dir('Knowledge', [dir('Knowledge/Designs')])]; };
    has('a'); svc.createFolder.mockImplementation(async () => has('a', 'new')); svc.renameItem.mockImplementation(async () => has('a', 'other'));
    await show();
    const name = async (item: string, of: string, value: string) => {
      fireEvent.contextMenu(row(of));
      fireEvent.click(await screen.findByTestId(`context-menu-${item}`));
      const input = await screen.findByTestId('inline-rename-input');
      fireEvent.change(input, { target: { value } });
      fireEvent.keyDown(input, { key: 'Enter' });
      await waitFor(() => expect(row(value)).toHaveAttribute('aria-selected', 'true'));
      expect(scrollToRow).toHaveBeenLastCalledWith(`Attachments/${value}`);
    };
    await name('new-folder', 'Attachments', 'new');
    await name('rename', 'new', 'other');
  });

  it('a folder two levels down that was never read is read and unfolded, the file is selected; what the person folds stays folded', async () => {
    const put = () => { tree = [dir('Knowledge', [dir('Knowledge/Designs', null), file('Knowledge/note.md')]), dir('Attachments')]; };
    put();
    svc.addFile.mockResolvedValue({ path: 'Knowledge/Designs/Q/new.pdf', renamed: null, cleaned: false });
    svc.expandDirectory.mockImplementation(async (p: string) => { await new Promise((r) => { setTimeout(r, 5); });
      return p === 'Knowledge/Designs' ? [dir('Knowledge/Designs/Q', null)] : [file('Knowledge/Designs/Q/new.pdf')]; });
    await show();
    choose(F('new.pdf'));
    await waitFor(() => expect(row('new.pdf')).toHaveAttribute('aria-selected', 'true'));
    fireEvent.click(row('Designs'));
    await act(async () => { await new Promise((r) => { setTimeout(r, 20); }); });
    expect(row('Designs')).toHaveAttribute('aria-expanded', 'false');
  });

  it('the person who goes on in the tree meanwhile is not taken back', async () => {
    svc.addFile.mockResolvedValue({ path: 'Attachments/late.pdf', renamed: null, cleaned: false });
    await show();
    choose(F('late.pdf'));
    await waitFor(() => expect(row('Attachments')).toHaveAttribute('aria-expanded', 'true'));
    fireEvent.pointerDown(row('Designs'));
    tree = tree.map((n) => (n.path === 'Attachments' ? dir('Attachments', [file('Attachments/late.pdf')]) : n));
    choose(F('x'));                                                            // reads the tree again
    svc.addFile.mockRejectedValue(new Error('no'));
    await waitFor(() => expect(button()).toBeEnabled());
    expect(row('Designs')).toHaveAttribute('aria-selected', 'false');
  });
});

describe('a folder', () => {
  it('its menu adds to it; a hidden one offers none', async () => {
    await show();
    fireEvent.click(screen.getByTestId('explorer-show-hidden'));
    fireEvent.contextMenu(row('.config'));
    expect(screen.queryByTestId('context-menu-add-files')).toBeNull();
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    fireEvent.contextMenu(row('Designs'));
    fireEvent.click(screen.getByTestId('context-menu-add-files'));
    choose(F('a.pdf'));
    await waitFor(() => expect(svc.addFile).toHaveBeenCalledWith('Knowledge/Designs', expect.any(File)));
  });

  it('takes files dropped on it, not a folder', async () => {
    await show();
    expect(drag('dragOver', row('Designs'), [F('a.pdf')]).dataTransfer.dropEffect).toBe('copy');
    expect(row('Designs').className).toContain('drag-over');
    drag('drop', row('Designs'), [F('a.pdf')], ['Photos']);
    await waitFor(() => expect(said()).toEqual([['warning', 'Added 1 file to Designs. A folder cannot be added whole (Photos): choose the files in it.']]));
    expect(svc.addFile).toHaveBeenCalledTimes(1);
  });

  it('a file in it, and the head of a section, take them for the folder', async () => {
    await show();
    drag('dragOver', row('note.md'), [F('a.pdf')]);
    drag('drop', row('note.md'), [F('a.pdf')]);
    await waitFor(() => expect(svc.addFile).toHaveBeenLastCalledWith('Knowledge', expect.any(File)));
    const head = screen.getAllByTestId('section-header')[0];
    expect(drag('dragOver', head, [F('b.pdf')]).dataTransfer.dropEffect).toBe('copy');
    drag('drop', head, [F('b.pdf')]);
    await waitFor(() => expect(svc.addFile.mock.calls.map(([d, f]) => [d, f.name])).toEqual([['Knowledge', 'a.pdf'], ['Knowledge', 'b.pdf']]));
  });

  it('a hidden one takes nothing', async () => {
    await show();
    fireEvent.click(screen.getByTestId('explorer-show-hidden'));
    expect(drag('dragOver', row('.config'), [F('a')]).dataTransfer.dropEffect).toBe('');       // left to the page (useStrayDrops)
    drag('drop', row('.config'), [F('a')]);
    await act(async () => {});
    expect(svc.addFile).not.toHaveBeenCalled();
  });
});

it('where files go by default: never a hidden folder, never beside the folders', () => {
  expect(['Services', 'Services/x', '.claude/skills', 'Knowledge/.git', ''].map(takesFiles)).toEqual([false, false, false, false, false]);
  const at = [dir('Knowledge', []), file('top.json'), dir('.context', [file('.context/USER.md')])];
  expect(['Knowledge', 'top.json', '.context', '.context/USER.md', 'gone', null].map((p) => folderFor(p, at)))
    .toEqual(['Knowledge', 'Attachments', 'Attachments', 'Attachments', 'Attachments', 'Attachments']);
});

it('a drop without items is its files', () => {
  expect(droppedFiles({ files: [F('a')] } as unknown as DataTransfer).files).toHaveLength(1);
});
