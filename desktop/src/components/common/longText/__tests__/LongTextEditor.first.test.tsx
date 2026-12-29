/**
 * The first long file of a session: the editor's code is only being loaded when it is already asked
 * to go somewhere. In a file of its own, since the code is loaded once.
 */
import { expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { EditorView } from '@codemirror/view';
import FileEditorCore from '../../FileEditorCore';

vi.mock('../../../../services/api', () => ({
  default: { get: vi.fn().mockResolvedValue({ data: {} }), put: vi.fn(), post: vi.fn() },
}));

it('goes to the place found once it is there', async () => {
  Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
  Range.prototype.getBoundingClientRect = () => new DOMRect();
  const show = vi.spyOn(EditorView, 'scrollIntoView');
  const text = Array.from({ length: 5000 }, (_, i) => `const line_${i + 1} = "some words";`).join('\n');
  render(<FileEditorCore workspaceId="" filePath="/ws/a.ts" fileName="a.ts" initialContent={text} onSave={vi.fn()} onClose={vi.fn()} />);
  fireEvent.keyDown(document, { key: 'f', metaKey: true });
  fireEvent.change(screen.getByTestId('search-input'), { target: { value: 'line_4000 ' } });
  expect(screen.queryByTestId('long-text')).toBeNull();
  await screen.findByTestId('long-text');
  await waitFor(() => expect(show).toHaveBeenCalledWith(text.indexOf('line_4000 '), expect.anything()));
});
