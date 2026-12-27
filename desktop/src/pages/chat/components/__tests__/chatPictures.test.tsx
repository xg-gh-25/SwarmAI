/**
 * Pictures of the chat — shown in a sent message and in the message box, and opened in the
 * Canvas with one click (services/chatPictures).
 *
 * Methodology: the real message bubble, attachment card and Markdown renderer over a stand-in
 * api; what is asked of the Canvas is read from the `swarm:open-file` event it listens to.
 *
 * Questions: does a picture that was sent, read back or not, open as the file the backend names,
 * in the chat it was clicked in; does one in the message box; a file of the workspace by its own
 * path; does a comment made there name that file; is a Hive's picture only named; is a picture
 * that is gone a name and no broken image?
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
import api from '../../../../services/api';
import { UserMessageView } from '../UserMessageView';
import { ChatTabContext } from '../../chatTabContext';
import { RemoteContentContext } from '../../remoteContentContext';
import { FileAttachmentPreview } from '../../../../components/chat/FileAttachmentPreview';
import MarkdownRenderer from '../../../../components/common/MarkdownRenderer';
import { openAttachment } from '../../../../services/chatPictures';
import type { ContentBlock, Message, UnifiedAttachment } from '../../../../types';

vi.mock('../../../../services/api', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }));
vi.mock('../../../../services/tauri', () => ({ getApiBaseUrl: () => 'http://localhost:18321' }));

const SHA = 'a'.repeat(64);
const PATH = 'Attachments/2026-12-27/shot.png';
let opened: unknown[];
let toasts: unknown[];
const onOpen = (e: Event) => opened.push((e as CustomEvent).detail);
const onToast = (e: Event) => toasts.push((e as CustomEvent).detail);

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  opened = []; toasts = [];
  document.addEventListener('swarm:open-file', onOpen);
  document.addEventListener('swarm:toast', onToast);
  vi.mocked(api.post).mockReset().mockResolvedValue({ data: { path: PATH } });
});
afterEach(() => {
  cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks();
  document.removeEventListener('swarm:open-file', onOpen);
  document.removeEventListener('swarm:toast', onToast);
});

const message = (...content: unknown[]): Message => ({ id: 'm1', role: 'user', timestamp: '', content: content as ContentBlock[] });
const kept = { type: 'image', source: { type: 'attachment_ref', media_type: 'image/png', sha256: SHA, bytes: 3 }, _filename: 'shot.png' };
const inTab = (m: Message, remote = false) => render(
  <RemoteContentContext.Provider value={remote}><ChatTabContext.Provider value="t1"><UserMessageView message={m} /></ChatTabContext.Provider></RemoteContentContext.Provider>);

describe('in a sent message', () => {
  it('one read back is shown by its reference and opens as the file it is', async () => {
    inTab(message({ type: 'text', text: 'look' }, kept));
    expect(screen.getByAltText('shot.png').getAttribute('src')).toBe(`http://localhost:18321/api/canvas/pictures/${SHA}`);
    fireEvent.click(screen.getByTestId('chat-picture'));
    fireEvent.click(screen.getByTestId('chat-picture'));             // a double click asks once
    await waitFor(() => expect(opened).toEqual([{ path: PATH, tabId: 't1', unfold: true }]));
    expect(vi.mocked(api.post).mock.calls).toEqual([['/canvas/pictures', { name: 'shot.png', sha256: SHA }]]);
  });

  it('one just sent is given to the backend by its bytes', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ blob: async () => new Blob(['abc'], { type: 'image/png' }) })));
    inTab(message({ type: 'image', source: { type: 'url', url: 'blob:x' }, _filename: 'shot.png' }));   // no words at all
    fireEvent.click(screen.getByTestId('chat-picture'));
    await waitFor(() => expect(opened).toHaveLength(1));
    expect(vi.mocked(api.post).mock.calls[0][1]).toEqual({ name: 'shot.png', data: btoa('abc'), media_type: 'image/png' });
  });

  it('one that cannot be opened says so', async () => {
    vi.mocked(api.post).mockRejectedValue(new Error('404'));
    inTab(message(kept));
    fireEvent.click(screen.getByTestId('chat-picture'));
    await waitFor(() => expect(toasts).toHaveLength(1));
    expect(opened).toEqual([]);
  });

  it('showing a message loads nothing from elsewhere', () => {
    inTab(message({ type: 'text', text: 'x' }, { type: 'image', source: { type: 'url', url: 'https://evil.test/x.png' } },
      { type: 'image', source: { type: 'base64', media_type: 'text/html', data: 'AAAA' } }));
    expect(document.querySelector('img')).toBeNull();
  });

  it('one that is gone, or a Hive\'s, is a name and nothing to click', () => {
    inTab(message(kept));
    fireEvent.error(screen.getByAltText('shot.png'));
    expect(screen.queryByTestId('chat-picture')).toBeNull();
    expect(screen.getByText('shot.png')).toBeTruthy();
    cleanup();
    inTab(message(kept), true);
    expect(document.querySelector('img')).toBeNull();
    expect(screen.queryByTestId('chat-picture')).toBeNull();
    expect(screen.getByText('shot.png')).toBeTruthy();
  });
});

describe('in the message box', () => {
  const att = (more: Partial<UnifiedAttachment>) => ({ id: 'a1', name: 'shot.png', type: 'image', deliveryStrategy: 'base64_image', size: 3, mediaType: 'image/png', isLoading: false, preview: 'blob:x', ...more }) as UnifiedAttachment;

  it('a pasted one opens as a file; a workspace one by its own path, and is shown', async () => {
    const row = (a: UnifiedAttachment) => render(<FileAttachmentPreview attachments={[a]} onRemove={() => {}} onOpenPicture={(x) => openAttachment(x, 't1')} />);
    row(att({ base64: 'YWJj' }));
    fireEvent.click(screen.getByTestId('attachment-open-a1'));
    await waitFor(() => expect(opened).toEqual([{ path: PATH, tabId: 't1', unfold: true }]));
    expect(vi.mocked(api.post).mock.calls[0][1]).toEqual({ name: 'shot.png', data: 'YWJj', media_type: 'image/png' });
    cleanup();
    row(att({ workspacePath: 'Reports/home.png', deliveryStrategy: 'path_hint', preview: 'home.png' }));
    expect(screen.getByAltText('shot.png').getAttribute('src')).toContain('/file/raw?path=Reports%2Fhome.png');
    fireEvent.click(screen.getByTestId('attachment-open-a1'));
    expect(opened[1]).toEqual({ path: 'Reports/home.png', tabId: 't1', unfold: true });
    expect(api.post).toHaveBeenCalledTimes(1);
  });

  it('nothing to open: still being read, not a picture, or a Hive\'s chat', () => {
    const row = (a: UnifiedAttachment, can = true) => { cleanup(); render(<FileAttachmentPreview attachments={[a]} onRemove={() => {}} onOpenPicture={can ? () => {} : undefined} />); return screen.queryByTestId('attachment-open-a1'); };
    expect(row(att({ isLoading: true }))).toBeNull();
    expect(row(att({ type: 'pdf', base64: 'x' }))).toBeNull();
    expect(row(att({ base64: 'x' }), false)).toBeNull();
    expect(row(att({ base64: 'x' }))).not.toBeNull();
  });
});

describe('in an answer', () => {
  it('a picture that is a file here opens in the Canvas; one from elsewhere does nothing', () => {
    render(<MarkdownRenderer content={'![home](/ws/Out/home%20page.png) ![far](https://x.test/a.png)'} />);
    fireEvent.click(screen.getByAltText('home'));
    fireEvent.keyDown(screen.getByAltText('home'), { key: 'Enter' });
    fireEvent.click(screen.getByAltText('far'));
    expect(opened).toEqual([{ path: '/ws/Out/home page.png', unfold: true }, { path: '/ws/Out/home page.png', unfold: true }]);
    expect(screen.getByAltText('home').getAttribute('src')).toContain(encodeURIComponent('/ws/Out/home page.png'));
  });
});
