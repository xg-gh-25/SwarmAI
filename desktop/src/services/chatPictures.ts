/**
 * chatPictures — the pictures of a chat message, and one of them in the Canvas, to mark it up
 * (docs/design/2026-12-27-canvas-review-in-place.md §8).
 *
 * A message just sent holds its pictures by the app's own addresses (blob:); one read back
 * holds a reference to the kept bytes (backend core/message_attachments). To be opened it must
 * be a file: the backend answers with the one under `Attachments/`, where every attachment of
 * a chat is, and writes it there when it is not yet.
 *
 * @exports ChatPicture, picturesOf, pictureBlock, openPicture, openAttachment, canOpen
 */
import i18next from 'i18next';
import api from './api';
import { getApiBaseUrl } from './tauri';
import type { ContentBlock, UnifiedAttachment } from '../types';

export interface ChatPicture {
  name: string;
  /** to show it */
  url: string;
  /** the kept bytes of a message that was read back */
  sha256?: string;
}

type Source = { type?: string; url?: string; sha256?: string; media_type?: string; data?: string };

export function picturesOf(content: ContentBlock[]): ChatPicture[] {
  return (content as { type: string; source?: Source; _filename?: string }[]).flatMap(({ type, source, _filename: name = '' }) => {
    if (type !== 'image' || !source) return [];
    // only the app's own addresses: showing a message must never load something from elsewhere
    if (source.url?.startsWith('blob:')) return [{ name, url: source.url }];
    if (source.sha256) return [{ name, sha256: source.sha256, url: `${getApiBaseUrl()}/api/canvas/pictures/${encodeURIComponent(source.sha256)}` }];
    return source.data && /^image\/[\w.+-]+$/.test(source.media_type ?? '') ? [{ name, url: `data:${source.media_type};base64,${source.data}` }] : [];
  });
}

/** An attached picture as the message on screen holds it: by its address, never its bytes. Null
 *  for any other file. */
export function pictureBlock(a: UnifiedAttachment): ContentBlock | null {
  if (a.type !== 'image' || a.deliveryStrategy !== 'base64_image' || a.error || a.isLoading || !a.preview) return null;
  return { type: 'image', source: { type: 'url', url: a.preview }, _filename: a.name } as unknown as ContentBlock;
}

const base64Of = (b: Blob) => new Promise<string>((yes, no) => {
  const r = new FileReader();
  r.onload = () => { const s = String(r.result); yes(s.slice(s.indexOf(',') + 1)); };
  r.onerror = () => no(r.error);
  r.readAsDataURL(b);
});

/** `swarm:open-file`, as MarkdownRenderer's OPEN_FILE_EVENT (not imported from there: this
 *  file is part of what it draws). */
const show = (path: string, tabId?: string) =>
  document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path, unfold: true, ...(tabId && { tabId }) } }));

const opening = new Set<string>();
async function open(key: string, tabId: string | undefined, what: () => Promise<{ name: string; sha256?: string; data?: string; media_type?: string }>): Promise<void> {
  if (opening.has(key)) return;                                    // a double click
  opening.add(key);
  try {
    const { path } = (await api.post<{ path: string }>('/canvas/pictures', await what())).data;
    show(path, tabId);
  } catch (e) {
    console.warn('[chatPictures] not opened', e);
    document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message: i18next.t('ui.chatPictures.openFailed'), severity: 'warning', id: 'chat-picture' } }));
  } finally { opening.delete(key); }
}

/** A picture of a message, in the Canvas of the chat tab `tabId` (none: of the page). */
export function openPicture(p: ChatPicture, tabId?: string): Promise<void> {
  return open(p.url, tabId, async () => {
    if (p.sha256) return { name: p.name, sha256: p.sha256 };
    const blob = await (await fetch(p.url)).blob();
    return { name: p.name, data: await base64Of(blob), media_type: blob.type };
  });
}

/** Whether an attachment of the message box is a picture the Canvas can open. */
export const canOpen = (a: UnifiedAttachment) => a.type === 'image' && !a.isLoading && !a.error && !!(a.workspacePath || a.base64);

/** A picture that waits in the message box. */
export function openAttachment(a: UnifiedAttachment, tabId?: string): void {
  if (a.workspacePath) show(a.workspacePath, tabId);
  else if (a.base64) void open(a.id, tabId, async () => ({ name: a.name, data: a.base64!, media_type: a.mediaType }));
}
