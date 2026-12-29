/** The row that was pressed keeps its height on the screen while the Canvas unfolds, until the person scrolls. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { useRef } from 'react';
import { useHeldRow } from '../useHeldRow';

function List() {
  const panel = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const { hold } = useHeldRow(panel, body);
  return <div ref={panel} data-testid="panel"><div ref={body} data-testid="body"><button onClick={(e) => hold(e.currentTarget, true)}>row</button><i onClick={() => hold(screen.getByText('row'), false)}>again</i></div></div>;
}

let now = 0;
let frames: FrameRequestCallback[] = [];
/** What stands over the row, which the narrower chat makes longer; the row's place follows from it. */
let over = 0;
const frame = (ms = 16) => { now += ms; const run = frames; frames = []; run.forEach((f) => f(now)); };
const at = () => screen.getByText('row').getBoundingClientRect().top;

beforeEach(() => {
  [now, frames, over] = [0, [], 200];
  vi.spyOn(performance, 'now').mockImplementation(() => now);
  vi.stubGlobal('requestAnimationFrame', (f: FrameRequestCallback) => frames.push(f));
  vi.stubGlobal('cancelAnimationFrame', () => { frames = []; });
  vi.spyOn(HTMLButtonElement.prototype, 'getBoundingClientRect').mockImplementation(() => ({ top: over - screen.getByTestId('body').scrollTop } as DOMRect));
  render(<List />);
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it('stays where it was pressed, however late and long the Canvas unfolds, and is let go when nothing moves', () => {
  fireEvent.click(screen.getByText('row'));
  for (let i = 0; i < 60; i++) frame();                 // the Canvas takes a second to appear
  for (let i = 0; i < 40; i++) { over += 3; frame(); expect(at()).toBe(200); }
  for (let i = 0; i < 30; i++) frame();
  expect(frames).toHaveLength(0);
  over += 50;                                           // nobody follows it now
  frame();
  expect(at()).toBe(250);
});

it.each([['wheel', fireEvent.wheel], ['a finger', fireEvent.touchMove], ['a press on the scroll bar', fireEvent.pointerDown], ['a key', fireEvent.keyDown]])(
  'the person scrolls (%s): the list is theirs from then on', (_name, scroll) => {
    fireEvent.click(screen.getByText('row'));
    over += 30;
    frame();
    expect(at()).toBe(200);
    scroll(screen.getByTestId('body'));
    screen.getByTestId('body').scrollTop = 5;
    over += 30;
    frame();
    expect(at()).toBe(255);
  });

it('another row pressed while the Canvas still unfolds is held as well; later, when nothing unfolds, none is', () => {
  fireEvent.click(screen.getByText('row'));
  over += 30;
  frame();
  fireEvent.pointerDown(screen.getByText('again'));
  fireEvent.click(screen.getByText('again'));
  over += 30;
  frame();
  expect(at()).toBe(200);
  for (let i = 0; i < 90; i++) frame();
  fireEvent.click(screen.getByText('again'));
  expect(frames).toHaveLength(0);
});
