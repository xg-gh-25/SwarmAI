/**
 * OutputPreview — the picked output beside the list, with the viewer and the services
 * mocked. Questions: does "Change this" go back to the chat that made it, and to a new
 * request when that chat is unknown, gone or cannot be opened; does the page stay when
 * nothing could take it; does "Open in Canvas" open the file and leave the page.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';

const svc = vi.hoisted(() => ({ fetchOutputSession: vi.fn(), getSession: vi.fn() }));
vi.mock('../../services/radar', () => ({ radarService: { fetchOutputSession: svc.fetchOutputSession } }));
vi.mock('../../services/chat', () => ({ chatService: { getSession: svc.getSession } }));
vi.mock('../file-viewer/FileViewer', () => ({
  default: (p: { readOnly?: boolean; initialFile: { filePath: string } }) => (
    <div data-testid="viewer" data-readonly={String(!!p.readOnly)}>{p.initialFile.filePath}</div>
  ),
}));

import { OPEN_FILE_EVENT, OutputPreview } from './OutputPreview';
import { groupOutcomes, type Outcome } from './outcomes';
import type { Product } from '../../services/radar';

const file = (path: string): Product => ({ path, role: 'Deliverables', kind: 'content', gitignored: false,
  firstProduced: '2026-09-29T10:00:00Z', lastTouched: '2026-09-29T10:00:00Z' });
const NAV = groupOutcomes([file('Projects/P/deliverables/2026-12-27-nav/index.html'), file('Projects/P/deliverables/2026-12-27-nav/a.png')])[0];
const SESSION = { id: 's1', title: 'Redesign the nav' };

let steps: string[];
const onOpenFile = (e: Event) => { steps.push(`open ${(e as CustomEvent).detail.path}`); };
beforeEach(() => {
  steps = [];
  svc.fetchOutputSession.mockReset().mockResolvedValue('s1');
  svc.getSession.mockReset().mockResolvedValue(SESSION);
  document.addEventListener(OPEN_FILE_EVENT, onOpenFile);
});
afterEach(() => { cleanup(); document.removeEventListener(OPEN_FILE_EVENT, onOpenFile); });

function show({ o = NAV, lands = true, resumes = true }: { o?: Outcome; lands?: boolean; resumes?: boolean } = {}) {
  const onDispatch = vi.fn((_prompt: string) => lands);
  const resumeSession = vi.fn((_session: unknown) => resumes);
  render(<OutputPreview o={o} file={o.main} close={() => { steps.push('close'); }} onBack={() => { steps.push('back'); }} onDispatch={onDispatch} resumeSession={resumeSession} />);
  return { onDispatch, resumeSession };
}
const change = async () => { await act(async () => { fireEvent.click(screen.getByTestId('output-change')); }); };
/** the chosen tab is on screen: the frames the file's opening waits for */
const frames = () => act(() => new Promise<void>((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(() => r())))));

describe('OutputPreview', () => {
  it('shows the outcome\'s name and its file, read-only', async () => {
    show();
    expect(screen.getByRole('heading')).toHaveTextContent('Nav');
    const viewer = await screen.findByTestId('viewer');
    expect(viewer).toHaveTextContent('Projects/P/deliverables/2026-12-27-nav/index.html');
    expect(viewer.dataset.readonly).toBe('true');
    // one of several files: which one is shown is said
    expect(screen.getByTestId('output-preview')).toHaveTextContent('index.html');
  });

  it('Open in Canvas leaves the page, then opens the file beside the chat', () => {
    const { onDispatch, resumeSession } = show();
    fireEvent.click(screen.getByTestId('output-canvas'));
    expect(steps).toEqual(['close', `open ${NAV.main.path}`]);
    expect(onDispatch).not.toHaveBeenCalled();
    expect(resumeSession).not.toHaveBeenCalled();
  });

  it('Change this goes back to the chat that made it, with the file open', async () => {
    svc.fetchOutputSession.mockImplementation(async (name: string) => (name === '2026-12-27-nav' ? 's1' : null));
    const { onDispatch, resumeSession } = show();
    await change();
    // its path first, then its name, which is dated
    expect(svc.fetchOutputSession.mock.calls.map((c) => c[0])).toEqual(['Projects/P/deliverables/2026-12-27-nav', '2026-12-27-nav']);
    // not yet: the tab just chosen is not rendered, and the file would open in the one left
    expect(steps).toEqual(['close']);
    await frames();
    expect(resumeSession).toHaveBeenCalledWith(SESSION);
    expect(onDispatch).not.toHaveBeenCalled();                               // no second request beside it
    expect(steps).toEqual(['close', `open ${NAV.main.path}`]);
  });

  it('a run\'s output is looked up by the run', async () => {
    show({ o: groupOutcomes([file('Knowledge/JobResults/so_0123456789ab/scan.md')])[0] });
    await change();
    expect(svc.fetchOutputSession.mock.calls).toEqual([['so_0123456789ab']]);
    await frames();
  });

  it.each([
    ['no chat is known', () => { svc.fetchOutputSession.mockResolvedValue(null); }, true],
    ['the lookup fails', () => { svc.fetchOutputSession.mockRejectedValue(new Error('down')); }, true],
    ['the chat was deleted', () => { svc.getSession.mockRejectedValue(new Error('404')); }, true],
    ['every tab is busy with another chat', () => {}, false],
  ])('when %s, the request is written in a chat instead', async (_why, arrange, resumes) => {
    arrange();
    const { onDispatch } = show({ resumes });
    await change();
    expect(onDispatch).toHaveBeenCalledTimes(1);
    expect(onDispatch.mock.calls[0][0]).toBe(`Change ${NAV.main.path}: `);
    await frames();
    expect(steps).toEqual(['close', `open ${NAV.main.path}`]);
  });

  it('stays, ready to try again, when no chat can take it', async () => {
    svc.fetchOutputSession.mockResolvedValue(null);
    show({ lands: false });
    await change();
    await frames();
    expect(steps).toEqual([]);
    await waitFor(() => expect(screen.getByTestId('output-change')).not.toBeDisabled());
  });

  it('one click is one request: the button waits while the chat is looked up', async () => {
    let answer = (_id: string | null) => {};
    svc.fetchOutputSession.mockReturnValue(new Promise((r) => { answer = r; }));
    show();
    fireEvent.click(screen.getByTestId('output-change'));
    expect(screen.getByTestId('output-change')).toBeDisabled();
    fireEvent.click(screen.getByTestId('output-change'));
    expect(svc.fetchOutputSession).toHaveBeenCalledTimes(1);
    await act(async () => { answer('s1'); });
    await frames();
    expect(steps).toEqual(['close', `open ${NAV.main.path}`]);
  });

  it('closes by its button, and the page stays', () => {
    show();
    fireEvent.click(screen.getByTestId('output-close'));
    expect(steps).toEqual(['back']);
  });
});
