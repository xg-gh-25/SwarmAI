/**
 * rawFileUrl — the SINGLE source for a Canvas renderer's raw-file URL.
 *
 * The packaged Tauri webview loads from `tauri://localhost` (the bundled asset
 * protocol), NOT the daemon. A BARE-RELATIVE `/api/workspace/file/raw?...` therefore
 * resolves to `tauri://localhost/api/...` and never reaches the backend — pdf.js gets a
 * non-PDF body ("Invalid PDF structure"), <img>/<video>/<audio> get a non-media body.
 * Prefixing `getApiBaseUrl()` makes the URL ABSOLUTE and origin-correct in every mode:
 *   - packaged desktop → `http://localhost:{daemonPort}`
 *   - dev              → `http://localhost:8000`
 *   - hive/browser     → `''` (same-origin; Caddy proxies /api → relative stays correct)
 *
 * This mirrors the fix already in HtmlRenderer.tsx and centralizes it so a future
 * renderer can't reintroduce the bare-relative bug (RP58 single-authority).
 *
 * @param filePath workspace-relative or absolute file path to stream.
 *
 * An address carries no caller key, so a file outside `$HOME` needs one of two things in it:
 * the `ticket` that `GET /workspace/file/meta` gave the person for this one file (backend
 * core/file_ticket; what the renderers pass), or the `sessionId` that surfaced it (the same
 * gate as `GET /workspace/file`).
 */
import { getApiBaseUrl } from '../../../services/tauri';
import api from '../../../services/api';

export function rawFileUrl(filePath: string, sessionId?: string, ticket?: string): string {
  return `${getApiBaseUrl()}/api/workspace/file/raw?path=${encodeURIComponent(filePath)}${
    sessionId ? `&session_id=${encodeURIComponent(sessionId)}` : ''}${ticket ? `&ticket=${encodeURIComponent(ticket)}` : ''}`;
}

/** The ticket of a file outside the home folder, for a picture that was not opened by itself
 *  (one inside a document); undefined for any other file, and when it may not be read. */
export async function fileTicket(filePath: string): Promise<string | undefined> {
  try {
    return (await api.get<{ ticket?: string }>('/workspace/file/meta', { params: { path: filePath } })).data?.ticket;
  } catch {
    return undefined;
  }
}

/**
 * An HTML page for the Canvas preview: the raw URL, asking for the page's side of the
 * comments (backend core/canvas_page). `nonce` is this load's own number, which the page's
 * script repeats in every message (../htmlPage); `hash` is where in the page to open it.
 */
export function canvasPageUrl(filePath: string, nonce: string, hash = '', ticket?: string): string {
  return `${rawFileUrl(filePath, undefined, ticket)}&canvas=${nonce}${hash}`;
}

/**
 * The URL to open a file in the SYSTEM BROWSER: the daemon's read-only content origin
 * (a second port with no API, serving the file and its directory — backend
 * core/content_origin.py), so a page opened there cannot call the daemon's routes as
 * the App. Falls back to the raw URL when that origin is off (dev, Hive), for a file outside
 * the home folder (its directory is not served: the answer is its ticket) or when the lookup
 * fails; the raw route sandboxes HTML/SVG with a CSP, so the fallback is opaque too.
 * Always a whole URL: on a Hive's page the raw one is relative, which openExternal refuses.
 */
export async function contentFileUrl(filePath: string, sessionId?: string): Promise<string> {
  let ticket: string | undefined;
  try {
    const r = await api.get<{ url: string | null; ticket?: string }>('/workspace/content-url', { params: { path: filePath } });
    if (r.data?.url) return r.data.url;
    ticket = r.data?.ticket;
  } catch {
    /* fall back below */
  }
  return new URL(rawFileUrl(filePath, sessionId, ticket), window.location.href).href;
}
