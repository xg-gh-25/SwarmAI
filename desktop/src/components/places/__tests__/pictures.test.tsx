/**
 * Pictures of files (../pictures): asked for while on screen only, again while one is being
 * made, never again when there is none, and a few at a time.
 */
import { useRef } from 'react';
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const get = vi.hoisted(() => vi.fn());
vi.mock('../../../services/api', () => ({ default: { get }, isApiError: (e: unknown) => !!(e as { statusCode?: number })?.statusCode }));
import { forgetPictures, useFilePicture, useOnScreen } from '../pictures';

const seen = new Map<Element, (on: boolean) => void>();
class Observer {
  constructor(private cb: (e: { isIntersecting: boolean }[]) => void) {}
  observe(el: Element) { seen.set(el, (on) => this.cb([{ isIntersecting: on }])); }
  disconnect() {}
}
const PIC = { status: 200, data: new Blob(['x']) };
function One({ path, stamp = 't1' }: { path: string; stamp?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  return <div ref={ref} data-testid={path}>{useFilePicture(path, stamp, useOnScreen(ref)) ?? 'none'}</div>;
}
const look = (path: string, on = true) => act(async () => { seen.get(screen.getByTestId(path))!(on); });
const text = (path: string) => screen.getByTestId(path).textContent;
const tick = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

let made = 0;
beforeEach(() => {
  vi.useFakeTimers(); forgetPictures(); seen.clear(); get.mockReset(); made = 0;
  vi.stubGlobal('IntersectionObserver', Observer);
  URL.createObjectURL = vi.fn(() => `blob:${made += 1}`); URL.revokeObjectURL = vi.fn();
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

describe('a file\'s picture', () => {
  it('is asked for once its card is on screen, and kept', async () => {
    get.mockResolvedValue(PIC);
    render(<One path="a.html" />);
    await tick(2000);
    expect(get).not.toHaveBeenCalled();
    await look('a.html');
    expect(get).toHaveBeenCalledWith('/artifacts/thumb', { params: { path: 'a.html' }, responseType: 'blob' });
    expect(text('a.html')).toBe('blob:1');
    await look('a.html', false); await look('a.html');
    expect(get).toHaveBeenCalledTimes(1);
  });

  it('is asked for again while it is being made, less and less often, for about a minute', async () => {
    get.mockResolvedValue({ status: 202, data: new Blob([]) });
    render(<One path="a.html" />);
    await look('a.html');
    await tick(900);
    expect(get).toHaveBeenCalledTimes(1);
    get.mockResolvedValueOnce({ status: 202, data: new Blob([]) }).mockResolvedValueOnce(PIC);
    await tick(1200);
    expect([get.mock.calls.length, text('a.html')]).toEqual([3, 'blob:1']);

    get.mockReset().mockResolvedValue({ status: 202, data: new Blob([]) });
    render(<One path="slow.html" />);
    await look('slow.html');
    await tick(30_000);
    const half = get.mock.calls.length;
    expect(half).toBeLessThan(10);
    get.mockResolvedValue(PIC);
    await tick(15_000);
    expect(text('slow.html')).toBe('blob:2');

    get.mockReset().mockResolvedValue({ status: 202, data: new Blob([]) });
    render(<One path="stuck.html" />);
    await look('stuck.html');
    await tick(120_000);
    const asked = get.mock.calls.length;
    await tick(600_000);
    expect(get).toHaveBeenCalledTimes(asked);
    // seen again, it is tried again
    await look('stuck.html', false); await look('stuck.html');
    expect(get).toHaveBeenCalledTimes(asked + 1);
  });

  it('is not waited for when its card left the screen', async () => {
    get.mockResolvedValue({ status: 202, data: new Blob([]) });
    render(<One path="a.html" />);
    await look('a.html'); await look('a.html', false);
    await tick(5000);
    expect(get).toHaveBeenCalledTimes(1);
  });

  it('is asked for once when its card is back before the answer', async () => {
    let answer = (_: object) => {};
    get.mockReturnValueOnce(new Promise((r) => { answer = r; }));
    render(<One path="a.html" />);
    await look('a.html'); await look('a.html', false); await look('a.html');
    expect(get).toHaveBeenCalledTimes(1);
    await act(async () => { answer({ status: 202, data: new Blob([]) }); });
    get.mockResolvedValue(PIC);
    await tick(1000);
    expect([get.mock.calls.length, text('a.html')]).toEqual([2, 'blob:1']);
    expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
  });

  it('none: never asked again; another failure: asked again when it is seen again', async () => {
    get.mockRejectedValueOnce({ statusCode: 404 });
    render(<><One path="a.html" /><One path="b.html" /></>);
    await look('a.html'); await look('a.html', false); await look('a.html');
    expect(get).toHaveBeenCalledTimes(1);
    get.mockRejectedValueOnce({ statusCode: 503 }).mockResolvedValueOnce(PIC);
    await look('b.html');
    expect(text('b.html')).toBe('none');
    await look('b.html', false); await look('b.html');
    expect(text('b.html')).toBe('blob:1');
  });

  it('a changed file is another picture; four are asked for at a time', async () => {
    get.mockResolvedValue(PIC);
    const { rerender } = render(<One path="a.html" />);
    await look('a.html');
    rerender(<One path="a.html" stamp="t2" />);
    await tick(0);
    expect(text('a.html')).toBe('blob:2');
    get.mockReset().mockReturnValue(new Promise(() => {}));
    render(<>{[1, 2, 3, 4, 5, 6].map((i) => <One key={i} path={`p${i}`} />)}</>);
    for (const i of [1, 2, 3, 4, 5, 6]) await look(`p${i}`);
    expect(get).toHaveBeenCalledTimes(4);
  });
});
