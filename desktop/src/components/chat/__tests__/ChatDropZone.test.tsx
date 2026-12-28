/**
 * Files of the computer dropped in the app (ChatDropZone, hooks/useStrayDrops): over the chat they
 * are attached, once; over a page opened over the chat they are the page's, and one the page does
 * not take goes nowhere, least of all into the chat behind it; the drop picture never stays.
 */
import { cleanup, createEvent, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useStrayDrops } from '../../../hooks/useStrayDrops';
import { ChatDropZone } from '../ChatDropZone';

const addFiles = vi.fn(async () => {}), pageTakes = vi.fn();
function App() {
  useStrayDrops();
  return (
    <ChatDropZone addFiles={addFiles} addWorkspaceFiles={vi.fn()}>
      <div data-testid="chat" />
      <div className="page-stage"><div data-testid="page" /><div data-testid="folder" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); e.stopPropagation(); pageTakes(); }} /></div>
    </ChatDropZone>
  );
}
const send = (type: 'dragEnter' | 'dragOver' | 'drop' | 'dragLeave', id: string, types = ['Files']) => {
  const e = createEvent[type](screen.getByTestId(id));
  const dataTransfer = { types, files: [new File(['x'], 'a.pdf')], dropEffect: 'copy', getData: () => '' };
  Object.defineProperty(e, 'dataTransfer', { value: dataTransfer });
  fireEvent(screen.getByTestId(id), e);
  return { prevented: e.defaultPrevented, effect: dataTransfer.dropEffect };
};
const picture = () => screen.queryByTestId('drop-overlay');

beforeEach(() => { vi.clearAllMocks(); render(<App />); });
afterEach(cleanup);

it('over the chat: the picture, then the file, once', () => {
  send('dragEnter', 'chat');
  expect(picture()).not.toBeNull();
  send('drop', 'chat');
  expect(addFiles).toHaveBeenCalledTimes(1);
  expect(picture()).toBeNull();
});

it('over a page: no picture; what the page takes is its own, what it does not take goes nowhere', () => {
  send('dragEnter', 'page');
  expect(picture()).toBeNull();
  expect(send('dragOver', 'folder')).toEqual({ prevented: true, effect: 'copy' });
  send('drop', 'folder');
  expect(pageTakes).toHaveBeenCalledTimes(1);
  expect(send('dragOver', 'page')).toEqual({ prevented: true, effect: 'none' });
  expect(send('drop', 'page').prevented).toBe(true);        // the browser would open the file
  expect(addFiles).not.toHaveBeenCalled();
});

it('a drop that something inside took takes the picture away too', () => {
  send('dragEnter', 'chat');
  send('drop', 'folder');
  expect(picture()).toBeNull();
});

it('while a file is over the app framed pages are not handed it; text and rows are left alone', () => {
  const marked = () => document.documentElement.hasAttribute('data-file-drag');
  send('dragEnter', 'page');
  expect(marked()).toBe(true);
  send('drop', 'page');
  expect(marked()).toBe(false);
  send('dragEnter', 'page', ['text/plain']);
  expect(marked()).toBe(false);
  expect(send('dragOver', 'page', ['text/plain'])).toEqual({ prevented: false, effect: 'copy' });
});
