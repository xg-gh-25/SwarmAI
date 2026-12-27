/**
 * pictureBox — a box on a picture. Pure functions, checked by numbers worked out by hand.
 *
 * Questions: are the fractions free of zoom, pan and the empty strip beside the picture; does
 * no box leave the picture or shrink to nothing; is the crop the box with room round it, never
 * enlarged; do the words say where it is?
 */
import { describe, it, expect } from 'vitest';
import {
  boxAround, boxOf, cropOf, inContainer, keptInView, middleOf, moveBox, placeOf, shownAt, sizeBox, toPicture, toPixels, type Box,
} from '../pictureBox';

// a 1000 × 500 picture fitted into an 800 × 600 element: 800 × 400, 100 px empty above and below
const EL = { left: 0, top: 0, width: 800, height: 600 };
const SIZE: [number, number] = [1000, 500];
const fit = shownAt(EL, SIZE, 1, { x: 0, y: 0 });

describe('where a box is', () => {
  it('knows the empty strip beside a fitted picture', () => {
    expect(fit).toEqual({ left: 0, top: 100, width: 800, height: 400 });
    expect(toPicture({ x: 400, y: 100 }, fit)).toEqual({ x: 0.5, y: 0 });
  });

  it('is the same box at any zoom and pan, and drawn where the picture is', () => {
    const near = shownAt(EL, SIZE, 2, { x: 30, y: -40 });
    const b: Box = [0.25, 0.5, 0.125, 0.25];
    const px = inContainer(b, near);
    expect(px).toEqual({ left: -400 + 30 + 400, top: -100 - 40 + 400, width: 200, height: 200 });
    expect(boxOf(toPicture({ x: px.left, y: px.top }, near), toPicture({ x: px.left + 200, y: px.top + 200 }, near), near)).toEqual(b);
  });

  it('stays on the picture: a drag past the edge, a click at the corner, a click beside it', () => {
    expect(boxOf({ x: 1.4, y: 0.5 }, { x: 0.75, y: -3 }, fit)).toEqual([0.75, 0, 0.25, 0.5]);
    expect(boxAround({ x: 0, y: 1 }, fit)).toEqual([0, 0.88, 0.06, 0.12]);
    expect(boxAround({ x: 0.5, y: 1.01 }, fit)).toBeNull();
  });

  it('is never too thin to see', () => {
    expect(boxOf({ x: 0.5, y: 0.5 }, { x: 0.75, y: 0.5 }, fit)).toEqual([0.5, 0.5, 0.25, 0.02]);
    expect(boxOf({ x: 1.2, y: 0.5 }, { x: 1.5, y: 0.6 }, fit)[2]).toBe(0.01);
  });
});

describe('by keyboard', () => {
  it('starts in the middle of what is shown', () => {
    // twice as near and panned: the left half of the picture is out of view
    const at = shownAt(EL, SIZE, 2, { x: -400, y: 0 });
    const [x, y, w, h] = middleOf(at, 800, 600);
    expect([x + w / 2, y + h / 2].map((v) => +v.toFixed(3))).toEqual([0.75, 0.5]);
    expect(w).toBeCloseTo(1 / 6);
    expect(h).toBeCloseTo(0.25);
  });

  it('moves and sizes by px on screen, inside the picture', () => {
    const b: Box = [0.5, 0.5, 0.2, 0.2];
    expect(moveBox(b, 8, -8, fit)).toEqual([0.51, 0.48, 0.2, 0.2]);
    expect(moveBox(b, 9999, 9999, fit)).toEqual([0.8, 0.8, 0.2, 0.2]);
    expect(sizeBox(b, 8, 8, fit)).toEqual([0.5, 0.5, 0.21, 0.22]);
    expect(sizeBox(b, -9999, 9999, fit)).toEqual([0.5, 0.5, 0.01, 0.5]);
  });

  it('pans just enough to keep the box in view', () => {
    expect(keptInView([0.5, 0.5, 0.1, 0.1], fit, 800, 600)).toEqual({ x: 0, y: 0 });
    const at = shownAt(EL, SIZE, 2, { x: 0, y: 0 });               // 1600 × 800 from (-400, -100)
    expect(keptInView([0.75, 0, 0.1, 0.1], at, 800, 600)).toEqual({ x: -160, y: 100 });
  });
});

describe('for the agent', () => {
  it('whole pixels of the picture, at least one, inside it', () => {
    expect(toPixels([0.25, 0.5, 0.1, 0.2], SIZE)).toEqual({ left: 250, top: 250, width: 100, height: 100 });
    expect(toPixels([1, 1, 0, 0], SIZE)).toEqual({ left: 999, top: 499, width: 1, height: 1 });
  });

  it('a crop has room round the box, ends at the edge, and is only ever made smaller', () => {
    expect(cropOf([0.25, 0.5, 0.1, 0.2], SIZE, 1568)).toEqual({ left: 210, top: 210, width: 180, height: 180, outWidth: 180, outHeight: 180 });
    expect(cropOf([0, 0, 0.1, 0.1], SIZE, 1568)).toMatchObject({ left: 0, top: 0, width: 140, height: 90 });
    expect(cropOf([0, 0, 1, 1], [4000, 2000], 1568)).toEqual({ left: 0, top: 0, width: 4000, height: 2000, outWidth: 1568, outHeight: 784 });
  });

  it.each([
    [[0, 0, 0.1, 0.1], 'top left'], [[0.45, 0, 0.1, 0.1], 'top'], [[0.9, 0.45, 0.1, 0.1], 'right'],
    [[0.4, 0.4, 0.2, 0.2], 'middle'], [[0.7, 0.8, 0.2, 0.2], 'bottom right'], [[0, 0, 1, 0.9], 'nearly the whole picture'],
  ] as [Box, string][])('%j is at the %s', (b, words) => { expect(placeOf(b)).toBe(words); });
});
