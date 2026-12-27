/**
 * FileViewer — saving never writes over a version the person has not seen, and a save
 * leaves them where they were.
 *
 * Bugs: a save refused because the file had changed quietly took the newer revision, so
 * the next press of Save overwrote the agent's version; a save of a Markdown file threw
 * the person from Edit back to the preview and dropped what they typed while it ran.
 *
 * Uses the REAL FileEditorCore over a small disk that checks revisions like the backend.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, act } from '@testing-library/react';
import FileViewer from '../FileViewer';
import { ToastContext } from '../../../contexts/ToastContext';

let disk: string | null = ''; // null: no such file
let hold: Promise<void> | null = null;
let refuse: Error | null = null;
const rev = (s: string | null) => (s === null ? '' : `rev(${s})`);
vi.mock('../../../services/api', () => ({
  default: {
    get: vi.fn(async (url: string) => {
      if (url === '/workspace/file' && disk === null) throw Object.assign(new Error('not found'), { statusCode: 404 });
      if (url === '/workspace/file') return { data: { content: disk, revision: rev(disk), encoding: 'utf-8', size: disk!.length, readonly: false } };
      if (url === '/workspace/file/committed') return { data: { content: '' } };
      return { data: {} };
    }),
    put: vi.fn(async (_url: string, body: { content: string; expected_revision?: string }) => {
      if (hold) await hold;
      if (refuse) throw refuse;
      if (body.expected_revision !== rev(disk)) throw Object.assign(new Error('changed_on_disk'), { statusCode: 409, detail: 'changed_on_disk' });
      disk = body.content;
      return { data: { revision: rev(disk) } };
    }),
  },
}));

beforeEach(() => { disk = 'v1'; hold = null; refuse = null; vi.spyOn(console, 'error').mockImplementation(() => {}); });

const box = () => screen.getByTestId('file-editor-textarea') as HTMLTextAreaElement;
const type = (value: string) => fireEvent.change(box(), { target: { value } });
const save = () => fireEvent.click(screen.getByTestId('file-editor-save'));
async function open(name = 'a.txt', onDirtyChange = vi.fn()) {
  render(<FileViewer initialFile={{ filePath: `/ws/${name}`, fileName: name }} onClose={vi.fn()} variant="panel" onDirtyChange={onDirtyChange} />);
  await screen.findByTestId('editor-panel-bar');
  return onDirtyChange;
}
const editView = () => fireEvent.click(screen.getAllByRole('radio').find((r) => /source|edit/i.test(r.textContent ?? ''))!);
async function refusedSave() {
  await open();
  type('mine');
  disk = 'agent wrote this';
  save();
  await screen.findByTestId('unsaved-warning-overwrite');
}

describe('a save over a file that changed on disk', () => {
  it('is refused, and pressing Save again is refused again', async () => {
    await refusedSave();
    fireEvent.click(screen.getByTestId('unsaved-warning-continue'));
    expect(box().value).toBe('mine');
    save();
    await screen.findByTestId('unsaved-warning-overwrite');
    expect(disk).toBe('agent wrote this');
  });

  it('writes the person\'s text only when they say so', async () => {
    await refusedSave();
    fireEvent.click(screen.getByTestId('unsaved-warning-overwrite'));
    await waitFor(() => expect(disk).toBe('mine'));
    expect(screen.queryByTestId('unsaved-warning-overwrite')).toBeNull();
  });

  it('"Save mine anyway" covers the version they were told about, not one after it', async () => {
    await refusedSave();
    disk = 'and once more';
    fireEvent.click(screen.getByTestId('unsaved-warning-overwrite'));
    await screen.findByTestId('unsaved-warning-overwrite');
    expect(disk).toBe('and once more');
  });

  it('taking the disk version makes the next save a normal one', async () => {
    await refusedSave();
    fireEvent.click(screen.getByTestId('unsaved-warning-discard'));
    await waitFor(() => expect(box().value).toBe('agent wrote this'));
    type('agent wrote this, fixed');
    save();
    await waitFor(() => expect(disk).toBe('agent wrote this, fixed'));
  });
});

describe('a file deleted or moved while it was edited', () => {
  it('is named so, offers no disk version, and can be saved again', async () => {
    await open();
    type('mine');
    disk = null;
    save();
    fireEvent.click(await screen.findByText('Save It Again'));
    await waitFor(() => expect(disk).toBe('mine'));
    expect(screen.queryByTestId('unsaved-warning-discard')).toBeNull();
  });
});

describe('two saves, the second before the first is answered', () => {
  it('run one after the other, and what is typed meanwhile stays', async () => {
    const onDirtyChange = await open('a.md');
    editView();
    const gates: Array<() => void> = [];
    const gate = () => { hold = new Promise((r) => { gates.push(r); }); };
    gate();
    type('first');
    fireEvent.keyDown(box(), { key: 's', metaKey: true });
    type('second');
    fireEvent.keyDown(box(), { key: 's', metaKey: true });
    // the first is answered and React renders before the second is
    await act(async () => { const go = gates[0]; gate(); go(); await new Promise((r) => setTimeout(r, 20)); });
    expect(disk).toBe('first');
    expect(box().value).toBe('second');
    type('third');
    await act(async () => { gates[1](); await new Promise((r) => setTimeout(r, 20)); });
    expect(disk).toBe('second');
    expect(box().value).toBe('third');
    expect(onDirtyChange).toHaveBeenLastCalledWith(true);
    expect(screen.queryByTestId('unsaved-warning-overwrite')).toBeNull();
    hold = null;
    save();
    await waitFor(() => expect(disk).toBe('third'));
  });
});

describe('a save that fails for another reason', () => {
  it('says why, and keeps the text unsaved', async () => {
    const addToast = vi.fn();
    render(
      <ToastContext.Provider value={{ addToast } as never}>
        <FileViewer initialFile={{ filePath: '/ws/a.txt', fileName: 'a.txt' }} onClose={vi.fn()} variant="panel" />
      </ToastContext.Provider>,
    );
    await screen.findByTestId('editor-panel-bar');
    type('mine');
    refuse = Object.assign(new Error('Reword "x".'), { statusCode: 409, detail: 'binary file, not overwritten' });
    save();
    await waitFor(() => expect(addToast).toHaveBeenCalledWith(expect.objectContaining({
      severity: 'error', message: 'Not saved: Reword "x".',
    })));
    expect(screen.queryByTestId('unsaved-warning-overwrite')).toBeNull();
    expect(screen.getByTestId('file-editor-save')).toBeTruthy();
    expect(box().value).toBe('mine');
  });
});

describe('after the editor reloads by itself', () => {
  it('a save is checked against the version now shown', async () => {
    await open();
    disk = 'v2';
    act(() => { window.dispatchEvent(new CustomEvent('swarm:file-changed', { detail: { path: '/ws/a.txt', operation: 'written' } })); });
    await waitFor(() => expect(box().value).toBe('v2'), { timeout: 4000 });
    type('v2 mine');
    save();
    await waitFor(() => expect(disk).toBe('v2 mine'));
  });

  it('the file shown again later is the version its revision names', async () => {
    const file = { filePath: '/ws/a.md', fileName: 'a.md' };
    const props = { onClose: vi.fn(), variant: 'panel' as const };
    const { rerender } = render(<FileViewer initialFile={file} {...props} />);
    await screen.findByTestId('editor-panel-bar');
    editView();
    disk = 'v2';
    act(() => { window.dispatchEvent(new CustomEvent('swarm:file-changed', { detail: { path: '/ws/a.md', operation: 'written' } })); });
    await waitFor(() => expect(box().value).toBe('v2'), { timeout: 4000 });
    // the parent handing the reloaded text back is not another file: still in Edit
    type('v2 typed');
    expect(box().value).toBe('v2 typed');
    rerender(<FileViewer initialFile={undefined} {...props} />); // a chat tab without a Canvas file
    rerender(<FileViewer initialFile={{ ...file }} {...props} />);
    await screen.findByTestId('editor-panel-bar');
    editView();
    expect(box().value).toBe('v2');
  });

  it('a disk copy equal to the text in the editor leaves nothing to save', async () => {
    await open();
    type('same');
    disk = 'same';
    save();
    fireEvent.click(await screen.findByTestId('unsaved-warning-discard'));
    await waitFor(() => expect(screen.queryByTestId('file-editor-save')).toBeNull());
  });
});

describe('a save leaves the person where they were', () => {
  it('a Markdown file stays in Edit', async () => {
    await open('a.md');
    editView();
    type('# new');
    save();
    await waitFor(() => expect(disk).toBe('# new'));
    await waitFor(() => expect(screen.queryByTestId('file-editor-save')).toBeNull());
    expect(box().value).toBe('# new');
  });

  it('text typed while the save runs stays, and stays unsaved', async () => {
    const onDirtyChange = await open();
    let release = () => {};
    hold = new Promise((r) => { release = r; });
    type('first');
    save();
    type('first and more');
    await act(async () => { release(); await hold; });
    await waitFor(() => expect(disk).toBe('first'));
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(true));
    expect(box().value).toBe('first and more');
  });
});
