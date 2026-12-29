/** Changes of a long file (../FileEditorCore, DiffView): all of it is there, near the screen drawn. */
import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import FileEditorCore from '../FileEditorCore';

describe('the changes of a long file', () => {
  it('on one line: what changed is drawn with a little round it, not 400,000 characters', () => {
    const was = `{"a":"${'x'.repeat(200_000)}","name":"old","b":"${'y'.repeat(200_000)}"}`;
    render(
      <FileEditorCore filePath="src/a.json" fileName="a.json" workspaceId="ws" initialContent={was.replace('"old"', '"new"')} committedContent={was} readonly onSave={vi.fn()} onClose={vi.fn()} />,
    );
    fireEvent.click(screen.getByTestId('editor-view-changes'));
    const said = (kind: string) => screen.getByTestId('diff-view').querySelector(`[data-diff="${kind}"]`)!.textContent!;
    expect(said('removed')).toContain('"name":"old"');
    expect(said('added')).toContain('"name":"new"');
    expect(said('added').length).toBeLessThan(7000);
  });

  it('are all there, the rows near the screen on the page', () => {
    const was = Array.from({ length: 12_000 }, (_, i) => `const line_${i + 1} = "some words";`);
    const now = was.map((l, i) => (i % 10 === 1 ? l.replace('some', 'other') : l));
    render(
      <FileEditorCore filePath="src/mod.ts" fileName="mod.ts" workspaceId="ws" initialContent={now.join('\n')} committedContent={was.join('\n')} readonly onSave={vi.fn()} onClose={vi.fn()} />,
    );
    fireEvent.click(screen.getByTestId('editor-view-changes'));
    const view = screen.getByTestId('diff-view');
    const rows = [...view.querySelectorAll('[data-row]')];
    expect(rows.length).toBeGreaterThan(20);
    expect(rows.length).toBeLessThan(300);
    expect(view.querySelector('[data-diff="removed"]')!.textContent).toContain('line_2 = "some words"');
    expect(view.querySelector('[data-diff="added"]')!.textContent).toContain('line_2 = "other words"');
  });
});
