/**
 * outcomes — what this app decides about a settled comment: from the version it was sent with
 * and the one the turn left, never from the file as it is later.
 *
 * Methodology: the api stubbed with two versions; pixels compared on hand-made image data (no
 * canvas in jsdom).
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import api from '../../../../services/api';
import type { CanvasComment } from '../../../../services/canvasComments';
import { resetCanvasVersions, type FileVersion } from '../../../../services/canvasVersions';
import { boxDiffers, decideOutcomes, isUnread, knownOutcome, resetOutcomes } from '../outcomes';

vi.mock('../../../../services/api', () => ({ default: { get: vi.fn() } }));
const T = (s: number) => new Date(Date.UTC(2026, 11, 27, 10, 0, s)).toISOString();
const v = (n: number, revision = `r${n}`): FileVersion => ({ id: `v${n}`, n, by: 'swarm', why: { kind: 'turn' }, at: T(n * 10), size: 1, revision, current: false });
const text: Record<string, string> = { v1: 'Alpha **beta** gamma.', v2: 'Alpha delta.', v3: 'All **beta gamma** again, Alpha beta gamma.' };
const comment = (m: Partial<CanvasComment> = {}): CanvasComment => ({ id: 'c', path: 'a.md', text: 't', state: 'sent', created_at: T(1),
  anchor: { kind: 'text', quote: 'beta gamma' }, batch: { client_id: 'm', sent_at: T(12), version_id: 'v1' }, settled_at: T(21), ...m });
const decide = async (c: CanvasComment, list = [v(3), v(2), v(1)]) => { await decideOutcomes('s', [c], list); return knownOutcome(c); };

beforeEach(() => {
  resetOutcomes(); resetCanvasVersions();
  vi.mocked(api.get).mockReset().mockImplementation((async (url: string) => ({ data: { content: text[/v\d/.exec(url)![0]] } })) as never);
});

describe('decided from the two versions of the round', () => {
  it('a quote without lines: gone after the turn, though a later version has it again', async () => {
    expect(await decide(comment())).toBe('changed');
  });
  it('still there', async () => { expect(await decide(comment({ anchor: { kind: 'text', quote: 'Alpha' } }))).toBe('unchanged'); });
  it('the whole file: whether it changed at all', async () => {
    expect(await decide(comment({ anchor: { kind: 'file' } }))).toBe('changed');
    expect(await decide(comment({ id: 'd', anchor: { kind: 'file' } }), [v(1)])).toBe('unchanged');
  });
  it('a version that is not kept, or cannot be read: cannot tell', async () => {
    expect(await decide(comment({ id: 'a', batch: { client_id: 'm', sent_at: T(1), version_id: null } }))).toBe('unknown');
    vi.mocked(api.get).mockRejectedValue(Object.assign(new Error('x'), { statusCode: 415 }));
    expect(await decide(comment({ id: 'b' }))).toBe('unknown');
  });
  it('the backend was away: it stays open, and is told once it answers', async () => {
    const real = vi.mocked(api.get).getMockImplementation()!;
    vi.mocked(api.get).mockRejectedValue(new Error('no network'));
    expect(await decide(comment({ id: 'c' }))).toBeUndefined();
    expect(isUnread(comment({ id: 'c' }))).toBe(true);
    vi.mocked(api.get).mockImplementation(real);
    expect(await decide(comment({ id: 'c' }))).toMatch(/changed/);
    expect(isUnread(comment({ id: 'c' }))).toBe(false);
  });
  it('what the backend said stands, and nothing is asked for it', async () => {
    expect(await decide(comment({ state: 'unchanged' }))).toBe('unchanged');
    expect(api.get).not.toHaveBeenCalled();
  });
});

describe('a box on a picture', () => {
  const image = (width: number, height: number, paint: (i: number) => number) => ({ width, height,
    data: Uint8ClampedArray.from({ length: width * height * 4 }, (_, i) => paint(Math.floor(i / 4))) }) as unknown as ImageData;
  it('differs by its pixels, not by what a new encoding does to them', () => {
    const a = image(100, 100, () => 100);
    expect(boxDiffers(a, image(100, 100, () => 108))).toBe(false);
    expect(boxDiffers(a, image(100, 100, (i) => (i < 300 ? 200 : 100)))).toBe(true);
    expect(boxDiffers(a, image(90, 100, () => 100))).toBe(true);
  });
});
