/**
 * The send-out menu of a file's bar (docs/design/2026-12-27-canvas-review-in-place.md §7):
 * which entries a view gets, what each does, and that what is handed to Swarm lands in the
 * message box unsent. The menu's Escape and focus are the layer stack's (hooks/useLayer).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ToastProvider } from '../../../contexts/ToastContext';
import { ToastStack } from '../../common/ToastStack';
import { INJECT_CHAT_INPUT, type InjectChatInputDetail } from '../../../pages/chat/injectChatInput';

let config: Record<string, unknown>;
let disk: string;
const put = vi.fn();
vi.mock('../../../services/api', () => ({
  default: {
    get: vi.fn(async (url: string) => (url === '/settings' ? { data: config }
      : url === '/workspace/file' ? { data: { content: disk } } : { data: {} })),
    put: (...a: unknown[]) => put(...a),
  },
}));
const desktop = vi.fn(() => false);
vi.mock('../../../services/tauri', async (original) => ({ ...await original<object>(), isDesktop: () => desktop() }));
vi.mock('../../../utils/clipboard', () => ({ copyToClipboard: vi.fn(async () => true), copyRichToClipboard: vi.fn(async () => true), copyRichWhenReady: vi.fn(async (making: Promise<unknown>) => { await making; return true; }) }));
const saveCopyToFolder = vi.fn();
const downloadCopy = vi.fn();
vi.mock('../utils/saveCopy', () => ({ saveCopyToFolder: (...a: unknown[]) => saveCopyToFolder(...a), downloadCopy: (...a: unknown[]) => downloadCopy(...a), lastFolder: () => '/Users/me/Deck', FileTooLarge: class extends Error {} }));
const revealInFolder = vi.fn(async (_: string) => {});
vi.mock('../../../utils/openExternal', () => ({ revealInFolder: (p: string) => revealInFolder(p), openExternal: vi.fn(), openInSystemApp: vi.fn() }));

import { SendOut, SendOutView } from '../SendOut';
import { CanvasShown } from '../CanvasBeside';
import FileEditorCore from '../../common/FileEditorCore';
import api from '../../../services/api';
import { copyRichToClipboard, copyRichWhenReady } from '../../../utils/clipboard';
import { documentOf, MarkdownDocument } from '../../common/longMarkdown/markdownDocument';

const landed: InjectChatInputDetail[] = [];
const box = (e: Event) => {
  const detail = (e as CustomEvent<InjectChatInputDetail>).detail;
  landed.push({ ...detail });
  detail.outcome = 'filled';
};

beforeEach(() => {
  disk = '# Plan\n\n**bold**\n';
  config = { send_out_destinations: [{ name: 'Wiki', how: 'Put it on the team page' }] };
  put.mockReset().mockImplementation(async (_url: string, body: Record<string, unknown>) => { config = { ...config, ...body }; return { data: config }; });
  desktop.mockReturnValue(false);
  landed.length = 0;
  window.addEventListener(INJECT_CHAT_INPUT, box);
});
afterEach(() => { window.removeEventListener(INJECT_CHAT_INPUT, box); cleanup(); vi.clearAllMocks(); });

type Props = Partial<Parameters<typeof SendOut>[0]>;
const attach = vi.fn();
async function openMenu(props: Props = {}, view: { noChat?: boolean } = {}) {
  render(
    <ToastProvider><ToastStack />
      <SendOutView.Provider value={{ attach, ...view }}>
        <SendOut filePath="docs/plan.md" fileName="plan.md" {...props} />
      </SendOutView.Provider>
    </ToastProvider>,
  );
  fireEvent.click(screen.getByTestId('send-out'));
  if (!view.noChat) await waitFor(() => expect(screen.queryAllByTestId('send-out-destination').length).toBe((config.send_out_destinations as unknown[]).length));
  return screen.getByTestId('send-out-menu');
}
const entries = () => screen.getAllByRole('menuitem').map((el) => el.getAttribute('data-testid'));
const key = (k: string) => fireEvent.keyDown(document.activeElement!, { key: k });

describe('which entries a view gets', () => {
  it('a Markdown file in a chat, in a browser', async () => {
    await openMenu();
    expect(entries()).toEqual(['send-out-copy', 'send-out-path', 'send-out-attach', 'send-out-download',
      'send-out-word', 'send-out-mail', 'send-out-destination', 'send-out-remove', 'send-out-add']);
  });

  it('an image in the desktop app: no formatting to copy, a folder and the default app instead of a download', async () => {
    desktop.mockReturnValue(true);
    await openMenu({ filePath: 'a.png', fileName: 'a.png' });
    expect(entries().slice(0, 4)).toEqual(['send-out-path', 'send-out-attach', 'send-out-save', 'send-out-open']);
    expect(screen.getByTestId('send-out-save').textContent).toContain('last: Deck');
  });

  it('a page opens in the browser; a Word file is not exported to Word', async () => {
    await openMenu({ filePath: 'a.html', fileName: 'a.html' });
    expect(screen.getByTestId('send-out-open').textContent).toContain('Open in the browser');
    expect(screen.getByTestId('send-out-copy')).toBeTruthy();
    cleanup();
    await openMenu({ filePath: 'a.docx', fileName: 'a.docx' });
    expect(screen.queryByTestId('send-out-word')).toBeNull();
    expect(screen.queryByTestId('send-out-copy')).toBeNull();
  });

  it('no chat, no chat entries', async () => {
    await openMenu({}, { noChat: true });
    expect(entries()).toEqual(['send-out-copy', 'send-out-path', 'send-out-download']);
  });

  it('says that an unsaved change is not in it', async () => {
    await openMenu({ unsaved: true });
    expect(screen.getByTestId('send-out-unsaved').textContent).toContain('Your unsaved change is not in it.');
    cleanup();
    await openMenu();
    expect(screen.queryByTestId('send-out-unsaved')).toBeNull();
  });
});

describe('handed to Swarm', () => {
  it.each([
    ['send-out-word', 'Export `docs/plan.md` to Word'],
    ['send-out-mail', 'Write a mail draft from `docs/plan.md`. It goes to: '],
    ['send-out-destination', 'Send `docs/plan.md` to Wiki: Put it on the team page'],
  ])('%s lands in the message box, after what is typed, unsent', async (id, text) => {
    await openMenu();
    fireEvent.click(screen.getByTestId(id));
    expect(landed).toHaveLength(1);
    expect(landed[0]).toMatchObject({ text, focus: true, append: true });
    expect(landed[0].autoSend).toBeFalsy();
    expect(screen.queryByTestId('send-out-menu')).toBeNull();
    expect(screen.getByText('The request is in the message box, not sent yet')).toBeTruthy();
  });

  it('says so when no message box took it', async () => {
    window.removeEventListener(INJECT_CHAT_INPUT, box);
    await openMenu();
    fireEvent.click(screen.getByTestId('send-out-word'));
    expect(screen.getByText('No message box is open to take the request')).toBeTruthy();
  });

  it('a destination is added to the stored list, not to the one shown, and removed from it', async () => {
    await openMenu();
    config = { send_out_destinations: [...config.send_out_destinations as [], { name: 'Other window', how: 'x' }] };
    fireEvent.click(screen.getByTestId('send-out-add'));
    expect(document.activeElement).toBe(screen.getByTestId('send-out-name'));
    fireEvent.change(screen.getByTestId('send-out-name'), { target: { value: ' Boss ' } });
    fireEvent.change(screen.getByTestId('send-out-how'), { target: { value: 'Mail it as a PDF' } });
    fireEvent.submit(screen.getByTestId('send-out-name').closest('form')!);
    await waitFor(() => expect(screen.getAllByTestId('send-out-destination').map((d) => d.textContent)).toEqual(
      ['outboxWiki', 'outboxOther window', 'outboxBoss']));
    expect(put.mock.calls[0]).toEqual(['/settings', { send_out_destinations: [
      { name: 'Wiki', how: 'Put it on the team page' }, { name: 'Other window', how: 'x' }, { name: 'Boss', how: 'Mail it as a PDF' }] }]);
    fireEvent.click(screen.getAllByTestId('send-out-remove')[0]);
    await waitFor(() => expect(screen.getAllByTestId('send-out-destination')).toHaveLength(2));
    expect((config.send_out_destinations as { name: string }[]).map((d) => d.name)).toEqual(['Other window', 'Boss']);
  });

  it('a list that could not be kept says so and changes nothing', async () => {
    await openMenu();
    put.mockRejectedValueOnce(new Error('403'));
    fireEvent.click(screen.getByTestId('send-out-remove'));
    await screen.findByText('The list of destinations was not changed');
    expect(screen.getAllByTestId('send-out-destination')).toHaveLength(1);
  });
});

describe('done here', () => {
  it('copies the file as it is on disk, with its formatting and as text', async () => {
    await openMenu();
    await act(async () => {});
    fireEvent.click(screen.getByTestId('send-out-copy'));
    // in the click itself: WebKit refuses the clipboard once anything was awaited
    expect(copyRichToClipboard).toHaveBeenCalledTimes(1);
    const [html, text] = vi.mocked(copyRichToClipboard).mock.calls[0];
    expect(html).toContain('<h1>Plan</h1>');
    expect(html).toContain('<strong>bold</strong>');
    expect(text).toBe('# Plan\n\n**bold**\n');
    await screen.findByText('Copied with its formatting');
  });

  const LONG = (words: string) => `# ${words}\n\n${Array.from({ length: 9000 }, (_, i) => `- **${words} ${i}** some words of it, and more of them\n`).join('')}`;

  it('a long document is made while the menu is open, a little at a time, and copied in the click', async () => {
    const text = LONG('Ready');
    disk = text;
    const run = vi.spyOn(MarkdownDocument.prototype, 'run');
    await openMenu();
    await waitFor(() => expect(documentOf(text)?.done).toBe(true));
    expect(run.mock.calls.length).toBeGreaterThan(2);
    expect(Math.max(...run.mock.calls.map(([ms]) => ms))).toBeLessThan(50);
    await act(async () => {});
    fireEvent.click(screen.getByTestId('send-out-copy'));
    expect(copyRichToClipboard).toHaveBeenCalledTimes(1);
    const [html, plain] = vi.mocked(copyRichToClipboard).mock.calls[0];
    expect(plain).toBe(text);
    expect(html.startsWith('<h1>Ready</h1><ul><li><strong>Ready 0</strong> some')).toBe(true);
    expect(html.match(/<li>/g)).toHaveLength(9000);
    await screen.findByText('Copied with its formatting');
  });

  it('chosen before that, it says that it is being made, and then that it is copied', async () => {
    const text = LONG('Early');
    disk = text;
    let go = () => {};
    vi.mocked(copyRichWhenReady).mockImplementationOnce(async (making) => { const made = await making; await new Promise<void>((r) => { go = r; }); return made.html.includes('Early 8999'); });
    await openMenu();
    fireEvent.click(screen.getByTestId('send-out-copy'));
    expect(copyRichWhenReady).toHaveBeenCalledTimes(1);
    await screen.findByText('Making the formatted copy…');
    await waitFor(() => expect(documentOf(text)?.done).toBe(true));
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); go(); });
    await screen.findByText('Copied with its formatting');
    expect(screen.queryByText('Making the formatted copy…')).toBeNull();
  });

  it('the menu closed without it, the rest is not read', async () => {
    const text = LONG('Closed');
    disk = text;
    await openMenu();
    await waitFor(() => expect(documentOf(text)).toBeTruthy());
    fireEvent.click(screen.getByTestId('send-out-path'));
    const pause = (ms: number) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
    await pause(60);
    const { at } = documentOf(text)!;
    await pause(300);
    expect(documentOf(text)!.at).toBe(at);
    expect(at).toBeLessThan(text.length);
  });

  it('a copy the clipboard refused is not reported as made', async () => {
    vi.mocked(copyRichToClipboard).mockResolvedValueOnce(false);
    await openMenu();
    fireEvent.click(screen.getByTestId('send-out-copy'));
    await screen.findByText('Could not copy it with its formatting');
  });

  it('attaches without claiming it worked (the message box answers), and says where the saved copy is with a way to show it', async () => {
    desktop.mockReturnValue(true);
    saveCopyToFolder.mockResolvedValue('/Users/me/Deck/plan 2.md');
    await openMenu();
    fireEvent.click(screen.getByTestId('send-out-attach'));
    expect(attach).toHaveBeenCalledWith('docs/plan.md', 'plan.md');
    expect(screen.queryByText(/^Attached/)).toBeNull();
    fireEvent.click(screen.getByTestId('send-out'));
    fireEvent.click(screen.getByTestId('send-out-save'));
    await screen.findByText('Saved: /Users/me/Deck/plan 2.md');
    fireEvent.click(screen.getByRole('button', { name: /^Show in/ }));
    expect(revealInFolder).toHaveBeenCalledWith('/Users/me/Deck/plan 2.md');
  });
});

describe('what is said', () => {
  it('a download is announced when it starts, and a failed one is said', async () => {
    let fail = (_: Error) => {};
    downloadCopy.mockReturnValue(new Promise((_, reject) => { fail = reject; }));
    await openMenu();
    fireEvent.click(screen.getByTestId('send-out-download'));
    expect(screen.getByText('Downloading plan.md')).toBeTruthy();
    await act(async () => fail(new Error('404')));
    expect(screen.getByText('The copy was not saved')).toBeTruthy();
  });

  it('destinations that could not be read are said to be, not shown as none', async () => {
    vi.mocked(api.get).mockImplementationOnce(async () => ({ data: { content: '' } })).mockRejectedValueOnce(new Error('500'));
    config = { send_out_destinations: [] };
    render(<SendOut filePath="docs/plan.md" fileName="plan.md" />);
    fireEvent.click(screen.getByTestId('send-out'));
    expect(await screen.findByTestId('send-out-unread')).toBeTruthy();
  });

  it('Undo puts a removed destination back once, however often it is clicked', async () => {
    await openMenu();
    fireEvent.click(screen.getByTestId('send-out-remove'));
    await waitFor(() => expect(screen.queryByTestId('send-out-destination')).toBeNull());
    const undo = await screen.findByRole('button', { name: 'Undo' });
    fireEvent.click(undo);
    fireEvent.click(undo);
    await screen.findByText('Wiki is back');
    expect(config.send_out_destinations).toEqual([{ name: 'Wiki', how: 'Put it on the team page' }]);
    expect(put).toHaveBeenCalledTimes(2); // the removal and one way back
  });

  it('a full list says so instead of offering one more', async () => {
    config = { send_out_destinations: Array.from({ length: 20 }, (_, i) => ({ name: `D${i}`, how: 'x' })) };
    await openMenu();
    expect(screen.queryByTestId('send-out-add')).toBeNull();
    expect(screen.getByText(/^20 destinations is the most/)).toBeTruthy();
  });
});

describe('keyboard and focus', () => {
  it('Tab closes the menu, with the focus on the button', async () => {
    await openMenu();
    key('Tab');
    expect(screen.queryByTestId('send-out-menu')).toBeNull();
    expect(document.activeElement).toBe(screen.getByTestId('send-out'));
  });

  it('a click in the document of the editor closes it', () => {
    render(<FileEditorCore filePath="a.ts" fileName="a.ts" initialContent="x" onSave={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(screen.getByTestId('send-out'));
    expect(screen.getByTestId('send-out-menu')).toBeTruthy();
    fireEvent.mouseDown(screen.getByTestId('file-editor-textarea'));
    expect(screen.queryByTestId('send-out-menu')).toBeNull();
  });

  it('a click in a framed page closes it and leaves the focus in the page', async () => {
    await openMenu();
    const page = document.body.appendChild(document.createElement('iframe'));
    page.focus();
    fireEvent.blur(window);
    expect(screen.queryByTestId('send-out-menu')).toBeNull();
    expect(document.activeElement).toBe(page);
    page.remove();
  });

  it('folded away with the Canvas, it does not come back by itself', () => {
    const at = (shown: boolean) => <CanvasShown.Provider value={shown}><SendOut filePath="a.png" fileName="a.png" /></CanvasShown.Provider>;
    const { rerender } = render(at(true));
    fireEvent.click(screen.getByTestId('send-out'));
    rerender(at(false));
    rerender(at(true));
    expect(screen.queryByTestId('send-out-menu')).toBeNull();
  });

  it('Escape closes the menu and gives the focus back to the button', async () => {
    await openMenu();
    expect(document.activeElement).toBe(screen.getByTestId('send-out-copy'));
    key('Escape');
    expect(screen.queryByTestId('send-out-menu')).toBeNull();
    expect(document.activeElement).toBe(screen.getByTestId('send-out'));
  });

  it('Escape in the form goes back to the menu, the next one closes it', async () => {
    await openMenu();
    fireEvent.click(screen.getByTestId('send-out-add'));
    key('Escape');
    expect(screen.queryByTestId('send-out-name')).toBeNull();
    expect(document.activeElement).toBe(screen.getByTestId('send-out-add'));
    key('Escape');
    expect(screen.queryByTestId('send-out-menu')).toBeNull();
    expect(document.activeElement).toBe(screen.getByTestId('send-out'));
  });

  it('the arrows go by entries, right reaches a destination\'s remove', async () => {
    await openMenu();
    const at = () => document.activeElement?.getAttribute('data-testid');
    key('ArrowUp');
    expect(at()).toBe('send-out-add');
    key('ArrowUp');
    expect(at()).toBe('send-out-destination');
    key('ArrowRight');
    expect(at()).toBe('send-out-remove');
    key('ArrowDown');
    expect(at()).toBe('send-out-add');
    key('Home');
    expect(at()).toBe('send-out-copy');
  });

  it('a click elsewhere closes it', async () => {
    await openMenu();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByTestId('send-out-menu')).toBeNull();
  });
});
