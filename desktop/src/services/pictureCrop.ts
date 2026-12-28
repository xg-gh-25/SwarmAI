/**
 * pictureCrop — what a comment's box shows, cut out of the picture as an image of the chat
 * message, so the model sees it (docs/design/2026-12-27-canvas-review-in-place.md §3).
 *
 * It is made when the message is made, from the file as the Canvas shows it (turned as the
 * camera said, the first frame of an animation). A file that is gone, cannot be drawn here or
 * has another size than when the box was drawn gives none: the comment goes without it and
 * says why.
 *
 * @exports makeCrops, Crop, NoCrop, MAX_CROPS, MAX_SIDE
 */
import api from './api';
import type { UnifiedAttachment } from '../types';
import { cropOf, type Box } from '../utils/pictureBox';

/** At most this many crops go with one message; the other boxes are given by their numbers. */
export const MAX_CROPS = 8;
/** The long side of a crop, px: larger ones are scaled down by the model anyway. */
export const MAX_SIDE = 1568;
/** Above this a PNG (a photo) goes as a JPEG: eight of them must fit into one request. */
const MAX_PNG = 1.5 * 1024 * 1024;
const READ_MS = 20_000;
const DRAW_MS = 10_000;

/** Why a box has no crop. */
export type NoCrop = 'limit' | 'unreadable' | 'changed';
export type Crop = UnifiedAttachment | NoCrop;

interface Wanted { id: string; path: string; box: Box; size?: [number, number]; name: string }

const within = <T,>(p: Promise<T>, ms: number) => {
  let t: ReturnType<typeof setTimeout>;
  return Promise.race([p, new Promise<never>((_, no) => { t = setTimeout(() => no(new Error('took too long')), ms); })])
    .finally(() => clearTimeout(t));
};

/** The picture as the webview draws it, read now (`v`: never a copy kept from before a
 *  rewrite). The caller gives the address back. */
async function picture(path: string, sid: string | undefined): Promise<{ img: HTMLImageElement; url: string }> {
  const blob = (await api.get<Blob>('/workspace/file/raw', { params: { path, session_id: sid, v: Date.now() }, responseType: 'blob', timeout: READ_MS })).data;
  const url = URL.createObjectURL(blob);
  try {
    const img = new Image();
    await within(new Promise<void>((yes, no) => { img.onload = () => yes(); img.onerror = () => no(new Error('not drawn')); img.src = url; }), DRAW_MS);
    return { img, url };
  } catch (e) {
    URL.revokeObjectURL(url);
    throw e;
  }
}

const blobOf = (c: HTMLCanvasElement, type: string) => within(new Promise<Blob>((yes, no) => {
  c.toBlob((b) => (b ? yes(b) : no(new Error('no image'))), type, 0.88);
}), DRAW_MS);

const base64Of = (b: Blob) => new Promise<string>((yes, no) => {
  const r = new FileReader();
  r.onload = () => { const s = String(r.result); yes(s.slice(s.indexOf(',') + 1)); };
  r.onerror = () => no(new Error('not read'));
  r.readAsDataURL(b);
});

async function cut(img: HTMLImageElement, w: Wanted): Promise<Crop> {
  const size: [number, number] = [img.naturalWidth, img.naturalHeight];
  if (w.size && (w.size[0] !== size[0] || w.size[1] !== size[1])) return 'changed';
  const c = cropOf(w.box, size, MAX_SIDE);
  const canvas = document.createElement('canvas');
  canvas.width = c.outWidth;
  canvas.height = c.outHeight;
  const g = canvas.getContext('2d');
  if (!g) return 'unreadable';
  const draw = () => g.drawImage(img, c.left, c.top, c.width, c.height, 0, 0, c.outWidth, c.outHeight);
  draw();
  let blob = await blobOf(canvas, 'image/png');
  if (blob.size > MAX_PNG) {
    // a JPEG has no transparency: without this, what is clear would turn black
    g.fillStyle = '#fff';
    g.fillRect(0, 0, c.outWidth, c.outHeight);
    draw();
    blob = await blobOf(canvas, 'image/jpeg');
  }
  const jpeg = blob.type === 'image/jpeg';
  return {
    id: `crop_${w.id}`, commentId: w.id, name: `${w.name}.${jpeg ? 'jpg' : 'png'}`, type: 'image', deliveryStrategy: 'base64_image',
    size: blob.size, mediaType: jpeg ? 'image/jpeg' : 'image/png', base64: await base64Of(blob), preview: URL.createObjectURL(blob),
    isLoading: false,
  };
}

/** The crop of each box, or why there is none, by the comment's id. Never throws. */
export async function makeCrops(sid: string | undefined, wanted: Wanted[]): Promise<Map<string, Crop>> {
  const out = new Map<string, Crop>(wanted.slice(MAX_CROPS).map((w) => [w.id, 'limit']));
  const some = wanted.slice(0, MAX_CROPS);
  // one file at a time, each read once: a large picture is large when it is drawn
  for (const path of new Set(some.map((w) => w.path))) {
    const mine = some.filter((w) => w.path === path);
    mine.forEach((w) => out.set(w.id, 'unreadable'));
    try {
      const { img, url } = await picture(path, sid);
      try {
        for (const w of mine) out.set(w.id, await cut(img, w).catch(() => 'unreadable' as const));
      } finally { URL.revokeObjectURL(url); }
    } catch (e) {
      console.warn('[pictureCrop] no crop of', path, e);
    }
  }
  return out;
}
