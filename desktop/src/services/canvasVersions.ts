/**
 * canvasVersions — the versions of a chat's outputs (backend routers/canvas_review; design
 * docs/design/2026-12-27-canvas-review-in-place.md §6): the list, a version's text and
 * address, and putting one back. A text is read once per version and revision: the person's
 * saves in a row are one version, whose content still changes.
 *
 * @exports listVersions, versionText, versionBytes, versionUrl, restoreVersion, versionsBetween, isGone, isNotText, resetCanvasVersions, and the types
 */
import api from './api';
import { getApiBaseUrl } from './tauri';

export interface FileVersion {
  id: string;
  n: number;
  by: 'swarm' | 'person';
  why: { kind: 'created' | 'turn' | 'comments' | 'edit' | 'restore'; count?: number; n?: number };
  at: string;
  size: number;
  revision: string;
  /** The file is this version now. */
  current: boolean;
}
export interface FileVersions {
  /** Newest first; none: the file has no versions. */
  versions: FileVersion[];
  /** What the file is now ("": gone): a restore is refused when it is another one by then. */
  revision: string;
  /** The file may be written back at all. */
  restorable: boolean;
}

const KEPT = 12;
const texts = new Map<string, Promise<string>>();
const at = (id: string, what: string) => `/canvas/versions/${encodeURIComponent(id)}/${what}`;

export async function listVersions(sid: string, path: string): Promise<FileVersions> {
  const { data } = await api.get<Partial<FileVersions>>(`/canvas/session/${encodeURIComponent(sid)}/versions`, 
    // whether it may be restored is asked for the person: some files only they may write
    { params: { path }, callerKeyOnRead: true });
  return { versions: Array.isArray(data?.versions) ? data.versions : [], revision: data?.revision ?? '', restorable: data?.restorable === true };
}

const statusOf = (e: unknown) => (e as { statusCode?: number })?.statusCode ?? (e as { response?: { status?: number } })?.response?.status;
/** Why a version could not be read: it is not kept any more; it is no text. Else it can be
 *  tried again. */
export const isGone = (e: unknown) => statusOf(e) === 404;
export const isNotText = (e: unknown) => statusOf(e) === 415;

/** Rejects when it is not text, or pruned. *v*: only its id for one that comments were sent
 *  with: that one is closed, a later save makes another. */
export function versionText(v: Pick<FileVersion, 'id' | 'revision'> | string, sid: string): Promise<string> {
  const id = typeof v === 'string' ? v : v.id;
  const key = typeof v === 'string' ? id : `${id} ${v.revision}`;
  const known = texts.get(key);
  if (known) return known;
  const read = api.get<{ content: string }>(at(id, 'content'), { params: { session_id: sid } }).then((r) => {
    if (typeof r.data?.content !== 'string') throw Object.assign(new Error('not text'), { statusCode: 415 });
    return r.data.content;
  });
  texts.set(key, read);
  read.catch(() => { texts.delete(key); });
  for (const old of [...texts.keys()].slice(0, -KEPT)) texts.delete(old);
  return read;
}

export async function versionBytes(id: string, sid: string): Promise<Blob> {
  return (await api.get<Blob>(at(id, 'raw'), { params: { session_id: sid }, responseType: 'blob' })).data;
}

/** Its own address: the bytes, with the headers and the sandbox of the file's raw route. */
export const versionUrl = (id: string, sid: string) =>
  `${getApiBaseUrl()}/api${at(id, 'raw')}?session_id=${encodeURIComponent(sid)}`;

/** Put it back over the file. The content it replaces is a version first. Rejects with 409 when
 *  the file is not at *expected* any more. */
export async function restoreVersion(id: string, expected: string): Promise<void> {
  await api.post(at(id, 'restore'), { expected_revision: expected });
}

/** What a batch of comments was about, and what the turn that read it left: the version it was
 *  sent with and the newest one made by the time it was settled. Null: one is not kept. */
export function versionsBetween(list: FileVersion[], sentId: string | null | undefined, settledAt: string): [FileVersion, FileVersion] | null {
  const sent = list.find((v) => v.id === sentId);
  const after = list.find((v) => Date.parse(v.at) <= Date.parse(settledAt));
  return sent && after ? [sent, after.n < sent.n ? sent : after] : null;
}

/** Test seam. */
export const resetCanvasVersions = () => texts.clear();
