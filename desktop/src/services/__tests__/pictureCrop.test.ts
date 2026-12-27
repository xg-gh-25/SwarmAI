/**
 * pictureCrop — the part of a picture that goes with a comment.
 *
 * Methodology: jsdom draws nothing, so the picture's size, the canvas and its image are
 * stand-ins that record what was asked of them; that the pixels are right is checked in a
 * browser (the Feature Map walk canvas-picture-comment).
 *
 * Questions: is the right part of the original cut, scaled to the limit and never enlarged; is
 * one file read once; does a file that is gone, does not draw or has another size give a reason
 * and not an error; does a heavy PNG go as a JPEG; is there none past the eighth?
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import api from '../api';
import { makeCrops, MAX_SIDE } from '../pictureCrop';
import type { UnifiedAttachment } from '../../types';

vi.mock('../api', () => ({ default: { get: vi.fn() } }));

let natural: [number, number];
let draws: boolean;
let drawn: { args: number[]; canvas: [number, number] }[];
let filled: number;
let png: number;

beforeEach(() => {
  natural = [1000, 500]; draws = true; drawn = []; filled = 0; png = 10;
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  vi.mocked(api.get).mockReset().mockResolvedValue({ data: new Blob(['x'], { type: 'image/png' }) });
  vi.stubGlobal('Image', class {
    onload?: () => void; onerror?: () => void;
    get naturalWidth() { return natural[0]; }
    get naturalHeight() { return natural[1]; }
    set src(_v: string) { queueMicrotask(() => (draws ? this.onload?.() : this.onerror?.())); }
  });
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(function (this: HTMLCanvasElement) {
    return { drawImage: (_i: unknown, ...args: number[]) => { drawn.push({ args, canvas: [this.width, this.height] }); }, fillRect: () => { filled++; } };
  } as never);
  vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation((done, type) => {
    done(new Blob([new Uint8Array(type === 'image/png' ? png : 7)], { type }));
  });
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const want = (id: string, more = {}) => ({ id, path: 'a.png', box: [0.25, 0.5, 0.1, 0.2] as [number, number, number, number], size: [1000, 500] as [number, number], name: `a-box-${id}`, ...more });

describe('makeCrops', () => {
  it('cuts the box with room round it out of the original, as an image of the message', async () => {
    const got = (await makeCrops('s1', [want('1')])).get('1') as UnifiedAttachment;
    expect(api.get).toHaveBeenCalledWith('/workspace/file/raw', expect.objectContaining({ params: expect.objectContaining({ path: 'a.png', session_id: 's1' }), responseType: 'blob' }));
    // x 250, y 250, 100 × 100 px, and 40 px round it
    expect(drawn).toEqual([{ args: [210, 210, 180, 180, 0, 0, 180, 180], canvas: [180, 180] }]);
    expect(got).toMatchObject({ commentId: '1', name: 'a-box-1.png', type: 'image', deliveryStrategy: 'base64_image', mediaType: 'image/png', isLoading: false });
    expect(atob(got.base64!)).toHaveLength(10);
  });

  it('a large one is scaled to the limit', async () => {
    natural = [6000, 3000];
    await makeCrops('s1', [want('1', { box: [0, 0, 1, 1], size: [6000, 3000] })]);
    expect(drawn[0]).toEqual({ args: [0, 0, 6000, 3000, 0, 0, MAX_SIDE, MAX_SIDE / 2], canvas: [MAX_SIDE, MAX_SIDE / 2] });
  });

  it('a photo goes as a JPEG on white', async () => {
    png = 2 * 1024 * 1024;
    const got = (await makeCrops('s1', [want('1')])).get('1') as UnifiedAttachment;
    expect(got).toMatchObject({ name: 'a-box-1.jpg', mediaType: 'image/jpeg', size: 7 });
    expect(filled).toBe(1);
    expect(drawn).toHaveLength(2);
  });

  it('eight at most, each file read once', async () => {
    const got = await makeCrops('s1', Array.from({ length: 9 }, (_, i) => want(String(i), i % 2 ? { path: 'b.png' } : {})));
    expect([...got.values()].filter((v) => typeof v !== 'string')).toHaveLength(8);
    expect(got.get('8')).toBe('limit');
    expect(api.get).toHaveBeenCalledTimes(2);
  });

  it('what cannot be cut says why, and stops no other', async () => {
    vi.mocked(api.get).mockImplementation(async (_u, o) => {
      if ((o as { params: { path: string } }).params.path === 'gone.png') throw new Error('404');
      return { data: new Blob(['x']) };
    });
    const got = await makeCrops('s1', [want('1', { path: 'gone.png' }), want('2', { size: [800, 500] }), want('3')]);
    expect(got.get('1')).toBe('unreadable');
    expect(got.get('2')).toBe('changed');
    expect(got.get('3')).toMatchObject({ commentId: '3' });
    draws = false;
    expect((await makeCrops('s1', [want('4')])).get('4')).toBe('unreadable');
  });
});
