/**
 * pictureBox — a box on a picture, and where it is: on the screen at any zoom, in the
 * picture's own pixels, and in words.
 *
 * A box is [x, y, width, height] as fractions of the picture, so it does not know how the
 * picture is shown. `shownAt` says where the picture is drawn in its container (`Drawn`), and
 * everything on screen is worked out from that, in the container's own px.
 *
 * @exports Box, Drawn, Pt, shownAt, toPicture, boxOf, boxAround, middleOf, moveBox, sizeBox,
 *   inContainer, keptInView, toPixels, cropOf, placeOf
 */

/** [x, y, width, height], fractions of the picture. */
export type Box = [number, number, number, number];
export interface Pt { x: number; y: number }
/** A rectangle in the container's px: where the picture is drawn, at its zoom. */
export interface Drawn { left: number; top: number; width: number; height: number }

/** A click's box, and a box put by the keyboard, on screen. */
const CLICK_PX = 48;
/** No box is smaller than this on screen. */
const LEAST_PX = 8;

const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), hi);
// six digits: a hundredth of a pixel of a 10,000 px picture
const tidy = (b: number[]): Box => {
  const [x, y, w, h] = b.map((v) => Math.round(clamp(v, 0, 1) * 1e6) / 1e6);
  return [x, y, Math.min(w, Math.round((1 - x) * 1e6) / 1e6), Math.min(h, Math.round((1 - y) * 1e6) / 1e6)];
};

/** Where the picture is drawn: `el` is its element's layout box in the container, `natural`
 *  its own size (it keeps its shape inside the element: object-fit contain), then the zoom
 *  about the middle and the pan. */
export function shownAt(el: Drawn, natural: [number, number], scale: number, pan: Pt): Drawn {
  const fit = natural[0] && natural[1] ? Math.min(el.width / natural[0], el.height / natural[1]) : 0;
  const width = natural[0] * fit * scale;
  const height = natural[1] * fit * scale;
  return {
    left: el.left + el.width / 2 + pan.x - width / 2, top: el.top + el.height / 2 + pan.y - height / 2, width, height,
  };
}

/** A point of the container as a point of the picture (outside it: below 0 or above 1). */
export const toPicture = (p: Pt, at: Drawn): Pt => ({ x: (p.x - at.left) / at.width, y: (p.y - at.top) / at.height });

const atLeast = (b: Box, at: Drawn): Box => {
  const w = Math.min(1, Math.max(b[2], LEAST_PX / at.width));
  const h = Math.min(1, Math.max(b[3], LEAST_PX / at.height));
  return tidy([Math.min(b[0], 1 - w), Math.min(b[1], 1 - h), w, h]);
};

/** The box between two points of the picture; what lies outside the picture is left off. */
export function boxOf(a: Pt, b: Pt, at: Drawn): Box {
  const [x1, x2] = [a.x, b.x].map((v) => clamp(v, 0, 1)).sort((p, q) => p - q);
  const [y1, y2] = [a.y, b.y].map((v) => clamp(v, 0, 1)).sort((p, q) => p - q);
  return atLeast([x1, y1, x2 - x1, y2 - y1], at);
}

/** A small box round a point of the picture, whole inside it; null outside the picture. */
export function boxAround(p: Pt, at: Drawn): Box | null {
  if (!(p.x >= 0 && p.x <= 1 && p.y >= 0 && p.y <= 1)) return null;
  const w = Math.min(1, CLICK_PX / at.width);
  const h = Math.min(1, CLICK_PX / at.height);
  return tidy([clamp(p.x - w / 2, 0, 1 - w), clamp(p.y - h / 2, 0, 1 - h), w, h]);
}

/** A box in the middle of what is shown of the picture, a third of it. */
export function middleOf(at: Drawn, width: number, height: number): Box {
  const a = toPicture({ x: 0, y: 0 }, at);
  const b = toPicture({ x: width, y: height }, at);
  const [x1, x2, y1, y2] = [a.x, b.x, a.y, b.y].map((v) => clamp(v, 0, 1));
  const [w, h] = x2 > x1 && y2 > y1 ? [(x2 - x1) / 3, (y2 - y1) / 3] : [1 / 3, 1 / 3];
  const [cx, cy] = x2 > x1 && y2 > y1 ? [(x1 + x2) / 2, (y1 + y2) / 2] : [0.5, 0.5];
  return atLeast([cx - w / 2, cy - h / 2, w, h], at);
}

/** Moved by screen px, never out of the picture. */
export const moveBox = (b: Box, dx: number, dy: number, at: Drawn): Box => tidy([
  clamp(b[0] + dx / at.width, 0, 1 - b[2]), clamp(b[1] + dy / at.height, 0, 1 - b[3]), b[2], b[3]]);

/** Wider and taller by screen px (narrower, shorter below 0): its top left corner stays. */
export const sizeBox = (b: Box, dw: number, dh: number, at: Drawn): Box => tidy([
  b[0], b[1],
  clamp(b[2] + dw / at.width, Math.min(LEAST_PX / at.width, 1 - b[0]), 1 - b[0]),
  clamp(b[3] + dh / at.height, Math.min(LEAST_PX / at.height, 1 - b[1]), 1 - b[1])]);

/** Where the box is on screen, in the container's px. */
export const inContainer = (b: Box, at: Drawn): Drawn => ({
  left: at.left + b[0] * at.width, top: at.top + b[1] * at.height, width: b[2] * at.width, height: b[3] * at.height,
});

/** How far to pan so that the box is in view: its near edge when it is larger than the view. */
export function keptInView(b: Box, at: Drawn, width: number, height: number): Pt {
  const r = inContainer(b, at);
  const by = (from: number, size: number, room: number) =>
    (from < 0 || size > room ? -from : from + size > room ? room - from - size : 0);
  return { x: by(r.left, r.width, width), y: by(r.top, r.height, height) };
}

/** The box in the picture's own pixels, whole ones. */
export function toPixels(b: Box, [width, height]: [number, number]): Drawn {
  const left = Math.min(width - 1, Math.round(b[0] * width));
  const top = Math.min(height - 1, Math.round(b[1] * height));
  return {
    left, top, width: clamp(Math.round(b[2] * width), 1, width - left), height: clamp(Math.round(b[3] * height), 1, height - top),
  };
}

/** The part of the picture to cut out for the box: the box with some room round it, inside
 *  the picture, and the size to draw it at (`most` on its long side, never enlarged). */
export function cropOf(b: Box, size: [number, number], most: number): Drawn & { outWidth: number; outHeight: number } {
  const p = toPixels(b, size);
  const room = Math.round(Math.max(40, 0.15 * Math.max(p.width, p.height)));
  const left = Math.max(0, p.left - room);
  const top = Math.max(0, p.top - room);
  const width = Math.min(size[0], p.left + p.width + room) - left;
  const height = Math.min(size[1], p.top + p.height + room) - top;
  const k = Math.min(1, most / Math.max(width, height));
  return { left, top, width, height, outWidth: Math.max(1, Math.round(width * k)), outHeight: Math.max(1, Math.round(height * k)) };
}

/** Where on the picture it is, in words for the agent. */
export function placeOf(b: Box): string {
  if (b[2] > 0.8 && b[3] > 0.8) return 'nearly the whole picture';
  const third = (v: number) => (v < 1 / 3 ? 0 : v > 2 / 3 ? 2 : 1);
  const [col, row] = [third(b[0] + b[2] / 2), third(b[1] + b[3] / 2)];
  if (col === 1 && row === 1) return 'middle';
  return [['top', '', 'bottom'][row], ['left', '', 'right'][col]].filter(Boolean).join(' ');
}
