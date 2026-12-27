/**
 * outcomes — what became of each comment of the last round
 * (docs/design/2026-12-27-canvas-review-in-place.md §4). The backend says it for a comment on
 * lines of a text file. The rest is decided here, from the version the comment was sent with
 * and the one the turn that read it left: an element of a page (pageCompare), a box on a picture
 * (its pixels), a quote without lines, a whole file. Whatever cannot be compared is `unknown`,
 * never a guess.
 *
 * @exports decideOutcomes, knownOutcome, isUnread, useOutcomes, boxDiffers, resetOutcomes
 */
import { useSyncExternalStore } from 'react';
import type { CanvasComment } from '../../../services/canvasComments';
import { isGone, isNotText, versionBytes, versionText, versionsBetween, type FileVersion } from '../../../services/canvasVersions';
import { comparePages, type ComparedPages, type Outcome } from './pageCompare';

type Box = [number, number, number, number];

/** What this app decided, by comment. */
let decided = new Map<string, Outcome>();
/** Those whose versions could not be read the last time: asked again when the list is opened. */
const unread = new Set<string>();
const listeners = new Set<() => void>();
const PAGE = /\.(html?|xhtml)$/i;
/** A step of colour in one pixel that a new encoding of the same picture can make. */
const NOISE = 24;

export function knownOutcome(c: CanvasComment): Outcome | undefined {
  return c.state === 'changed' || c.state === 'unchanged' ? c.state : decided.get(c.id);
}

export const isUnread = (c: CanvasComment) => unread.has(c.id);

/** Whether the box shows something else: pictures of the same size, compared pixel by pixel. */
export function boxDiffers(a: ImageData, b: ImageData): boolean {
  if (a.width !== b.width || a.height !== b.height) return true;
  let off = 0;
  for (let i = 0; i < a.data.length; i += 4) {
    if ([0, 1, 2, 3].some((k) => Math.abs(a.data[i + k] - b.data[i + k]) > NOISE)) off++;
  }
  // a stray pixel or two is the encoder's
  return off > Math.max(2, (a.width * a.height) / 5000);
}

/** The box of a picture, drawn no larger than it has to be to compare it. */
async function pixels(blob: Blob, [x, y, w, h]: Box): Promise<ImageData> {
  const picture = await createImageBitmap(blob);
  try {
    const [from, size] = [[x * picture.width, y * picture.height], [Math.max(1, w * picture.width), Math.max(1, h * picture.height)]];
    const scale = Math.min(1, 600 / Math.max(...size));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(size[0] * scale));
    canvas.height = Math.max(1, Math.round(size[1] * scale));
    const ctx = canvas.getContext('2d', { willReadFrequently: true })!;
    ctx.drawImage(picture, from[0], from[1], size[0], size[1], 0, 0, canvas.width, canvas.height);
    return ctx.getImageData(0, 0, canvas.width, canvas.height);
  } finally { picture.close(); }
}

/** A text's letters, without the signs its markup may be made of. */
const letters = (t: string) => t.replace(/[^\p{L}\p{N}]+/gu, '').toLowerCase();

const quietMoment = () => new Promise<void>((r) => { setTimeout(r, 0); });

/** *pages*: those compared already, for the other comments on them. */
async function decide(sid: string, c: CanvasComment, list: FileVersion[], pages: Map<string, ComparedPages>): Promise<Outcome> {
  const pair = versionsBetween(list, c.batch?.version_id, c.settled_at!);
  if (!pair) return 'unknown';
  const [sent, after] = pair;
  if (sent.revision === after.revision) return 'unchanged';
  const { kind, element_path: path, quote = '', box } = c.anchor;
  if (kind === 'file') return 'changed';
  if (box) {
    const [a, b] = await Promise.all([sent, after].map(async (v) => pixels(await versionBytes(v.id, sid), box)));
    return boxDiffers(a, b) ? 'changed' : 'unchanged';
  }
  const [was, is] = await Promise.all([versionText(sent, sid), versionText(after, sid)]);
  if (PAGE.test(c.path)) {
    const key = `${sent.id} ${after.id}`;
    const pair = pages.get(key) ?? comparePages(was, is);
    pages.set(key, pair);
    await quietMoment();                                     // many comments on a large page
    return pair.outcome(path ?? '', quote);
  }
  const words = letters(quote.replace(/…$/, ''));
  if (!words || !letters(was).includes(words)) return 'unknown';
  return letters(is).includes(words) ? 'unchanged' : 'changed';
}

/** Decide these comments, all on one file whose versions are *list*. */
export async function decideOutcomes(sid: string, comments: CanvasComment[], list: FileVersion[]): Promise<void> {
  const open = comments.filter((c) => c.settled_at && !knownOutcome(c));
  if (!open.length) return;
  const pages = new Map<string, ComparedPages>();
  const told = new Map<string, Outcome>();
  for (const c of open) {
    try { told.set(c.id, await decide(sid, c, list, pages)); } catch (e) {
      // what could not be read this time (the backend was away) stays open
      if (isGone(e) || isNotText(e) || (c.anchor.box && !(e as { statusCode?: number }).statusCode)) told.set(c.id, 'unknown');
    }
  }
  open.forEach((c) => { if (told.has(c.id)) unread.delete(c.id); else unread.add(c.id); });
  decided = new Map([...decided, ...told]);
  listeners.forEach((l) => l());
}

const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
/** Draws again when another comment was decided. */
export const useOutcomes = () => useSyncExternalStore(subscribe, () => decided, () => decided);

/** Test seam. */
export function resetOutcomes() { decided = new Map(); unread.clear(); }
