/**
 * addFiles — putting files from the person's computer into a folder of the SwarmWS tree: with
 * the file picker (the button over the tree, "Add files" in a folder's menu) or by dropping
 * them on a folder. One after the other, each whole or not at all; a taken name gets a number.
 * What came in, what got another name and what did not get in is said once, at the end.
 *
 * @exports useAddFiles, folderFor, droppedFiles, DEFAULT_FOLDER
 */
import { useCallback, useContext, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { ToastContext } from '../../contexts/ToastContext';
import { folderService } from '../../services/workspace';
import type { TreeNode } from '../../types';
import { takesFiles } from './takesFiles';
import { failureReason } from './VirtualizedTree';

/** Where files go when no folder is chosen: what the person gives Swarm. */
export const DEFAULT_FOLDER = 'Attachments';

const nameOf = (path: string) => path.split('/').pop() ?? path;

function find(nodes: TreeNode[], path: string): TreeNode | undefined {
  for (const n of nodes) {
    if (n.path === path) return n;
    const in_ = n.children && path.startsWith(`${n.path}/`) ? find(n.children, path) : undefined;
    if (in_) return in_;
  }
  return undefined;
}

/** The folder the button adds to: the selected one, or the one the selected file is in. One
 *  that takes no files (./takesFiles) is no place, nor is the workspace itself. */
export function folderFor(selected: string | null, tree: TreeNode[]): string {
  const node = selected ? find(tree, selected) : undefined;
  if (!node) return DEFAULT_FOLDER;
  const folder = node.type === 'directory' ? node.path : node.path.split('/').slice(0, -1).join('/');
  return takesFiles(folder) ? folder : DEFAULT_FOLDER;
}

/** The files of a drop, and the names of the folders in it (a folder is no file). Read while the
 *  drop is handled: afterwards it is empty. */
export function droppedFiles(data: DataTransfer): { files: File[]; folders: string[] } {
  const items = Array.from(data.items ?? []).filter((i) => i.kind === 'file');
  if (!items.length) return { files: Array.from(data.files ?? []), folders: [] };
  const files: File[] = [], folders: string[] = [];
  for (const i of items) {
    const entry = i.webkitGetAsEntry?.();
    if (entry?.isDirectory) { folders.push(entry.name); continue; }
    const file = i.getAsFile();
    if (file) files.push(file);
  }
  return { files, folders };
}

export interface AddFiles {
  /** Ask for files, then add them to *folder*. */
  pick: (folder: string) => void;
  drop: (folder: string, data: DataTransfer) => void;
  busy: boolean;
  /** the file picker, to be rendered once */
  input: ReactNode;
}

/** `onAdded`: the paths of what came in, in order. */
export function useAddFiles(onAdded: (paths: string[]) => void): AddFiles {
  const { t } = useTranslation();
  const toast = useContext(ToastContext)?.addToast;
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const into = useRef(DEFAULT_FOLDER);
  // a second lot waits for the first: two at once could not be told apart in what is said
  const line = useRef<Promise<void>>(Promise.resolve());

  const add = useCallback(async (folder: string, files: File[], folders: string[]) => {
    const added: string[] = [], renamed: string[] = [], failed: string[] = [];
    for (const f of files) {
      try {
        const r = await folderService.addFile(folder, f);
        added.push(r.path);
        if (r.renamed) renamed.push(t(r.renamed === 'taken' ? 'ui.addFiles.taken' : 'ui.addFiles.unfit', { name: f.name, now: nameOf(r.path) }));
        if (r.cleaned) renamed.push(t('ui.addFiles.cleaned', { name: nameOf(r.path) }));
      } catch (err) {
        failed.push(t('ui.addFiles.failed', { name: f.name, reason: failureReason(err) }));
      }
    }
    if (folders.length) failed.push(t('ui.addFiles.isFolder', { names: folders.join(', ') }));
    const said = [added.length ? t('ui.addFiles.added', { count: added.length, folder: nameOf(folder) }) : '', ...renamed, ...failed].filter(Boolean);
    toast?.({ severity: !failed.length ? 'success' : added.length ? 'warning' : 'error', message: said.join(' ') });
    if (added.length) onAdded(added);
  }, [t, toast, onAdded]);

  const run = useCallback((folder: string, files: File[], folders: string[] = []) => {
    if (!files.length && !folders.length) return;
    setBusy(true);
    const mine = line.current.then(() => add(folder, files, folders));
    line.current = mine;
    void mine.finally(() => { if (line.current === mine) setBusy(false); });
  }, [add]);

  const pick = useCallback((folder: string) => {
    into.current = folder;
    input.current?.click();
  }, []);
  const drop = useCallback((folder: string, data: DataTransfer) => {
    const { files, folders } = droppedFiles(data);
    run(folder, files, folders);
  }, [run]);

  return { pick, drop, busy, input: (
    <input ref={input} type="file" multiple hidden aria-hidden tabIndex={-1} data-testid="add-files-input"
      onChange={(e) => {
        const files = Array.from(e.currentTarget.files ?? []);
        e.currentTarget.value = '';              // the same file can be chosen again
        run(into.current, files);
      }} />
  ) };
}
