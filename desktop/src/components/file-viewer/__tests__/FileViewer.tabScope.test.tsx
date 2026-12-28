/**
 * FileViewer tabScopeKey — chat-tab scope clearing (run_0fb40bbc, guard fixed run_6619da3b).
 *
 * When `tabScopeKey` CHANGES, the viewer drops the file it holds (tab A's file doesn't
 * bleed into tab B); on the FIRST render it must NOT wipe a fresh open. Observed via the
 * mocked FileEditorCore, which prints the file it was given.
 *
 * Heavy children (editor core, api) are mocked to leaf stubs.
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import FileViewer from '../FileViewer';
import api from '../../../services/api';

vi.mock('../../common/FileEditorCore', () => ({
  default: ({ fileName }: { fileName: string }) => <div data-testid="editor-core">{fileName}</div>,
}));
vi.mock('../../../services/api', () => ({
  default: {
    get: vi.fn(async (url: string) => (
      url === '/workspace/file' ? { data: { content: 'x', size: 1 } } : { data: { content: '' } })),
  },
}));

const md = (name: string) => ({ filePath: `/ws/${name}`, fileName: name });

describe('FileViewer tabScopeKey', () => {
  it('shows a file, then drops it on tabScopeKey change (no bleed)', async () => {
    const { rerender } = render(<FileViewer onClose={() => {}} tabScopeKey="tab-A" initialFile={md('a.md')} />);
    expect(await screen.findByText('a.md')).toBeTruthy();

    // Switch chat tab → tabScopeKey changes, new tab has its own file b.md.
    rerender(<FileViewer onClose={() => {}} tabScopeKey="tab-B" initialFile={md('b.md')} />);
    expect(await screen.findByText('b.md')).toBeTruthy();
    expect(screen.queryByText('a.md')).toBeNull();

    // ... or no file at all: tab A's must not stay on screen.
    rerender(<FileViewer onClose={() => {}} tabScopeKey="tab-C" initialFile={undefined} />);
    expect(screen.queryByTestId('editor-core')).toBeNull();
  });

  it('the same file in another tab is shown again, from the cache (no second fetch)', async () => {
    const get = vi.mocked(api.get);
    get.mockClear();
    const { rerender } = render(<FileViewer onClose={() => {}} tabScopeKey="tab-A" initialFile={md('a.md')} />);
    expect(await screen.findByText('a.md')).toBeTruthy();
    rerender(<FileViewer onClose={() => {}} tabScopeKey="tab-B" initialFile={md('a.md')} />);
    expect(await screen.findByText('a.md')).toBeTruthy();
    expect(get.mock.calls.filter(([url]) => url === '/workspace/file')).toHaveLength(1);
  });

  it('does NOT clear on the first render (undefined→first scope must not wipe a fresh open)', async () => {
    render(<FileViewer onClose={() => {}} tabScopeKey="tab-A" initialFile={md('a.md')} />);
    expect(await screen.findByText('a.md')).toBeTruthy();
  });
});
