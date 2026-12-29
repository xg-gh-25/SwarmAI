/**
 * Canvas proprioception run 2 — the agent's Canvas commands (canvas-proprioception.md §4, §7).
 *
 * - T4  a command applies synchronously in the handler (no await on the stream path);
 * - open-canvas unfolds; fold-canvas folds (ignored when closed); canvas-tab-* picks
 *   the tab with an honest reason when the Canvas is closed / folded;
 * - T7  an agent open never replaces unsaved edits and never raises the "discard?"
 *       prompt; a background tab's command lands on that tab only;
 * - T10 a USER open (no `by`) over unsaved edits still raises the prompt;
 * - T11 while the active tab streams, a width-changing command (open / fold / an
 *       open-file on a folded Canvas) waits — reported `pending` — and applies when
 *       the answer finishes; a non-width change (tab) applies at once; a user layout
 *       change drops the waiting one; a newer one replaces it; the deferred open
 *       re-checks unsaved edits when it applies; focus never moves.
 *
 * - an agent open whose file is not there yet (404) is tried again for about 5 s, and once
 *   more when the answer ends; a person's click, a newer open and the person's own change of
 *   the Canvas end it at once; what Canvas opens by itself meanwhile does not.
 *
 * Drives the real hook + the real dispatcher (utils/uiCommands).
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import type { Mock } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useCanvasHost } from '../useCanvasHost';
import api from '../../services/api';
import { resetCanvasSession } from '../../services/canvasSession';
import { installFakeCanvasBackend } from '../../test-utils/fakeCanvasBackend';
import { dispatchUiCommand } from '../../utils/uiCommands';

vi.mock('../../services/api', () => ({
  default: { get: vi.fn().mockResolvedValue({ data: { resolved_path: 'resolved.md' } }) },
}));

let fake: ReturnType<typeof installFakeCanvasBackend>;
beforeEach(() => {
  vi.clearAllMocks(); resetCanvasSession(); fake = installFakeCanvasBackend(api.get as Mock);
  const get = api.get as Mock;
  const prev = get.getMockImplementation()!;
  get.mockImplementation((url: string, cfg: { params?: { path?: string } }) => url === '/workspace/file/resolve'
    ? Promise.resolve({ data: { resolved_path: cfg?.params?.path } }) : prev(url, cfg));
});
afterEach(() => fake.uninstall());

function mount(streaming = false) {
  return renderHook(({ s }) => useCanvasHost({ activeTabId: 'A', sessionId: 's-A', isStreaming: s }), { initialProps: { s: streaming } });
}
const snap = (r: { current: ReturnType<typeof useCanvasHost> }) => r.current.getCanvasSnapshot()!;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

describe('T4 + command semantics', () => {
  it('open-canvas applies in the handler: the state is open right after dispatch', () => {
    const { result } = mount();
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    act(() => result.current.setCollapse({ railed: true }));
    act(() => {
      dispatchUiCommand('open-canvas', undefined, 'A');
      expect(result.current.getCanvasSnapshot()!.visible).toBe('open'); // same tick
    });
    expect(result.current.collapse.railed).toBe(false);
  });

  it('fold-canvas folds; ignored when closed; already folded is applied with a note', () => {
    const { result } = mount();
    act(() => { dispatchUiCommand('fold-canvas', undefined, 'A'); });
    expect(result.current.getCanvasSnapshotFor('A')!.commands).toEqual([{ cmd: 'fold-canvas', result: 'ignored', reason: 'Canvas is closed' }]);
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    act(() => { result.current.takeCanvasSnapshotFor('A'); dispatchUiCommand('fold-canvas', undefined, 'A'); });
    expect(snap(result).visible).toBe('rail');
    act(() => { dispatchUiCommand('fold-canvas', undefined, 'A'); });
    expect(snap(result).commands).toEqual([
      { cmd: 'fold-canvas', result: 'applied' },
      { cmd: 'fold-canvas', result: 'applied', reason: 'already folded' },
    ]);
  });

  it.each([
    ['closed', (h: { current: ReturnType<typeof useCanvasHost> }) => h.current.close()],
    ['folded by the agent', () => { dispatchUiCommand('fold-canvas', undefined, 'A'); }],
  ])('the full row ends when the Canvas is %s: the next file opens beside the chat', (_n, end) => {
    const { result } = mount();
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    act(() => result.current.setCollapse({ full: true }));
    expect(result.current.collapse.full).toBe(true);
    act(() => { end(result); });
    act(() => result.current.setFile({ filePath: 'b.md', fileName: 'b.md' }));
    expect(result.current.collapse).toMatchObject({ full: false, railed: false });
  });

  it('text put in the message box to finish, or a file attached, brings the chat back; a sent message does not', async () => {
    const { result } = mount();
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    const inject = async (outcome: string) => {
      act(() => result.current.setCollapse({ full: true }));
      await act(async () => { window.dispatchEvent(new CustomEvent('swarm:inject-chat-input', { detail: { text: 'x', outcome } })); });
      return result.current.collapse.full;
    };
    expect(await inject('sent')).toBe(true);
    expect(await inject('appended')).toBe(false);
    expect(await inject('filled')).toBe(false);
    for (const name of ['swarm:attach-file', 'swarm:ask-about-file', 'swarm:attach-terminal']) {
      act(() => result.current.setCollapse({ full: true }));
      act(() => { window.dispatchEvent(new CustomEvent(name, { detail: { path: 'a.md' } })); });
      expect(result.current.collapse.full, name).toBe(false);
    }
  });

  it('canvas-tab-* picks the tab and says when it is not visible yet', () => {
    const { result } = mount();
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    act(() => { dispatchUiCommand('canvas-tab-changes', undefined, 'A'); });
    expect(result.current.canvasTab).toBe('changes');
    act(() => result.current.setCollapse({ railed: true }));
    act(() => { dispatchUiCommand('canvas-tab-artifacts', undefined, 'A'); });
    expect(snap(result).commands).toEqual([
      { cmd: 'canvas-tab-changes', result: 'applied' },
      { cmd: 'canvas-tab-artifacts', result: 'applied', reason: 'Canvas is folded; the tab shows when it unfolds' },
    ]);
  });
});

describe('T7 / T10 — unsaved edits', () => {
  it('an agent open over unsaved edits is ignored with no prompt; a user open still asks', async () => {
    const { result } = mount();
    act(() => result.current.setFile({ filePath: 'mine.md', fileName: 'mine.md' }));
    act(() => result.current.setFileDirty(true));
    act(() => { dispatchUiCommand('open-canvas-file', 'other.md', 'A'); });
    await flush();
    expect(result.current.pendingOpen).toBeNull();
    expect(result.current.file!.filePath).toBe('mine.md');
    expect(snap(result).commands[0]).toMatchObject({ result: 'ignored', reason: expect.stringMatching(/unsaved edits/) });
    // the user's own open (any other swarm:open-file sender) keeps the prompt
    act(() => { document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path: 'other.md' } })); });
    await flush();
    expect(result.current.pendingOpen?.filePath).toBe('other.md');
  });

  it('a background tab command lands on that tab only', () => {
    const { result } = mount();
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    act(() => { dispatchUiCommand('fold-canvas', undefined, 'B'); });
    expect(snap(result).visible).toBe('open');
    expect(result.current.getCanvasSnapshotFor('B')!.commands[0]).toMatchObject({ cmd: 'fold-canvas', result: 'ignored' });
  });
});

describe('T11 — no chat-width change while the answer streams', () => {
  it('open waits (pending) and applies when the answer finishes; a tab switch applies at once', () => {
    const { result, rerender } = mount(true);
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    act(() => result.current.setCollapse({ railed: true }));
    act(() => { dispatchUiCommand('open-canvas', undefined, 'A'); dispatchUiCommand('canvas-tab-changes', undefined, 'A'); });
    expect(snap(result).visible).toBe('rail');
    expect(result.current.canvasTab).toBe('changes');
    expect(snap(result).commands).toEqual([
      { cmd: 'open-canvas', result: 'pending', reason: 'applies when your answer finishes' },
      { cmd: 'canvas-tab-changes', result: 'applied', reason: 'Canvas is folded; the tab shows when it unfolds' },
    ]);
    rerender({ s: false });
    expect(snap(result).visible).toBe('open');
    expect(snap(result).commands[0]).toEqual({ cmd: 'open-canvas', result: 'applied' }); // same entry, settled
  });

  it('fold waits too; a user layout change drops the waiting command', () => {
    const { result, rerender } = mount(true);
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    act(() => { dispatchUiCommand('fold-canvas', undefined, 'A'); });
    expect(snap(result).visible).toBe('open');
    act(() => result.current.setCollapse({ outputsCollapsed: true })); // not a width change: keeps waiting
    expect(snap(result).commands[0].result).toBe('pending');
    act(() => result.current.close()); // the user closes the Canvas
    rerender({ s: false });
    expect(snap(result).visible).toBe('hidden');
    expect(snap(result).commands).toEqual([{ cmd: 'fold-canvas', result: 'ignored', reason: 'the user changed the Canvas first' }]);
  });

  it('so does closing a text that is no file, which has no path to tell it from nothing', () => {
    const { result, rerender } = mount(true);
    act(() => result.current.setFile({ filePath: '', fileName: 'Atlas Brain', sees: { sessionId: 's', part: 'brain', given: true } }));
    act(() => { dispatchUiCommand('fold-canvas', undefined, 'A'); });
    act(() => result.current.setFile(null));
    rerender({ s: false });
    expect(snap(result).commands[0]).toMatchObject({ result: 'ignored', reason: 'the user changed the Canvas first' });
  });

  it('a newer waiting command replaces the older one', () => {
    const { result, rerender } = mount(true);
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    act(() => { dispatchUiCommand('fold-canvas', undefined, 'A'); });
    act(() => { result.current.setCollapse({ railed: true }); }); // user folds (drops it)
    act(() => { dispatchUiCommand('open-canvas', undefined, 'A'); dispatchUiCommand('open-canvas', undefined, 'A'); });
    expect(snap(result).commands.map((c) => c.result)).toEqual(['ignored', 'ignored', 'pending']);
    rerender({ s: false });
    expect(snap(result).visible).toBe('open');
  });

  it('an open-file on a folded Canvas waits, then re-checks unsaved edits when it applies', async () => {
    const { result, rerender } = mount(true);
    act(() => result.current.setFile({ filePath: 'mine.md', fileName: 'mine.md' }));
    act(() => result.current.setCollapse({ railed: true }));
    act(() => { dispatchUiCommand('open-canvas-file', 'other.md', 'A'); });
    await flush();
    expect(snap(result).commands[0]).toMatchObject({ result: 'pending' });
    act(() => result.current.setFileDirty(true)); // the user starts editing meanwhile
    rerender({ s: false });
    expect(result.current.file!.filePath).toBe('mine.md');
    expect(snap(result).commands[0]).toMatchObject({ result: 'ignored', reason: expect.stringMatching(/unsaved edits/) });
  });

  it('commands never move focus', () => {
    const input = document.createElement('textarea');
    document.body.appendChild(input);
    input.focus();
    const { result } = mount();
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    act(() => {
      dispatchUiCommand('fold-canvas', undefined, 'A');
      dispatchUiCommand('open-canvas', undefined, 'A');
      dispatchUiCommand('canvas-tab-changes', undefined, 'A');
    });
    expect(document.activeElement).toBe(input);
    input.remove();
  });
});

describe('an agent open whose file is not there yet', () => {
  const NOT_THERE = Object.assign(new Error('not found'), { response: { status: 404 } });
  let there: Set<string>;
  let asked: string[];
  let toasts: string[];
  const onToast = (e: Event) => toasts.push((e as CustomEvent).detail.message);
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    there = new Set(); asked = []; toasts = [];
    const get = api.get as Mock;
    const prev = get.getMockImplementation()!;
    get.mockImplementation((url: string, cfg: { params?: { path?: string } }) => {
      if (url !== '/workspace/file/resolve') return prev(url, cfg);
      const path = cfg.params!.path!;
      asked.push(path);
      return there.has(path) ? Promise.resolve({ data: { resolved_path: path } }) : Promise.reject(NOT_THERE);
    });
    document.addEventListener('swarm:toast', onToast);
  });
  afterEach(() => { document.removeEventListener('swarm:toast', onToast); vi.useRealTimers(); });
  const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  const agentOpens = async (path: string, tab = 'A') => { act(() => { dispatchUiCommand('open-canvas-file', path, tab); }); await pass(0); };
  const opens = async (detail: object) => { act(() => { document.dispatchEvent(new CustomEvent('swarm:open-file', { detail })); }); await pass(0); };
  const last = (r: Parameters<typeof snap>[0], tab = 'A') => r.current.getCanvasSnapshotFor(tab)?.commands.at(-1);
  const shown = (r: Parameters<typeof snap>[0]) => r.current.file?.filePath;

  it('is pending, and opens once the file is written', async () => {
    const { result } = mount();
    await agentOpens('new.html');
    expect(last(result)).toMatchObject({ result: 'pending', reason: expect.stringMatching(/not there yet/) });
    expect(result.current.file).toBeNull();
    there.add('new.html');
    await pass(300);
    expect(shown(result)).toBe('new.html');
    expect(last(result)).toEqual({ cmd: 'open-canvas-file', result: 'applied' });
    expect(toasts).toEqual([]);
    const n = asked.length;
    await pass(20_000);
    expect(asked).toHaveLength(n);
  });

  it('is given up after about 5 seconds: not found, said once', async () => {
    const { result } = mount();
    await agentOpens('never.html');
    await pass(4900);
    expect(last(result)).toMatchObject({ result: 'pending' });
    expect(toasts).toEqual([]);
    await pass(200);
    expect(last(result)).toEqual({ cmd: 'open-canvas-file', result: 'ignored', reason: 'file not found' });
    expect(toasts).toHaveLength(1);
    expect(asked).toHaveLength(5);
    await pass(20_000);
    expect(asked).toHaveLength(5);
  });

  it('while the answer runs on, it is looked for once more when the answer ends', async () => {
    const { result, rerender } = mount(true);
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    await agentOpens('late.html');
    await pass(60_000);
    expect(last(result)).toMatchObject({ result: 'pending' });
    expect(asked).toHaveLength(5);
    there.add('late.html');
    rerender({ s: false });
    await pass(0);
    expect(shown(result)).toBe('late.html');
    expect(last(result)).toMatchObject({ result: 'applied' });
  });

  it('and when it is not there then either, that is the end', async () => {
    const { result, rerender } = mount(true);
    await agentOpens('never.html');
    await pass(60_000);
    rerender({ s: false });
    await pass(0);
    expect(last(result)).toMatchObject({ result: 'ignored', reason: 'file not found' });
    expect(asked).toHaveLength(6);
  });

  it('a click of the person is told at once, and not tried again', async () => {
    const { result } = mount();
    await opens({ path: 'nope.html' });
    expect(toasts).toHaveLength(1);
    await pass(20_000);
    expect(asked).toHaveLength(1);
    expect(result.current.file).toBeNull();
  });

  it.each([
    ['the person opens another file', () => opens({ path: 'mine.md' }), /newer open/, 'mine.md'],
    ['the agent opens another file', () => agentOpens('mine.md'), undefined, 'mine.md'],
    ['the person closes the Canvas', async (r: Parameters<typeof snap>[0]) => { act(() => r.current.close()); await pass(0); }, /user changed the Canvas/, undefined],
  ])('is over when %s', async (_n, act_, reason, shows) => {
    there.add('mine.md');
    const { result } = mount();
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    await agentOpens('new.html');
    await act_(result);
    const first = result.current.getCanvasSnapshotFor('A')!.commands[0];
    expect(first).toMatchObject({ result: 'ignored', reason: expect.stringMatching(reason ?? /newer open/) });
    there.add('new.html');
    await pass(20_000);
    expect(shown(result)).toBe(shows);
    expect(toasts).toEqual([]);
  });

  it('what Canvas opens by itself meanwhile does not take its turn', async () => {
    there.add('other.md');
    const { result } = mount();
    await agentOpens('new.html');
    await opens({ path: 'other.md', auto: true });
    expect(shown(result)).toBe('other.md');
    expect(last(result)).toMatchObject({ result: 'pending' });
    there.add('new.html');
    await pass(1000);
    expect(shown(result)).toBe('new.html');
    expect(last(result)).toMatchObject({ result: 'applied' });
  });

  it('nor does it come over the agent\'s file when it was slower', async () => {
    const { result } = mount();
    await agentOpens('new.html');
    let answer!: (v: object) => void;
    (api.get as Mock).mockImplementationOnce(() => new Promise((r) => { answer = r; }));
    await opens({ path: 'other.md', auto: true });
    there.add('new.html');
    await pass(300);
    expect(shown(result)).toBe('new.html');
    await act(async () => { answer({ data: { resolved_path: 'other.md' } }); await vi.advanceTimersByTimeAsync(0); });
    expect(shown(result)).toBe('new.html');
  });

  it('in a tab that is not on screen, the last look is when the person is back and the answer over', async () => {
    const { result, rerender } = renderHook(({ tab, s }) => useCanvasHost({ activeTabId: tab, sessionId: `s-${tab}`, isStreaming: s }), { initialProps: { tab: 'A', s: false } });
    await agentOpens('late.html', 'B');
    await pass(60_000);
    expect(last(result, 'B')).toMatchObject({ result: 'pending' });
    expect(toasts).toEqual([]);
    there.add('late.html');
    rerender({ tab: 'B', s: true });
    await pass(0);
    expect(shown(result)).toBeUndefined();
    rerender({ tab: 'B', s: false });
    await pass(0);
    expect(shown(result)).toBe('late.html');
    rerender({ tab: 'A', s: false });
    expect(result.current.file).toBeNull();
  });

  describe('while its first request is on its way', () => {
    /** The next request is answered when the test says so: 404, or found. */
    const hold = () => {
      let answer!: (found: boolean) => void;
      (api.get as Mock).mockImplementationOnce((_u: string, cfg: { params: { path: string } }) => new Promise((res, rej) => {
        answer = (found) => (found ? res({ data: { resolved_path: cfg.params.path } }) : rej(NOT_THERE));
      }));
      return async (found: boolean) => { await act(async () => { answer(found); await vi.advanceTimersByTimeAsync(0); }); };
    };

    it('a second open of the agent replaces it, also when its own answer comes last', async () => {
      const { result, rerender } = mount(true);
      const first = hold();
      await agentOpens('one.html');
      await agentOpens('two.html');
      await first(false);
      await pass(60_000);
      expect(result.current.getCanvasSnapshotFor('A')!.commands).toMatchObject([{ result: 'ignored', reason: 'replaced by a newer open' }, { result: 'pending' }]);
      there.add('two.html');
      rerender({ s: false });
      await pass(0);
      expect(shown(result)).toBe('two.html');
      expect(toasts).toEqual([]);
    });

    it.each([
      ['closes the Canvas', (r: Parameters<typeof snap>[0]) => { act(() => r.current.close()); return pass(0); }, undefined],
      ['clicks another file', () => opens({ path: 'mine.md' }), 'mine.md'],
    ])('the person who %s has it their way', async (_n, does, shows) => {
      there.add('mine.md');
      const { result } = mount();
      act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
      const first = hold();
      await agentOpens('new.html');
      await does(result);
      await first(false);
      there.add('new.html');
      await pass(20_000);
      expect(shown(result)).toBe(shows);
      expect(last(result)).toMatchObject({ result: 'ignored' });
      expect(toasts).toEqual([]);
    });

    it('what Canvas opens by itself does not take its turn', async () => {
      there.add('other.md');
      const { result } = mount();
      const first = hold();
      await agentOpens('new.html');
      await opens({ path: 'other.md', auto: true });
      await first(false);
      there.add('new.html');
      await pass(300);
      expect(shown(result)).toBe('new.html');
    });
  });

  it('found, and waiting for the answer to end: what Canvas opens by itself does not end that', async () => {
    there.add('other.md');
    const { result, rerender } = mount(true);
    await agentOpens('new.html');
    there.add('new.html');
    await pass(300);
    expect(last(result)).toMatchObject({ result: 'pending', reason: expect.stringMatching(/answer finishes/) });
    await opens({ path: 'other.md', auto: true });
    expect(shown(result)).toBe('other.md');
    rerender({ s: false });
    await pass(0);
    expect(shown(result)).toBe('new.html');
    expect(last(result)).toMatchObject({ result: 'applied' });
  });

  it.each([['its file', false], ['the answer to end', true]])('waiting for %s, it is over when the person opens the Canvas', async (_n, found) => {
    there.add('mine.md');
    const { result, rerender } = mount(true);
    await agentOpens('new.html');
    if (found) { there.add('new.html'); await pass(300); }
    expect(last(result)).toMatchObject({ result: 'pending' });
    act(() => { window.dispatchEvent(new CustomEvent('swarm:open-canvas')); });   // the button that counts the outputs
    await opens({ path: 'mine.md', auto: true });                                  // what the panel then shows by itself
    there.add('new.html');
    rerender({ s: false });
    await pass(20_000);
    expect(shown(result)).toBe('mine.md');
    expect(last(result)).toMatchObject({ result: 'ignored', reason: expect.stringMatching(/user changed/) });
  });

  it('of two that Canvas opens by itself meanwhile, the newer one stays', async () => {
    there.add('newer.md');
    const { result } = mount();
    await agentOpens('never.html');
    let answer!: (v: object) => void;
    (api.get as Mock).mockImplementationOnce(() => new Promise((r) => { answer = r; }));
    await opens({ path: 'older.md', auto: true });
    await opens({ path: 'newer.md', auto: true });
    await act(async () => { answer({ data: { resolved_path: 'older.md' } }); await vi.advanceTimersByTimeAsync(0); });
    expect(shown(result)).toBe('newer.md');
  });

  it('the last look began while its tab was not on screen: it is looked for once more', async () => {
    const { result, rerender } = renderHook(({ tab }) => useCanvasHost({ activeTabId: tab, sessionId: `s-${tab}`, isStreaming: false }), { initialProps: { tab: 'A' } });
    await agentOpens('late.html', 'B');
    await pass(2600);
    let refuse!: () => void;
    (api.get as Mock).mockImplementationOnce(() => new Promise((_res, rej) => { refuse = () => rej(NOT_THERE); }));
    await pass(2500);
    there.add('late.html');
    rerender({ tab: 'B' });
    await act(async () => { refuse(); await vi.advanceTimersByTimeAsync(0); });
    expect(shown(result)).toBe('late.html');
  });

  it('is over when the person goes to read the changes', async () => {
    const { result } = mount();
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    await agentOpens('new.html');
    act(() => result.current.setCanvasTab('changes'));
    there.add('new.html');
    await pass(20_000);
    expect(result.current.canvasTab).toBe('changes');
    expect(last(result)).toMatchObject({ result: 'ignored', reason: expect.stringMatching(/user changed/) });
  });

  it('given up, it is not in the way of what Canvas opens by itself', async () => {
    const { result } = mount();
    await agentOpens('never.html');
    let answer!: (v: object) => void;
    (api.get as Mock).mockImplementationOnce(() => new Promise((r) => { answer = r; }));
    await opens({ path: 'other.md', auto: true });
    await pass(6000);
    await act(async () => { answer({ data: { resolved_path: 'other.md' } }); await vi.advanceTimersByTimeAsync(0); });
    expect(shown(result)).toBe('other.md');
  });

  it('the answer ended during the last look: it is looked for once more', async () => {
    const { result, rerender } = mount(true);
    act(() => result.current.setFile({ filePath: 'a.md', fileName: 'a.md' }));
    await agentOpens('late.html');
    await pass(2600);
    let refuse!: () => void;
    (api.get as Mock).mockImplementationOnce(() => new Promise((_res, rej) => { refuse = () => rej(NOT_THERE); }));
    await pass(2500);
    there.add('late.html');
    rerender({ s: false });
    await act(async () => { refuse(); await vi.advanceTimersByTimeAsync(0); });
    expect(shown(result)).toBe('late.html');
  });

  it('nothing is asked after the app went away', async () => {
    const { unmount } = mount();
    await agentOpens('never.html');
    unmount();
    await pass(20_000);
    expect(asked).toHaveLength(1);
    expect(toasts).toEqual([]);
  });
});

describe('a page that failed to load is in the snapshot of its file', () => {
  it('until the page reports that it loaded, and only for that file', () => {
    const { result } = mount();
    act(() => result.current.setFile({ filePath: 'a.html', fileName: 'a.html' }));
    const failed = { why: 'refused' as const, text: 'TypeError: x' };
    act(() => result.current.setFileView({ path: 'a.html', failed }));
    expect(snap(result).file).toMatchObject({ path: 'a.html', failed });
    act(() => result.current.setFileView({ path: 'a.html' }));
    expect(snap(result).file).not.toHaveProperty('failed');
    act(() => result.current.setFileView({ path: 'a.html', failed }));
    act(() => result.current.setFile({ filePath: 'b.html', fileName: 'b.html' }));
    expect(snap(result).file).not.toHaveProperty('failed');
  });
});
