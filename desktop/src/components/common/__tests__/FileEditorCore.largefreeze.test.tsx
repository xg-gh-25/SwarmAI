/**
 * A large file in Edit: its text is never put into one element of the page. The browser's text
 * box (and the coloured copy of the text under it) lays out all of it at once; with 17 MB in it
 * the app stood still for good, with 2 MB for half a second at each key. longText keeps the lines
 * near the screen only.
 *
 * jsdom cannot measure a layout, so these say which element holds the text. What each engine does
 * with it is measured by scripts/canvas-large-files.
 */
import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import FileEditorCore, { HIGHLIGHT_MAX_CHARS } from '../FileEditorCore';

function renderCore(fileName: string, initialContent: string) {
  return render(
    <FileEditorCore
      filePath={`src/${fileName}`}
      fileName={fileName}
      initialContent={initialContent}
      onSave={vi.fn().mockResolvedValue(undefined)}
      onClose={vi.fn()}
    />,
  );
}

const HUGE = 'const a = 1;\n'.repeat(Math.ceil((HIGHLIGHT_MAX_CHARS + 5000) / 12));
const SMALL = 'const a = 1;\nconst b = 2;\n';

const inPage = () => document.body.textContent!.length;

describe('the text of a large file in Edit', () => {
  it('is in an editor that takes typing and holds a small part of it', async () => {
    renderCore('archive.ts', HUGE);
    const text = await screen.findByTestId('long-text-content');
    expect(text.getAttribute('contenteditable')).toBe('true');
    expect(text.textContent).toContain('const a = 1;');
    expect(inPage()).toBeLessThan(HUGE.length / 4);
    expect(screen.queryByTestId('file-editor-textarea')).toBeNull();
    expect(screen.queryByTestId('editor-highlight-layer')).toBeNull();
  });

  it('a short file typed past the limit keeps its text box, which shows its own text', () => {
    renderCore('mod.ts', SMALL);
    fireEvent.change(screen.getByTestId('file-editor-textarea'), { target: { value: HUGE } });
    const box = screen.getByTestId('file-editor-textarea');
    expect(box.className).not.toContain('text-transparent');
    expect(screen.getByTestId('editor-highlight-layer').textContent).toBe('');
  });

  it('a small file is unchanged: the coloured copy paints the text', () => {
    renderCore('mod.ts', SMALL);
    expect(screen.getByTestId('file-editor-textarea').className).toContain('text-transparent');
  });

  it('wraps between words, not inside them', () => {
    renderCore('mod.ts', SMALL);
    for (const id of ['file-editor-textarea', 'editor-highlight-layer']) {
      expect(screen.getByTestId(id).className).toContain('break-words');
      expect(screen.getByTestId(id).className).not.toContain('break-all');
    }
  });
});
