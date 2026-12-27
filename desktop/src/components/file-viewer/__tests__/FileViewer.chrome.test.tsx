/**
 * FileViewer chrome de-duplication (v6 Canvas redesign, run_09431085).
 *
 * Business rules under test:
 *  - PANEL variant does NOT render the horizontal FileViewerTabBar (the OUTPUTS
 *    list is the file selector); MODAL variant still renders it.
 *  - The one bar (ViewerBar) is not added for view types that delegate to
 *    FileEditorCore (text/markdown/svg): those draw it themselves, and a second one
 *    would sit under it. Every other type gets it (csv → CsvRenderer, image, etc).
 *
 * The Gate-1 CRITICAL catch: the gate must key on the FileEditorCore set
 * {text,markdown,svg}, NOT isEditableType() (which also includes 'csv').
 *
 * FileEditorCore + lazy renderers are leaf-stubbed; api.get is mocked so the
 * content-load effect resolves synchronously enough for the bar.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useEffect } from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import FileViewer from '../FileViewer';

// Stub the heavy editor + renderers to leaf nodes.
vi.mock('../../common/FileEditorCore', () => ({
  default: () => <div data-testid="file-editor-core-stub" />,
}));
vi.mock('../FileViewerTabBar', () => ({
  default: () => <div data-testid="file-viewer-tabbar-stub" />,
}));
// Reports its size as the real one does, from an effect.
const { CsvStub } = vi.hoisted(() => ({
  CsvStub: ({ onStatusInfo }: { onStatusInfo?: (i: { rowColCount: string }) => void }) => {
    useEffect(() => { onStatusInfo?.({ rowColCount: '4 rows' }); }, [onStatusInfo]);
    return <div data-testid="csv-renderer-stub" />;
  },
}));
// Lazy renderers — stub the CSV one (the Gate-1 edge case).
vi.mock('../renderers/CsvRenderer', () => ({ default: CsvStub }));
vi.mock('../renderers/ImageRenderer', () => ({ default: () => <div data-testid="image-renderer-stub" /> }));
vi.mock('../renderers/PdfRenderer', () => ({ default: () => <div /> }));
vi.mock('../renderers/HtmlRenderer', () => ({ default: () => <div /> }));
vi.mock('../renderers/VideoRenderer', () => ({ default: () => <div /> }));
vi.mock('../renderers/AudioRenderer', () => ({ default: () => <div /> }));
vi.mock('../renderers/UnsupportedRenderer', () => ({ default: () => <div /> }));

// api.get: return content for /workspace/file, empty committed for the diff fetch.
vi.mock('../../../services/api', () => ({
  default: {
    get: vi.fn(async (url: string) => {
      if (url === '/workspace/file') return { data: { content: 'x', encoding: 'utf-8', size: 1, name: 'f', path: 'p' } };
      if (url === '/workspace/file/committed') return { data: { content: '' } };
      if (url === '/workspace/file/meta') return { data: { size: 1, mime_type: 'text/csv' } };
      return { data: {} };
    }),
  },
}));

const base = (fileName: string) => ({
  initialFile: { filePath: `/ws/${fileName}`, fileName },
  onClose: vi.fn(),
  variant: 'panel' as const,
});

beforeEach(() => vi.clearAllMocks());

describe('FileViewer — chrome dedup (v6)', () => {
  it('panel variant does NOT render the horizontal tab bar', () => {
    render(<FileViewer {...base('notes.md')} />);
    expect(screen.queryByTestId('file-viewer-tabbar-stub')).toBeNull();
  });

  it('modal variant DOES render the tab bar', () => {
    render(<FileViewer {...base('notes.md')} variant="modal" />);
    expect(screen.getByTestId('file-viewer-tabbar-stub')).toBeTruthy();
  });

  it('adds no second bar for markdown (FileEditorCore draws its own)', async () => {
    render(<FileViewer {...base('notes.md')} />);
    await waitFor(() => expect(screen.getByTestId('file-editor-core-stub')).toBeTruthy());
    expect(screen.queryByTestId('viewer-bar')).toBeNull();
  });

  it('adds no second bar for a .ts (text) file', async () => {
    render(<FileViewer {...base('app.ts')} />);
    await waitFor(() => expect(screen.getByTestId('file-editor-core-stub')).toBeTruthy());
    expect(screen.queryByTestId('viewer-bar')).toBeNull();
  });

  it('CSV has the bar', async () => {
    render(<FileViewer {...base('data.csv')} />);
    await waitFor(() => expect(screen.getByTestId('viewer-bar')).toBeTruthy());
    // and it did NOT route to FileEditorCore
    expect(screen.queryByTestId('file-editor-core-stub')).toBeNull();
  });

  it('the bar keeps what the renderer found when a read file is shown again', async () => {
    const { rerender } = render(<FileViewer {...base('data.csv')} />);
    await waitFor(() => expect(screen.getByTestId('viewer-bar-info').textContent).toContain('4 rows'));
    rerender(<FileViewer {...base('pic.png')} />);
    await waitFor(() => expect(screen.getByTestId('image-renderer-stub')).toBeTruthy());
    expect(screen.getByTestId('viewer-bar-info').textContent).not.toContain('4 rows');
    rerender(<FileViewer {...base('data.csv')} />);
    await waitFor(() => expect(screen.getByTestId('viewer-bar-info').textContent).toContain('4 rows'));
  });

  it('no attach where there is no chat to attach to (a file beside a page)', async () => {
    render(<FileViewer {...base('data.csv')} noChat />);
    await waitFor(() => expect(screen.getByTestId('bar-refresh')).toBeTruthy());
    fireEvent.click(screen.getByTestId('send-out'));
    expect(screen.getByTestId('send-out-path')).toBeTruthy();
    expect(screen.queryByTestId('send-out-attach')).toBeNull();
  });

  it('an image has the bar', async () => {
    render(<FileViewer {...base('pic.png')} />);
    await waitFor(() => expect(screen.getByTestId('viewer-bar')).toBeTruthy());
  });

  // ── Super Canvas (docs/design/super-canvas.md commit 3): the panel has NO file
  // header for any type (the Canvas list says which file is shown). A close request
  // (closeRequest prop, the Browsing row's × with no output left) closes it.
  it.each(['app.ts', 'notes.md', 'deck.html', 'pic.png', 'data.csv'])(
    'panel renders no file header for %s', async (fileName) => {
      render(<FileViewer {...base(fileName)} />);
      await waitFor(() => expect(screen.queryByTestId('file-chrome-header')).toBeNull());
      expect(screen.queryByLabelText('Close file')).toBeNull();
    });

  it('non-editor type: a close request fires onClose directly (canvas.close)', async () => {
    const onClose = vi.fn();
    const { rerender } = render(<FileViewer {...base('deck.html')} onClose={onClose} closeRequest={0} />);
    await waitFor(() => expect(screen.getByTestId('viewer-bar')).toBeTruthy());
    expect(onClose).not.toHaveBeenCalled(); // the mount value is a baseline, not a request
    rerender(<FileViewer {...base('deck.html')} onClose={onClose} closeRequest={1} />);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
