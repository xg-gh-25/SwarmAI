/**
 * A file outside the workspace, opened anywhere on this computer.
 *
 * Questions: does every type say plainly that it is outside and so read-only, and a workspace
 * file not; does what loads by address (picture, page, Word document, player) carry the file's
 * ticket, and a picture inside a Markdown document get one when it is refused; is a file this
 * computer does not let the backend read said in the backend's own words?
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });

let outside = true;
let ticket = 't1';
let refuse: number | null = null;
const asked: string[] = [];
vi.mock('../../../services/api', () => ({
  default: {
    get: vi.fn(async (url: string, config?: { params?: { path?: string } }) => {
      asked.push(`${url} ${config?.params?.path ?? ''}`);
      if (url === '/workspace/file/meta') {
        if (refuse) throw Object.assign(new Error('This computer does not let SwarmAI read this file'), { statusCode: refuse });
        return { data: { size: 5, mime_type: 'x/y', absolute_path: config?.params?.path, outside, ...(outside && { ticket }) } };
      }
      if (url === '/workspace/file') return { data: { content: '# hi\n\n![pic](pic.png)', revision: 'r', readonly: outside, outside } };
      if (url === '/workspace/file/preview') return { data: { kind: 'html' } };
      return { data: { content: '' } };
    }),
  },
  isApiError: () => false,
}));
import FileViewer from '../FileViewer';

const open = (filePath: string) =>
  render(<FileViewer onClose={vi.fn()} initialFile={{ filePath, fileName: filePath.split('/').pop()! }} />);
const LINE = 'This file is outside the workspace, so it is read-only here.';

beforeEach(() => { outside = true; ticket = 't1'; refuse = null; asked.length = 0; });

describe('a file outside the workspace', () => {
  it.each(['/Volumes/work/a.png', '/Volumes/work/a.html', '/Volumes/work/a.docx', '/Volumes/work/a.mp4', '/Volumes/work/a.mp3'])(
    '%s says so and is loaded with its ticket', async (path) => {
      const { container } = open(path);
      expect(await screen.findByText(LINE)).toBeInTheDocument();
      await waitFor(() => {
        const src = container.querySelector('img[src*="/raw"], iframe, video source, audio source')?.getAttribute('src');
        const url = new URL(src!, 'http://x');
        expect([url.searchParams.get('path'), url.searchParams.get('ticket')]).toEqual([path, 't1']);
      });
    });

  it('a text says so too, not that it is SwarmAI\'s own', async () => {
    open('/tmp/note.md');
    expect(await screen.findByText(LINE)).toBeInTheDocument();
    expect(screen.queryByText(/System Default/)).toBeNull();
  });

  it('a picture inside a document gets its ticket when it is refused, a new one after a restart, and no end of them', async () => {
    open('/tmp/docs/note.md');
    const img = await screen.findByAltText('pic');
    expect(img.getAttribute('src')).not.toContain('ticket');
    fireEvent.error(img);
    const src = () => screen.getByAltText('pic').getAttribute('src');
    await waitFor(() => expect(src()).toContain('ticket=t1'));
    ticket = 't2';
    fireEvent.error(screen.getByAltText('pic'));
    await waitFor(() => expect(src()).toContain('ticket=t2'));
    // refused with the ticket that is right: no picture, and nothing asks on
    fireEvent.error(screen.getByAltText('pic'));
    await waitFor(() => expect(asked.filter((a) => a === '/workspace/file/meta /tmp/docs/pic.png')).toHaveLength(3));
    expect(src()).toContain('ticket=t2');
  });

  it.each(['a.png', 'a.zip'])('%s the computer refuses says why', async (name) => {
    refuse = 403;
    const { container } = open(`/Volumes/work/${name}`);
    expect(await screen.findByText('This computer does not let SwarmAI read this file')).toBeInTheDocument();
    expect(container.querySelector('img')).toBeNull();
  });
});

it('a workspace file has no such line, no ticket, and its pictures ask for none', async () => {
  outside = false;
  const { container, unmount } = open('Knowledge/a.png');
  await waitFor(() => expect(container.querySelector('img')).not.toBeNull());
  expect(container.querySelector('img')!.getAttribute('src')).not.toContain('ticket');
  expect(screen.queryByTestId('readonly-banner')).toBeNull();
  unmount();
  open('Knowledge/note.md');
  fireEvent.error(await screen.findByAltText('pic'));
  expect(asked).not.toContain('/workspace/file/meta Knowledge/pic.png');
});
