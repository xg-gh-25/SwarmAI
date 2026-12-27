/**
 * saveCopy — a copy of the shown file somewhere else: in a folder the person picks in the
 * system's own dialog (desktop app), or as a download (a browser).
 *
 * The desktop shell shows the dialog and writes the file itself (src-tauri/src/save_copy.rs):
 * the page has no permission to write files. It opens where the last copy went, and never
 * writes over a file: the first free name of "report.md", "report 2.md" is taken.
 *
 * @exports saveCopyToFolder, FileTooLarge, downloadCopy, lastFolder
 */
import { invoke } from '@tauri-apps/api/core';
import api from '../../../services/api';

const LAST_FOLDER_KEY = 'swarm-send-out-folder';

export function lastFolder(): string | null {
  try { return localStorage.getItem(LAST_FOLDER_KEY); } catch { return null; }
}

async function bytesOf(filePath: string, sessionId?: string): Promise<Blob> {
  const { data } = await api.get<Blob>('/workspace/file/raw', {
    // as a download: a file of any size (only a page to show has a limit)
    params: { path: filePath, download: 1, ...(sessionId ? { session_id: sessionId } : {}) },
    responseType: 'blob',
  });
  return data;
}

/** A request header carries ASCII only; JSON can write any other character as \uXXXX. */
const asciiJson = (value: unknown) =>
  JSON.stringify(value).replace(/[\u007f-\uffff]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, '0')}`);

/** The file is handed to the shell in one piece, held in memory a few times over. */
const COPY_MAX_BYTES = 1024 ** 3;
export class FileTooLarge extends Error {}

/** Where the copy went, or null when the person picked no folder. Rejects when it could not
 *  be read or written, with `FileTooLarge` when that is why. `lang`: the dialog's language. */
export async function saveCopyToFolder(filePath: string, fileName: string, opts: { lang: string; sessionId?: string }): Promise<string | null> {
  const file = await bytesOf(filePath, opts.sessionId);
  if (file.size > COPY_MAX_BYTES) throw new FileTooLarge(fileName);
  const bytes = new Uint8Array(await file.arrayBuffer());
  const saved = await invoke<string | null>('save_copy', bytes, {
    headers: { ask: asciiJson({ name: fileName, lang: opts.lang, start: lastFolder() }) },
  });
  if (!saved) return null;
  const end = Math.max(saved.lastIndexOf('/'), saved.lastIndexOf('\\'));
  try { localStorage.setItem(LAST_FOLDER_KEY, saved.slice(0, end) || '/'); } catch { /* storage off: not remembered */ }
  return saved;
}

/** A browser cannot write into a folder: it downloads the file, and keeps its own names apart. */
export async function downloadCopy(filePath: string, fileName: string, sessionId?: string): Promise<void> {
  const url = URL.createObjectURL(await bytesOf(filePath, sessionId));
  const link = document.createElement('a');
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // the browser reads it after the click returns
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
