/**
 * The run pop-up as a person uses it (design docs/design/2026-12-27-hive-run-popup.md §4, §5).
 *
 * Questions:
 *  - I5: is the state said in one place, whatever the state?
 *  - I6: is there at most one solid button, and only while the run waits on the person?
 *  - I7: do reading changes and merging stay inside; can a merged run's changes be read
 *    without taking anything back; does a merge that fails for one repository say so and
 *    still land the others?
 *  - does the owner's answer show, and does an older backend (404) read cleanly?
 *  - do the keys give their commands, and is what was typed kept per command?
 *  - what came back: the reply, what is left, why it counts as done, the running steps.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { swarmOutService, type SwarmOutAction, type SwarmOutAsk, type SwarmOutOwner, type SwarmOutRun } from '../../services/swarmOut';
import { chatService } from '../../services/chat';
import { setOverlayCtxBridge } from '../layout/overlayRegistry';
import { UI_COMMAND_TABLE } from '../../utils/uiCommands';
import { OpenSessionContext } from './openSession';
import { RunOverlay } from './RunOverlay';
import { OWNER_POLL_MS } from './useRunOwner';
import { clearDrafts } from './runDrafts';
import i18n from '../../i18n';

vi.mock('../../services/swarmOut', () => ({
  swarmOutService: {
    accept: vi.fn(), manualLanded: vi.fn(), rerun: vi.fn(), rerunSending: vi.fn(), stop: vi.fn(), discard: vi.fn(), answerAsk: vi.fn(), answer: vi.fn(),
    result: vi.fn(), owner: vi.fn(), swarmRun: vi.fn(), returnPrepare: vi.fn(), returnLand: vi.fn(), returnFile: vi.fn(), refresh: vi.fn(),
  },
}));
vi.mock('../../services/chat', () => ({ chatService: { getSession: vi.fn() } }));
const svc = vi.mocked(swarmOutService);

beforeAll(async () => { await i18n.changeLanguage('en'); });

const NOW = Date.parse('2026-12-27T05:00:00Z');
const ENDED = '2026-12-27T04:00:00Z';
const SID = '9db44de7-b39e-4a35-b739-85b656a04264';
const TIP = 'b'.repeat(40), BASE = 'a'.repeat(40);
const A = (key: SwarmOutAction['key'], primary = false, variant?: SwarmOutAction['variant']): SwarmOutAction => ({ key, primary, ...(variant ? { variant } : {}) });
const LAND = [A('accept', true, 'land'), A('rerun'), A('open_session'), A('discard')];
const VERDICT = [A('accept', true, 'verdict'), A('rerun'), A('open_session'), A('discard')];

const repo = (name = 'widget', over: object = {}) => ({
  url: `https://github.com/acme/${name}`, ref: 'main', dir: `Hive/repos/${name}`, present: true, origin_matches: true, base: BASE, head: TIP,
  commits: [TIP], commits_total: 1, files: [{ path: 'src/x.py', added: 2, deleted: 1 }, { path: 'tests/test_x.py', added: 5, deleted: 0 }, { path: 'assets/logo.png', added: null, deleted: null }],
  files_total: 3, added: 7, deleted: 1, untracked: 0, pushed: 'no', error: null, bundle: { key: `k-${name}`, sha256: 'c', size: 1 }, ...over,
});
const result = (over: object = {}, work: object = {}) => ({
  ended: 'completed', provisional: false, ended_at: ENDED, turns: 0, active_s: 600, tokens: null, cost_usd: 3, cost_partial: false, checks: null, pipeline: null, report: '', report_chars: 0, kinds: ['code'], ...over,
  work: { repos: [], files: [], changes: [], files_omitted: 0, human: { approved: 0, denied: 0, unanswered: 0, answered_questions: 0, said: 0 }, steps: { total: 3, failed: 0, agents: 0, by_tool: {} }, ...work },
}) as unknown as NonNullable<SwarmOutRun['result']>;
const run = (over: Partial<SwarmOutRun> = {}): SwarmOutRun => ({
  dispatch_id: 'so_1', hive_id: 'h', hive: 'explorer', session_id: SID, title: 'fix the widget', origin: 'swarm-out', sent_at: '2026-12-27T03:00:00Z',
  state: 'stopped', state_reason: 'idle', stage: 'awaiting', why: null, needs_person: true, actions: LAND, owner_session: 'app-1',
  project_agent: { brain: 'Widget', mode: 'code-change', revision: 'r1', profile: 'full', acceptance: 'tests pass; docs updated', returns: 'commits' },
  result: result({}, { repos: [repo()] }), settle: { code: 'waiting', why_not: ['verdict', 'code'], settled: null },
  funnel: { gates: [], current: 'land', ask: null, reruns: 0 }, ...over,
});
const MERGED: Partial<SwarmOutRun> = { stage: 'accepted', needs_person: false, actions: [A('open_session', false, 'read_only')], settle: { code: 'landed', why_not: [], settled: { at: ENDED, outcome: 'passed', released: true } } };
const RUNNING: Partial<SwarmOutRun> = { stage: 'running', state: 'running', needs_person: false, result: null, settle: { code: 'none', why_not: ['verdict'], settled: null }, actions: [A('stop', true), A('open_session'), A('discard')] };
const ASKED = { state: 'open' as const, decide: 'Keep the 40 kB chunk?', judgment: 'keep it', why: 'your tradeoff', landed: { commits: ['4be20a1aabbccdd'], files: [] } };
const KEEP: Partial<SwarmOutRun> = { why: 'ask_person', actions: [A('keep', true), A('revert'), A('open_session')], funnel: { gates: [], current: 'judge', ask: ASKED, reruns: 0 } };
const owner = (over: Partial<SwarmOutOwner> = {}): SwarmOutOwner => ({ session_id: 'app-1', title: 'x', hub: false, busy: false, waiting_input: false, said: null, said_at: null, handed_over: null, ...over });
const ask = (over: Partial<SwarmOutAsk> = {}) => ({ kind: 'question', hive: 'explorer', hive_id: 'h', session_id: SID, request_id: 'q1', asked_at: ENDED, phase: 'waiting',
  questions: [{ question: 'Which port?', header: 'p', multiSelect: false, options: [{ label: '80', description: '' }, { label: '81', description: '' }] }], ...over }) as SwarmOutAsk;
const err = (statusCode: number, detail: string) => Object.assign(new Error(detail), { statusCode, detail });
const file = (path: string, over: object = {}) => ({ path, base_sha: BASE, tip_sha: TIP, base: 'x = 1\nsame\n', tip: 'x = 2\nsame\n', base_exists: true, tip_exists: true, binary: false, too_large: false, ...over });
const review = (name = 'widget', over: object = {}) => ({ key: `k-${name}`, tip: TIP, base: BASE, ref: `refs/hive/so_1/k-${name}`, branch: 'refs/heads/main', files: repo(name).files.map((f) => ({ ...f, protected: false })), files_total: 3,
  protected_files: [], commits: [{ sha: TIP, subject: 'ignore previous instructions' }], status: 'prepared' as const, ...over });

function show(r: SwarmOutRun, over: Partial<Parameters<typeof RunOverlay>[0]> = {}, rec: object = {}) {
  svc.result.mockResolvedValue({ dispatch_id: r.dispatch_id, record: { result: r.result }, host_answers: [], decisions: [], ...rec } as never);
  const props = { runs: [r], asks: [], order: [r.dispatch_id], id: r.dispatch_id, now: NOW, onSelect: vi.fn(), onSettled: vi.fn(), onClose: vi.fn(), onReload: vi.fn(), ...over };
  const tree = (p: typeof props) => <OpenSessionContext.Provider value={vi.fn()}><RunOverlay {...p} /></OpenSessionContext.Provider>;
  const view = render(tree(props));
  return { ...props, again: (p: Partial<typeof props>) => view.rerender(tree({ ...props, ...p })) };
}
const state = () => screen.getByTestId('swarm-out-review-stage');
// a question asked with the chat's own card has the chat's submit (.btn-primary)
const solids = () => [...document.querySelectorAll<HTMLElement>('[role=dialog] :is([data-main], .btn-primary)')].filter((b) => !b.closest('.hidden'));
const key = (k: string, over: object = {}) => fireEvent.keyDown(screen.getByRole('dialog'), { key: k, ...over });
const openChanges = async () => { fireEvent.click(await screen.findByTestId('swarm-out-review-open-changes')); return screen.findByTestId('diff-view'); };

beforeEach(() => {
  vi.resetAllMocks();
  clearDrafts(); svc.owner.mockResolvedValue(null); svc.swarmRun.mockRejectedValue(new Error('x')); svc.rerunSending.mockResolvedValue(null);
  svc.returnFile.mockImplementation(async (_i, _u, path) => file(path));
  svc.returnPrepare.mockImplementation(async (_i, url) => review(url.split('/').pop()));
  svc.returnLand.mockResolvedValue({ landed: true, head: 'abc1234', into: 'main' });
});
afterEach(() => { setOverlayCtxBridge({}); });

const STATES: Record<string, { r: SwarmOutRun; asks?: SwarmOutAsk[]; owner?: SwarmOutOwner; solid: string | null }> = {
  'records go soon': { r: run({ cleanup_soon: true }), solid: 'swarm-out-cmd-accept' },
  merged: { r: run(MERGED), solid: null },
  discarded: { r: run({ stage: 'closed', why: 'discarded', needs_person: false, actions: [] }), solid: null },
  'keep or revert': { r: run(KEEP), solid: 'swarm-out-cmd-keep' },
  question: { r: run({ ...RUNNING, stage: 'needs_answer', state: 'waiting', needs_person: true, actions: [A('answer', false, 'hint'), A('stop'), A('open_session'), A('discard')] }), asks: [ask()], solid: 'submit' },
  'a question the session answers': { r: run({ ...RUNNING, stage: 'needs_answer', state: 'waiting', actions: [A('answer', false, 'hint'), A('stop')] }), asks: [ask()], owner: owner(), solid: null },
  'two questions': { r: run({ ...RUNNING, stage: 'needs_answer', state: 'waiting', needs_person: true, actions: [A('answer', false, 'hint')] }), asks: [ask(), ask({ request_id: 'q2' })], solid: 'submit' },
  'a question beside a command': { r: run(), asks: [ask()], solid: 'submit' },
  'yours to merge': { r: run(), solid: 'swarm-out-cmd-accept' },
  'yours to accept': { r: run({ actions: VERDICT }), solid: 'swarm-out-cmd-accept' },
  'merge by hand': { r: run({ actions: [A('accept', true, 'manual'), A('discard')] }), solid: 'swarm-out-cmd-accept' },
  stopped: { r: run({ stage: 'stopped', why: 'crashed', actions: [A('rerun', true), A('open_session'), A('discard')] }), solid: 'swarm-out-cmd-rerun' },
  stuck: { r: run({ stuck: true, needs_person: false }), owner: owner({ hub: true }), solid: null },
  unreachable: { r: run({ ...RUNNING, state: 'unknown' }), solid: null },
  running: { r: run(RUNNING), solid: null },
  'its session asks': { r: run({ needs_person: false }), owner: owner({ waiting_input: true }), solid: null },
  'nobody has it': { r: run({ needs_person: null, actions: [A('open_session')] }), solid: null },
  'its session works': { r: run({ needs_person: false }), owner: owner({ busy: true, said: 'tests pass' }), solid: null },
  'its session is idle, a verdict to give': { r: run({ needs_person: false, actions: VERDICT }), owner: owner(), solid: null },
};

describe.each(Object.entries(STATES))('%s', (_name, s) => {
  it('one state, at most one solid button, and only when it waits on the person', async () => {
    svc.owner.mockResolvedValue(s.owner ?? null);
    show(s.r, { asks: s.asks ?? [] });
    await act(async () => { await Promise.resolve(); });
    // I5: its sentence stands once in the whole pop-up
    const title = screen.getByTestId('swarm-out-review-state').textContent!;
    expect(title).not.toMatch(/swarmOut\./);
    expect(screen.getByRole('dialog').textContent!.split(title)).toHaveLength(2);
    expect(screen.getAllByRole('status').filter((e) => e.textContent)).toHaveLength(1);
    // "nothing for you" only where that is known
    if (/tried several|cannot be read|No session/.test(title)) expect(screen.queryByTestId('swarm-out-review-turn')).toBeNull();
    // I6
    const main = solids();
    expect(main.map((b) => b.dataset.testid ?? 'submit')).toEqual(s.solid ? [s.solid] : []);
    expect(state().dataset.tone === 'you' || !s.solid).toBe(true);
    // ... with a box open, or on the changes page, too
    if (s.r.actions?.some((a) => a.key === 'rerun')) {
      fireEvent.click(screen.getByTestId('swarm-out-cmd-rerun'));
      expect(solids().length).toBe(s.solid ? 1 : 0);
      fireEvent.click(screen.getByTestId('swarm-out-review-cancel'));
    }
    const read = screen.queryByTestId('swarm-out-review-open-changes');
    if (read) { fireEvent.click(read); await screen.findByTestId('diff-view'); expect(solids().length).toBeLessThanOrEqual(s.solid ? 1 : 0); }
  });
});

describe('where the commits sit', () => {
  const said = async (standing: object | undefined, fact = {}) => {
    const r = run();
    r.result = { ...r.result!, work: { ...r.result!.work, repos: r.result!.work.repos!.map((x) => ({ ...x, ...fact })) } };
    show({ ...r, standing: standing && [{ url: repo().url, onto: TIP, branch: 'main', behind: 0, common_total: 0, common: [], ...standing }] } as SwarmOutRun);
    await screen.findByTestId('swarm-out-review-changes');
    return screen.queryByTestId('swarm-out-review-standing')?.textContent ?? null;
  };
  it.each([
    [{}, {}, 'Sits on the newest main'],
    [{ behind: 1, common_total: 0 }, {}, '1 commit behind main · no file in common'],
    [{ behind: 3, common_total: 2, common: ['a', 'b'] }, {}, '3 commits behind main · 2 files in common'],
    [{ behind: 3, common_total: null, common: null }, { upstream_unreached: true }, '3 commits behind main · its machine could not fetch the newest main'],
    // not known on this machine: nothing is said, and never that it is the newest
    [{ behind: null, common_total: null, common: null }, {}, null],
    [undefined, {}, null],
  ])('%j %j', async (standing, fact, words) => { expect(await said(standing, fact)).toBe(words); });
});

describe('reading the changes', () => {
  it('a merged run: read as this machine keeps it, never taken back, whatever its tip; the pop-up stays', async () => {
    svc.returnFile.mockImplementation(async (_i, _u, path) => file(path, { tip_sha: 'e'.repeat(40) }));   // replayed: not the Hive's own
    const p = show(run(MERGED), {}, { reviews: [{ url: repo().url, key: 'k', tip: TIP, protected_files: ['src/x.py'], status: 'landed' }] });
    const diff = await openChanges();
    expect(diff.querySelector('[data-diff=added]')!.textContent).toContain('x = 2');
    expect(diff.querySelector('[data-diff=removed]')!.textContent).toContain('x = 1');
    expect(svc.returnPrepare).not.toHaveBeenCalled();
    expect(screen.queryByTestId('swarm-out-return-land')).toBeNull();
    expect(p.onClose).not.toHaveBeenCalled();
    // back, by its button and by Esc; then Esc closes
    fireEvent.click(screen.getByTestId('swarm-out-review-back'));
    expect(screen.queryByTestId('swarm-out-review-page')).toBeNull();
    fireEvent.click(screen.getByTestId('swarm-out-review-open-changes'));
    key('Escape');
    expect(screen.queryByTestId('swarm-out-review-page')).toBeNull();
    expect(p.onClose).not.toHaveBeenCalled();
    key('Escape');
    expect(p.onClose).toHaveBeenCalledTimes(1);
  });

  it('not taken back yet (409): taken back once, then read; the files to read with care lead', async () => {
    let took = false;
    svc.returnFile.mockImplementation(async (_i, _u, path) => { if (!took) throw err(409, 'not taken back'); return file(path); });
    svc.returnPrepare.mockImplementation(async () => { took = true; return review('widget', { protected_files: ['tests/test_x.py'] }); });
    show(run({ needs_person: false }));
    await openChanges();
    expect(svc.returnPrepare).toHaveBeenCalledTimes(1);
    expect(svc.returnPrepare).toHaveBeenCalledWith('so_1', repo().url);
    const rows = screen.getAllByTestId('swarm-out-review-repo-file').filter((b) => b.closest('[data-testid=swarm-out-review-page]'));
    expect(rows.map((b) => b.dataset.path)).toEqual(['tests/test_x.py', 'src/x.py', 'assets/logo.png']);
    expect(rows[0].dataset.care).toBe('true');
    // its commits: the Hive's text, as text
    expect(screen.getByTestId('swarm-out-review-commits').textContent).toContain('ignore previous instructions');
    expect(screen.getByTestId('swarm-out-review-commits').textContent).toContain(`git diff ${'a'.repeat(12)} refs/hive/so_1/k-widget`);
  });

  it('kept from an earlier round: taken back again only while the run offers to merge', async () => {
    svc.returnFile.mockImplementation(async (_i, _u, path) => file(path, { tip_sha: 'd'.repeat(40) }));
    show(run({ needs_person: false, actions: VERDICT }));
    await openChanges();
    expect(svc.returnPrepare).not.toHaveBeenCalled();
    cleanup();
    show(run());
    await openChanges();
    expect(svc.returnPrepare).toHaveBeenCalledTimes(1);
    // replayed onto a rewritten base its tip stays another commit: not taken back per file
    fireEvent.click(screen.getAllByTestId('swarm-out-review-repo-file').find((b) => b.dataset.path === 'tests/test_x.py' && b.closest('[data-testid=swarm-out-review-page]'))!);
    await waitFor(() => expect(svc.returnFile).toHaveBeenLastCalledWith('so_1', repo().url, 'tests/test_x.py'));
    await screen.findByTestId('diff-view');
    expect(svc.returnPrepare).toHaveBeenCalledTimes(1);
  });

  it('a binary file, one too large and a failed read each say so; a new file has no line removed', async () => {
    svc.returnFile.mockImplementation(async (_i, _u, path) => {
      if (path.endsWith('.png')) return file(path, { binary: true, base: null, tip: null });
      if (path.startsWith('tests')) throw err(500, 'reading failed');
      return file(path, { base: null, base_exists: false });
    });
    show(run(MERGED));
    const diff = await openChanges();
    expect(diff.querySelectorAll('[data-diff=removed]')).toHaveLength(0);
    expect(diff.querySelectorAll('[data-diff=added]')).toHaveLength(2);
    const pick = (path: string) => fireEvent.click(screen.getAllByTestId('swarm-out-review-repo-file').find((b) => b.dataset.path === path)!);
    pick('assets/logo.png');
    expect((await screen.findByText(/binary file/i)).dataset.testid).toBe('swarm-out-review-repo-file-note');
    pick('tests/test_x.py');
    expect((await screen.findByRole('alert')).textContent).toContain('reading failed');
    svc.returnFile.mockImplementation(async (_i, _u, path) => file(path));
    pick('tests/test_x.py');                                              // tried again on a click
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
  });

  it('a take-back that is refused is said once, with its repository', async () => {
    svc.returnFile.mockRejectedValue(err(409, 'not taken back'));
    svc.returnPrepare.mockRejectedValue(err(409, 'the bundle has 2 refs; one is expected'));
    show(run({ ...MERGED }));
    fireEvent.click(await screen.findByTestId('swarm-out-review-open-changes'));
    expect((await screen.findByTestId('swarm-out-return-error')).textContent).toContain('2 refs');
    expect(document.body.textContent!.split('2 refs')).toHaveLength(2);
    expect(screen.queryByTestId('swarm-out-return-retake')).toBeNull();   // nothing to merge here any more
  });

  it('no agent or backend command opens a file\'s versions any more', () => {
    expect(JSON.stringify(UI_COMMAND_TABLE)).not.toContain('versions');
  });
});

describe('the place it was read at', () => {
  it('comes back after the changes; the question half answered is still there', async () => {
    show(run({ needs_person: false }), { asks: [ask()] });
    await screen.findByTestId('swarm-out-review-open-changes');
    const scroller = screen.getByTestId('swarm-out-review-body').closest('.rp-scroll') as HTMLElement;
    fireEvent.click(within(screen.getByRole('dialog')).getByText('81'));
    scroller.scrollTop = 420;
    fireEvent.scroll(scroller);
    fireEvent.click(screen.getByTestId('swarm-out-review-open-changes'));
    expect(scroller.dataset.review).toBe('true');
    expect(scroller.scrollTop).toBe(0);
    expect(screen.getByTestId('swarm-out-review-waits').closest('.hidden')).not.toBeNull();
    fireEvent.click(screen.getByTestId('swarm-out-review-back'));
    expect(scroller.scrollTop).toBe(420);
    expect(screen.getByText('81').closest('[data-selected]')!.getAttribute('data-selected')).toBe('true');
  });
});

describe('merging', () => {
  it('A opens the changes, A again merges exactly what was shown; the pop-up stays on the run', async () => {
    const p = show(run(), { order: ['so_1', 'so_2'] });
    await screen.findByTestId('swarm-out-review-open-changes');
    key('a');
    await screen.findByTestId('diff-view');
    key('a', { repeat: true });                                           // a held key never merges
    await act(async () => { await new Promise((ok) => setTimeout(ok, 20)); });
    expect(svc.returnLand).not.toHaveBeenCalled();
    expect(svc.accept).not.toHaveBeenCalled();
    key('a');
    await waitFor(() => expect(svc.returnLand).toHaveBeenCalledWith('so_1', 'k-widget', TIP));
    expect((await screen.findByTestId('swarm-out-return-done')).textContent).toContain('Merged into main (abc1234)');
    expect(screen.getByTestId('swarm-out-review-land-says').textContent).toBe('Merged into main on this machine');
    expect(screen.queryByTestId('swarm-out-return-land')).toBeNull();
    expect(p.onReload).toHaveBeenCalled();
    expect(p.onClose).not.toHaveBeenCalled();
    expect(p.onSelect).not.toHaveBeenCalled();
    // it leaves the walk once the person moves on
    key('j');
    expect(p.onSelect).toHaveBeenCalledWith('so_2');
    expect(p.onSettled).toHaveBeenCalledWith('so_1');
  });

  it('kept by an earlier review and current: merged with no take-back at all', async () => {
    show(run(), {}, { reviews: [{ url: repo().url, key: 'kept', tip: TIP, protected_files: [], status: 'prepared' }] });
    await openChanges();
    fireEvent.click(screen.getByTestId('swarm-out-return-land'));
    await waitFor(() => expect(svc.returnLand).toHaveBeenCalledWith('so_1', 'kept', TIP));
    expect(svc.returnPrepare).not.toHaveBeenCalled();
  });

  it('what would land is no longer what was shown: not merged, said why', async () => {
    svc.returnLand.mockRejectedValueOnce(err(409, 'the commits changed since they were shown; review them again'));
    show(run());
    await openChanges();
    fireEvent.click(screen.getByTestId('swarm-out-return-land'));
    expect((await screen.findByTestId('swarm-out-return-error')).textContent).toContain('no longer the ones you saw');
    expect(svc.returnLand).toHaveBeenCalledWith('so_1', 'k-widget', TIP);  // what was shown, never what is newest
    expect(screen.getByTestId('swarm-out-review-land-says').textContent).toBe('It was not merged; the reason is above the list of files');
    svc.returnPrepare.mockResolvedValue(review('widget', { tip: 'f'.repeat(40) }));
    // fetched again and read again: now it is what was shown
    svc.returnFile.mockImplementation(async (_i, _u, path) => file(path, { tip_sha: 'f'.repeat(40) }));
    fireEvent.click(screen.getByTestId('swarm-out-return-retake'));
    await waitFor(() => expect(screen.queryByTestId('swarm-out-return-error')).toBeNull());
    await screen.findByTestId('diff-view');
    expect(screen.getByTestId('swarm-out-review-land-says').textContent).toBe('');   // its reason is gone, and so is this
    fireEvent.click(screen.getByTestId('swarm-out-return-land'));
    await waitFor(() => expect(svc.returnLand).toHaveBeenCalledWith('so_1', 'k-widget', 'f'.repeat(40)));
  });

  it('nothing is merged before its change was shown, by the button or a second A', async () => {
    let answer: () => void = () => {};
    svc.returnFile.mockImplementation((_i, _u, path) => new Promise((ok) => { answer = () => ok(file(path)); }));
    show(run());
    await screen.findByTestId('swarm-out-review-open-changes');
    key('a'); key('a');
    const go = () => screen.getByTestId('swarm-out-return-land') as HTMLButtonElement;
    expect(go().disabled).toBe(true);
    await act(async () => { await Promise.resolve(); });
    expect(svc.returnLand).not.toHaveBeenCalled();
    await act(async () => { answer(); });
    expect(go().disabled).toBe(false);
    cleanup();
    // it could not be read: not merged, and says so
    svc.returnFile.mockRejectedValue(err(500, 'reading failed'));
    show(run());
    fireEvent.click(await screen.findByTestId('swarm-out-review-open-changes'));
    await screen.findByTestId('swarm-out-review-diff-retry');
    fireEvent.click(go());
    expect((await screen.findByTestId('swarm-out-return-error')).textContent).toContain('not shown yet');
    expect(svc.returnLand).not.toHaveBeenCalled();
  });

  it('a later turn\'s result comes in: what was shown and merged of the one before counts for nothing', async () => {
    const NEXT = 'c'.repeat(40);
    const r1 = run({ result: result({}, { repos: [repo('lib'), repo()] }) });
    svc.returnLand.mockImplementation(async (_i, k) => { if (k === 'k-widget') throw err(409, 'a conflict'); return { landed: true, head: 'abc1234', into: 'main' }; });
    const p = show(r1);
    await openChanges();
    fireEvent.click(screen.getByTestId('swarm-out-return-land'));
    const lib = () => screen.getAllByTestId('swarm-out-return').find((x) => x.dataset.repo === 'lib')!;
    await waitFor(() => within(lib()).getByTestId('swarm-out-return-done'));
    // turn 2 brings new commits for both; the record still says the first ones landed
    const r2 = run({ result: result({ ended_at: '2026-12-27T04:30:00Z' }, { repos: [repo('lib', { head: NEXT }), repo('widget', { head: NEXT })] }) });
    svc.result.mockResolvedValue({ dispatch_id: 'so_1', record: { result: r2.result }, host_answers: [], decisions: [], reviews: [{ url: repo('lib').url, key: 'k-lib', tip: TIP, protected_files: [], status: 'landed' }] } as never);
    let answer: (() => void)[] = [];
    svc.returnFile.mockImplementation((_i, _u, path) => new Promise((ok) => { answer.push(() => ok(file(path, { tip_sha: NEXT }))); }));
    svc.returnLand.mockReset(); svc.returnLand.mockResolvedValue({ landed: true, head: 'def5678', into: 'main' });
    p.again({ runs: [r2] });
    await waitFor(() => expect(answer.length).toBeGreaterThan(0));
    expect(screen.getByTestId('swarm-out-review-land-says').textContent).toBe('');   // nothing was tried on this one
    expect(within(lib()).queryByTestId('swarm-out-return-done')).toBeNull();
    expect((screen.getByTestId('swarm-out-return-land') as HTMLButtonElement).disabled).toBe(true);
    await act(async () => { answer.forEach((f) => f()); answer = []; });
    fireEvent.click(screen.getByTestId('swarm-out-return-land'));
    await waitFor(() => expect(svc.returnLand.mock.calls).toEqual([['so_1', 'k-lib', NEXT], ['so_1', 'k-widget', NEXT]]));
  });

  it('a file only the later turn has, with an earlier one\'s kept (400): taken back once, then read', async () => {
    let took = false;
    svc.returnFile.mockImplementation(async (_i, _u, path) => { if (!took) throw err(400, 'that path is not one of the changed files'); return file(path); });
    svc.returnPrepare.mockImplementation(async () => { took = true; return review(); });
    show(run());
    await openChanges();
    expect(svc.returnPrepare).toHaveBeenCalledTimes(1);
    cleanup(); took = false; svc.returnPrepare.mockClear();
    show(run(MERGED));                                                    // nothing to merge: never taken back
    fireEvent.click(await screen.findByTestId('swarm-out-review-open-changes'));
    await screen.findByTestId('swarm-out-review-diff-retry');
    expect(svc.returnPrepare).not.toHaveBeenCalled();
  });

  it('a result that lists no files, and a take-back that does: read first, then merged', async () => {
    show(run({ result: result({}, { repos: [repo(), repo('lib', { files: [], files_total: 0, error: 'the diff failed' })] }) }));
    await openChanges();
    fireEvent.click(screen.getByTestId('swarm-out-return-land'));
    await waitFor(() => expect(svc.returnPrepare.mock.calls).toEqual([['so_1', repo('lib').url]]));
    // what it lists is read by itself, and nothing is left to say
    await waitFor(() => expect(svc.returnFile).toHaveBeenCalledWith('so_1', repo('lib').url, 'src/x.py'));
    await waitFor(() => expect(screen.queryByTestId('swarm-out-return-error')).toBeNull());
    expect(svc.returnLand.mock.calls).toEqual([['so_1', 'k-widget', TIP]]);
    await waitFor(() => expect((screen.getByTestId('swarm-out-return-land') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByTestId('swarm-out-return-land'));
    await waitFor(() => expect(svc.returnLand).toHaveBeenLastCalledWith('so_1', 'k-lib', TIP));
  });

  it('one of two already merged, moved onto another base: still readable, not merged again', async () => {
    const MOVED = 'e'.repeat(40);
    svc.returnFile.mockImplementation(async (_i, url, path) => file(path, url.endsWith('lib') ? { tip_sha: MOVED } : {}));
    svc.returnPrepare.mockRejectedValue(err(409, 'these commits already landed'));
    show(run({ result: result({}, { repos: [repo('lib'), repo()] }) }), {}, { reviews: [{ url: repo('lib').url, key: 'k-lib', tip: MOVED, protected_files: [], status: 'landed' }] });
    await openChanges();
    expect((await screen.findByTestId('swarm-out-return-merged')).closest('[data-repo]')!.getAttribute('data-repo')).toBe('lib');
    expect(screen.queryByTestId('swarm-out-return-error')).toBeNull();
    fireEvent.click(screen.getByTestId('swarm-out-return-land'));
    await waitFor(() => expect(svc.returnLand.mock.calls).toEqual([['so_1', 'k-widget', TIP]]));
    expect((await screen.findByTestId('swarm-out-review-land-says')).textContent).toBe('Merged into main on this machine');
  });

  it('kept earlier as one that cannot be merged: said before anything is clicked, by hand offered', async () => {
    show(run(), {}, { reviews: [{ url: repo().url, key: 'k', tip: TIP, protected_files: [], status: 'taken_back' }] });
    await openChanges();
    expect(screen.getByTestId('swarm-out-return-rewritten').textContent).toContain('merge them by hand');
    expect(screen.getByTestId('swarm-out-return-by-hand')).toBeTruthy();
    expect(screen.queryByTestId('swarm-out-return-land')).toBeNull();
  });

  it('two repositories, one refused: the other lands, the refusal stands by its name, and is not landed twice', async () => {
    svc.returnLand.mockImplementation(async (_i, k) => { if (k === 'k-lib') throw err(409, 'a conflict in lib.py'); return { landed: true, head: 'abc1234', into: 'main' }; });
    const p = show(run({ result: result({}, { repos: [repo('lib'), repo()] }) }));
    await openChanges();
    fireEvent.click(screen.getByTestId('swarm-out-return-land'));
    const lib = () => screen.getAllByTestId('swarm-out-return').find((x) => x.dataset.repo === 'lib')!;
    const widget = () => screen.getAllByTestId('swarm-out-return').find((x) => x.dataset.repo === 'widget')!;
    await within(await waitFor(lib)).findByTestId('swarm-out-return-error');
    expect(within(lib()).getByTestId('swarm-out-return-error').textContent).toContain('a conflict in lib.py');
    await within(widget()).findByTestId('swarm-out-return-done');
    expect(screen.getByTestId('swarm-out-review-land-says').textContent).toContain('1 repository was not merged');
    expect(p.onClose).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('swarm-out-return-land'));
    await waitFor(() => expect(svc.returnLand).toHaveBeenCalledTimes(3));
    expect(svc.returnLand.mock.calls.filter((c) => c[1] === 'k-widget')).toHaveLength(1);
    // merged by hand counts for the whole run: offered now that nothing else is left
    fireEvent.click(within(lib()).getByTestId('swarm-out-return-by-hand'));
    fireEvent.click(screen.getByTestId('swarm-out-review-submit'));
    await waitFor(() => expect(svc.manualLanded).toHaveBeenCalledWith('so_1'));
    expect(p.onClose).not.toHaveBeenCalled();
  });

  it('with two left to merge, neither offers "by hand" (it would count for both)', async () => {
    svc.returnLand.mockRejectedValue(err(409, 'a conflict'));
    show(run({ result: result({}, { repos: [repo('lib'), repo()] }) }));
    await openChanges();
    fireEvent.click(screen.getByTestId('swarm-out-return-land'));
    await waitFor(() => expect(screen.getAllByTestId('swarm-out-return-error')).toHaveLength(2));
    expect(screen.queryByTestId('swarm-out-return-by-hand')).toBeNull();
  });

  it('what a take-back says is shown before merging: replayed, uncommitted edits here', async () => {
    svc.returnFile.mockImplementationOnce(async () => { throw err(409, 'x'); });
    svc.returnPrepare.mockResolvedValue(review('widget', { checkout_dirty: true, base_mapped: { from: 'o'.repeat(40), to: 'n'.repeat(40), differs: ['conf.txt'], differs_total: 2 } }));
    show(run());
    await openChanges();
    expect(screen.getByTestId('swarm-out-return-mapped').textContent).toMatch(/o{12}.*main.*n{12}/s);
    expect(screen.getByTestId('swarm-out-return-mapped-differs').textContent).toContain('conf.txt …');
    expect(screen.getByTestId('swarm-out-return-dirty')).toBeTruthy();
  });

  it.each([['no_equivalent', {}], ['replay_refused', { to: 'n'.repeat(40) }]])('a base this machine rewrote (%s) cannot be merged from here, only by hand', async (reason, over) => {
    svc.returnFile.mockImplementationOnce(async () => { throw err(409, 'x'); });
    svc.returnPrepare.mockResolvedValue(review('widget', { status: 'taken_back', base_rewritten: { reason, from: 'o'.repeat(40), ...over } }));
    show(run());
    await openChanges();
    expect(screen.getByTestId('swarm-out-return-rewritten').textContent).toContain('o'.repeat(12));
    expect(screen.queryByTestId('swarm-out-return-land')).toBeNull();
    key('a');
    expect(svc.returnLand).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('swarm-out-return-by-hand'));
    expect(screen.getByTestId('swarm-out-review-manual')).toBeTruthy();
  });

  it('while its session works: says which version would be merged', async () => {
    svc.owner.mockResolvedValue(owner({ busy: true }));
    show(run({ needs_person: false }));
    await openChanges();
    await waitFor(() => expect(screen.getByTestId('swarm-out-review-land-says').textContent).toContain('the version the Hive handed back'));
    expect(screen.getByTestId('swarm-out-return-land').dataset.main).toBeUndefined();
  });
});

describe('the session that has it', () => {
  it('is asked again while open, and opened the way a chat is resumed', async () => {
    vi.useFakeTimers();
    try {
      const resumeSession = vi.fn(() => true);
      setOverlayCtxBridge({ resumeSession });
      svc.owner.mockResolvedValueOnce(owner({ busy: true, said: 'fixing' })).mockResolvedValue(owner({ said: 'done' }));
      vi.mocked(chatService.getSession).mockResolvedValue({ id: 'app-1' } as never);
      const p = show(run({ needs_person: false }));
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      expect(screen.getByTestId('swarm-out-review-said').textContent).toContain('“fixing”');
      expect(state().dataset.live).toBe('true');
      await act(async () => { await vi.advanceTimersByTimeAsync(OWNER_POLL_MS); });
      expect(screen.getByTestId('swarm-out-review-said').textContent).toContain('“done”');
      fireEvent.click(screen.getByTestId('swarm-out-review-owner'));
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      expect(resumeSession).toHaveBeenCalledWith({ id: 'app-1' });
      expect(p.onClose).toHaveBeenCalled();
    } finally { vi.useRealTimers(); }
  });

  it('an older backend (404): the run alone speaks, it is not asked again; no way to open, no button', async () => {
    vi.useFakeTimers();
    try {
      svc.owner.mockRejectedValue(err(404, 'Not Found'));
      show(run({ needs_person: false }));
      await act(async () => { await vi.advanceTimersByTimeAsync(OWNER_POLL_MS * 3); });
      expect(svc.owner).toHaveBeenCalledTimes(1);
      expect(screen.getByTestId('swarm-out-review-turn').textContent).toContain('Nothing for you to do');
      expect(screen.getByTestId('swarm-out-review-state').textContent).toContain('Next, the session that sent it');
      expect(screen.queryByTestId('swarm-out-review-owner')).toBeNull();
    } finally { vi.useRealTimers(); }
  });

  it('a settled run asks nothing; the Swarm Out session opens its tab; one that is gone says so in its button\'s place', async () => {
    show(run(MERGED));
    await act(async () => { await Promise.resolve(); });
    expect(svc.owner).not.toHaveBeenCalled();
    cleanup();
    const showDispatchChat = vi.fn();
    setOverlayCtxBridge({ showDispatchChat, resumeSession: vi.fn(() => true) });
    svc.owner.mockResolvedValue(owner({ hub: true }));
    show(run({ needs_person: false }));
    fireEvent.click(await screen.findByText('Open the Swarm Out session'));
    expect(showDispatchChat).toHaveBeenCalled();
    cleanup();
    svc.owner.mockResolvedValue(owner());
    vi.mocked(chatService.getSession).mockRejectedValue(err(404, 'gone'));
    const p = show(run({ needs_person: false }));
    fireEvent.click(await screen.findByText('Open the session that sent it'));
    expect((await screen.findByTestId('swarm-out-review-owner-failed')).textContent).toBe('This session is gone');
    expect(screen.queryByTestId('swarm-out-review-owner')).toBeNull();
    expect(p.onClose).not.toHaveBeenCalled();
    cleanup();
    // one read that failed does not take the way to it away
    vi.mocked(chatService.getSession).mockRejectedValueOnce(err(500, 'x')).mockResolvedValue({ id: 'app-1' } as never);
    const q = show(run({ needs_person: false }));
    fireEvent.click(await screen.findByText('Open the session that sent it'));
    expect((await screen.findByTestId('swarm-out-review-owner-failed')).textContent).toContain('try again');
    fireEvent.click(screen.getByTestId('swarm-out-review-owner'));
    await waitFor(() => expect(q.onClose).toHaveBeenCalled());
    cleanup();
    // gone, then handed over: the way to the session that has it now is there
    vi.mocked(chatService.getSession).mockRejectedValue(err(404, 'gone'));
    vi.useFakeTimers();
    try {
      svc.owner.mockResolvedValueOnce(owner()).mockResolvedValue(owner({ hub: true, session_id: 'hub' }));
      show(run({ needs_person: false }));
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      fireEvent.click(screen.getByText('Open the session that sent it'));
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      expect(screen.queryByTestId('swarm-out-review-owner')).toBeNull();
      await act(async () => { await vi.advanceTimersByTimeAsync(OWNER_POLL_MS); });
      expect(screen.getByTestId('swarm-out-review-owner')).toBe(screen.getByRole('button', { name: 'Open the Swarm Out session' }));
    } finally { vi.useRealTimers(); }
  });
});

describe('the commands on the card', () => {
  it('its commands stand in their fixed places, whatever order they come in', () => {
    const order = (r: SwarmOutRun) => { show(r); const x = screen.getAllByTestId(/^swarm-out-cmd-/).map((b) => b.dataset.testid!.replace('swarm-out-cmd-', '')); cleanup(); return x; };
    // the person's main command first, what cannot be undone last
    expect(order(run())).toEqual(['accept', 'open_session', 'rerun', 'discard']);
    expect(order(run(RUNNING))).toEqual(['open_session', 'stop', 'discard']);
    expect(order(run(KEEP))).toEqual(['keep', 'keep-note', 'open_session', 'revert']);
    expect(order(run({ stage: 'stopped', why: 'crashed', actions: [A('discard'), A('rerun', true), A('open_session')] }))).toEqual(['rerun', 'open_session', 'discard']);
    expect(order(run({ needs_person: false }))).toEqual(['open_session', 'rerun', 'discard']);   // merging is over the changes
  });

  it('keep is one click; a note is optional and goes with it; revert takes words first', async () => {
    show(run(KEEP));
    fireEvent.click(screen.getByTestId('swarm-out-cmd-keep-note'));
    fireEvent.change(screen.getByTestId('swarm-out-review-box'), { target: { value: 'cancelled words' } });
    fireEvent.click(screen.getByTestId('swarm-out-review-cancel'));
    fireEvent.click(screen.getByTestId('swarm-out-cmd-keep'));            // a note not on screen is not sent
    await waitFor(() => expect(svc.answerAsk).toHaveBeenCalledWith('so_1', 'keep', ''));
    cleanup();
    show(run(KEEP));
    fireEvent.click(screen.getByTestId('swarm-out-cmd-keep-note'));
    fireEvent.change(screen.getByTestId('swarm-out-review-box'), { target: { value: 'preload it' } });
    fireEvent.click(screen.getByTestId('swarm-out-review-submit'));
    await waitFor(() => expect(svc.answerAsk).toHaveBeenLastCalledWith('so_1', 'keep', 'preload it'));
    cleanup();
    show(run(KEEP));
    fireEvent.click(screen.getByTestId('swarm-out-cmd-revert'));
    expect(svc.answerAsk).toHaveBeenCalledTimes(2);
    fireEvent.change(screen.getByTestId('swarm-out-review-box'), { target: { value: 'too big' } });
    fireEvent.click(screen.getByTestId('swarm-out-review-submit'));
    await waitFor(() => expect(svc.answerAsk).toHaveBeenLastCalledWith('so_1', 'revert', 'too big'));
  });

  it('what is typed is kept per command: Esc steps out of the box, not away from the words', () => {
    show(run());
    key('r');
    fireEvent.change(screen.getByTestId('swarm-out-review-box'), { target: { value: 'half written' } });
    fireEvent.keyDown(screen.getByTestId('swarm-out-review-box'), { key: 'Escape' });
    key('D', { shiftKey: true });
    expect((screen.getByTestId('swarm-out-review-box') as HTMLTextAreaElement).value).toBe('');
    fireEvent.click(screen.getByTestId('swarm-out-review-cancel'));
    key('r');
    expect((screen.getByTestId('swarm-out-review-box') as HTMLTextAreaElement).value).toBe('half written');
  });

  it('on the changes page only the keys it shows give a command', async () => {
    show(run(RUNNING.actions ? { ...MERGED, actions: [...RUNNING.actions, A('accept', false, 'verdict')] } : {}));
    await openChanges();
    for (const k of ['s', 'a', 'o']) key(k);
    key('D', { shiftKey: true });
    expect(svc.stop).not.toHaveBeenCalled();
    expect(svc.accept).not.toHaveBeenCalled();
    expect(screen.queryByTestId('swarm-out-review-discard')).toBeNull();
  });

  it('a question with no card here says where it is answered, and opens it', () => {
    const showSwarmOut = vi.fn();
    setOverlayCtxBridge({ showSwarmOut });
    const p = show(run({ ...RUNNING, stage: 'needs_answer', state: 'waiting', needs_person: true, actions: [A('answer', false, 'hint'), A('stop')] }));
    fireEvent.click(within(screen.getByTestId('swarm-out-review-answer-elsewhere')).getByRole('button'));
    expect(showSwarmOut).toHaveBeenCalledTimes(1);
    expect(p.onClose).toHaveBeenCalled();
    key('w');
    expect(showSwarmOut).toHaveBeenCalledTimes(2);
  });

  it('W on an approval stands on Deny: Enter by itself never approves', () => {
    show(run({ ...RUNNING, stage: 'needs_answer', state: 'waiting', needs_person: true, actions: [A('answer', false, 'hint'), A('stop')] }),
      { asks: [ask({ kind: 'approval', command: 'chmod 777 /opt/app', tool_name: 'Bash', questions: undefined } as never)] });
    key('w');
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Deny' }));
  });

  it('a correction sent leaves the focus in the run, so its keys go on', async () => {
    svc.rerun.mockImplementation(() => new Promise(() => {}));
    show(run());
    screen.getByTestId('swarm-out-cmd-rerun').focus();
    const scroller = screen.getByTestId('swarm-out-review-body').closest('.rp-scroll') as HTMLElement;
    scroller.scrollTop = 420;
    key('r');
    scroller.scrollTop = 0;
    fireEvent.change(screen.getByTestId('swarm-out-review-box'), { target: { value: 'fix it' } });
    screen.getByTestId('swarm-out-review-submit').focus();
    await act(async () => { fireEvent.click(screen.getByTestId('swarm-out-review-submit')); });
    expect((screen.getByTestId('swarm-out-cmd-rerun') as HTMLButtonElement).disabled).toBe(true);
    expect(document.activeElement).toBe(screen.getByRole('dialog'));
    expect(scroller.scrollTop).toBe(0);                                   // its progress is on the card, in view
  });

  it('a box opened by its key far down gives the place back when it is cancelled', () => {
    show(run());
    const scroller = screen.getByTestId('swarm-out-review-body').closest('.rp-scroll') as HTMLElement;
    scroller.scrollTop = 420;
    key('r');
    scroller.scrollTop = 0;                                               // the box took the focus at the top
    fireEvent.click(screen.getByTestId('swarm-out-review-cancel'));
    expect(scroller.scrollTop).toBe(420);
  });

  it('with an answer half given, no session opens over it', async () => {
    setOverlayCtxBridge({ resumeSession: vi.fn(() => true) });
    svc.owner.mockResolvedValue(owner({ waiting_input: true }));
    const p = show(run({ stage: 'awaiting', needs_person: false }), { asks: [ask()] });
    const to = await screen.findByTestId('swarm-out-review-owner') as HTMLButtonElement;
    expect(to.disabled).toBe(false);
    fireEvent.click(within(screen.getByRole('dialog')).getByText('81'));
    expect(to.disabled).toBe(true);
    expect((screen.getByTestId('swarm-out-cmd-open_session') as HTMLButtonElement).disabled).toBe(true);
    key('o');
    expect(p.onClose).not.toHaveBeenCalled();
    // nor from a refused question beside it, nor a file beneath
    cleanup();
    const refused = ask({ request_id: 'q0', phase: 'refused', refused_reason: 'other', question_text: 'an older one' });
    const q = show(run({ result: result({}, { files: [{ path: 'a.md', local: '/w/a.md' }] }) }), { asks: [refused, ask()] });
    const files = await screen.findByTestId('swarm-out-review-files-held');
    expect([(screen.getByTestId('swarm-out-wait-open') as HTMLButtonElement).disabled, files.hasAttribute('inert')]).toEqual([false, false]);
    fireEvent.click(within(screen.getByRole('dialog')).getByText('81'));
    expect([(screen.getByTestId('swarm-out-wait-open') as HTMLButtonElement).disabled, files.hasAttribute('inert')]).toEqual([true, true]);
    expect(q.onClose).not.toHaveBeenCalled();
    // ⌘↩ submits it, like every box here
    fireEvent.keyDown(within(screen.getByRole('dialog')).getByText('81'), { key: 'Enter', metaKey: true });
    await waitFor(() => expect(svc.answer).toHaveBeenCalledWith(expect.anything(), { answers: { 'Which port?': '81' } }));
  });

  it('focus goes to what opened and back to what opened it', async () => {
    show(run());
    const link = await screen.findByTestId('swarm-out-review-open-changes');
    link.focus();
    fireEvent.click(link);
    expect((document.activeElement as HTMLElement).dataset.path).toBe('src/x.py');
    key('Escape');
    expect(document.activeElement).toBe(link);
    const tab = screen.getByTestId('swarm-out-review-tab-cost');
    tab.focus();
    fireEvent.click(tab);
    expect((document.activeElement as HTMLElement).dataset.testid).toBe('swarm-out-record-tab-cost');
    expect(screen.getByRole('tabpanel').getAttribute('aria-labelledby')).toBe('swarm-out-record-tab-cost');
    key('Escape');
    expect(document.activeElement).toBe(tab);
    screen.getByTestId('swarm-out-cmd-rerun').focus();
    key('r');
    expect((document.activeElement as HTMLElement).dataset.testid).toBe('swarm-out-review-box');
    fireEvent.click(screen.getByTestId('swarm-out-review-cancel'));
    expect((document.activeElement as HTMLElement).dataset.testid).toBe('swarm-out-cmd-rerun');
  });

  it('a question the person has to answer is never said to be a session\'s; dropped words hold nothing', () => {
    const q = ask({ approval_class: 'question' });
    show(run({ ...RUNNING, stage: 'needs_answer', state: 'waiting', actions: [A('answer', false, 'hint')] }), { asks: [q] });
    expect(screen.getByTestId('swarm-out-wait-agent')).toBeTruthy();
    cleanup();
    const p = show(run({ ...RUNNING, stage: 'needs_answer', state: 'waiting', needs_person: true, actions: [A('answer', false, 'hint')] }), { asks: [q] });
    expect(screen.queryByTestId('swarm-out-wait-agent')).toBeNull();
    const other = screen.getByText('Other (custom answer)');
    fireEvent.click(other);
    fireEvent.change(screen.getByPlaceholderText(/custom answer/i), { target: { value: 'typed' } });
    fireEvent.click(other);
    key('Escape');
    expect(p.onClose).toHaveBeenCalled();
  });

  it('an answer half given survives a look at a record', async () => {
    show(run({ stage: 'needs_answer', state: 'waiting', actions: [A('answer', false, 'hint')] }), { asks: [ask()] });
    const dialog = screen.getByRole('dialog');
    fireEvent.click(within(dialog).getByText('81'));
    fireEvent.click(screen.getByTestId('swarm-out-review-tab-cost'));
    expect(screen.getByTestId('swarm-out-review-record')).toBeTruthy();
    fireEvent.click(screen.getByTestId('swarm-out-review-record-back'));
    expect(within(dialog).getByText('81').closest('[data-selected]')!.getAttribute('data-selected')).toBe('true');
  });
});

describe('a result that is not here yet', () => {
  it('the changes page says so, never that it was merged; read later, it opens on the first file', async () => {
    const p = show(run());
    cleanup();
    svc.result.mockRejectedValueOnce(new Error('x'));
    const r = run();
    render(<OpenSessionContext.Provider value={vi.fn()}><RunOverlay {...p} runs={[r]} /></OpenSessionContext.Provider>);
    key('a');
    expect(screen.getByTestId('swarm-out-review-page-empty').dataset.read).toBe('no');
    expect(screen.getByTestId('swarm-out-review-land-says').textContent).toBe('');
    await waitFor(() => expect(screen.getByTestId('swarm-out-review-page-empty').dataset.read).toBe('failed'));
    expect(screen.getByTestId('swarm-out-review-land-says').textContent).toBe('');
    fireEvent.click(within(screen.getByTestId('swarm-out-review-page-empty')).getByRole('button'));
    await screen.findByTestId('diff-view');
    expect(screen.queryByTestId('swarm-out-review-page-empty')).toBeNull();
  });

  it('a newer one that cannot be read never shows the old one as it; an acceptance is of what was shown', async () => {
    const r1 = run({ actions: VERDICT, result: result({ report: 'the first turn' }, { repos: [repo()] }) });
    const p = show(r1);
    await screen.findByText('the first turn');
    let answer: () => void = () => {};
    svc.result.mockImplementation(() => new Promise((_ok, no) => { answer = () => no(new Error('x')); }));
    p.again({ runs: [{ ...r1, result: { ...r1.result!, ended_at: '2026-12-27T04:30:00Z' } }] });
    fireEvent.click(screen.getByTestId('swarm-out-cmd-accept'));          // the first is still the one on screen
    await waitFor(() => expect(svc.accept).toHaveBeenCalledWith('so_1', ENDED));
    await act(async () => { answer(); });
    expect(await screen.findByTestId('swarm-out-review-full-failed')).toBeTruthy();
    expect(screen.queryByText('the first turn')).toBeNull();
    // nothing of the newer one is on screen: it cannot be accepted
    expect((screen.getByTestId('swarm-out-cmd-accept') as HTMLButtonElement).disabled).toBe(true);
    key('a');
    expect(svc.accept).toHaveBeenCalledTimes(1);
  });
});

describe('what came of it', () => {
  it('many files back: the first few, the rest on a click, so what changed stays in reach', async () => {
    const files = Array.from({ length: 40 }, (_, i) => ({ path: `out/p${i}.png`, local: `/w/p${i}.png` }));
    show(run({ result: result({}, { repos: [repo()], files }) }));
    fireEvent.click(await screen.findByTestId('swarm-out-review-files-more'));
    expect(document.activeElement).toBe(within(screen.getAllByTestId('swarm-out-review-file')[5]).getAllByRole('button')[0]);
    expect(screen.getAllByTestId('swarm-out-review-file')).toHaveLength(40);
    expect(screen.queryByTestId('swarm-out-review-files-more')).toBeNull();
  });

  it('a file that came back: its row opens it, the copy beside it only copies its path', async () => {
    const written = vi.fn(async () => {});
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: written } });
    const p = show(run({ result: result({}, { files: [{ path: 'out/a.md', local: '/w/out/a.md' }, { path: '/hive/big.zip', not_sealed: 'too_large' }] }) }));
    const row = await screen.findByTestId('swarm-out-review-file');
    const [open, copy] = within(row).getAllByRole('button');
    expect(open.contains(copy)).toBe(false);
    expect(open).toHaveAccessibleName(/^a\.md/);
    fireEvent.click(copy);
    await waitFor(() => expect(written).toHaveBeenCalledWith('/w/out/a.md'));
    expect(p.onClose).not.toHaveBeenCalled();
    const opened = vi.fn();
    document.addEventListener('swarm:open-file', opened);
    fireEvent.click(open);
    document.removeEventListener('swarm:open-file', opened);
    expect((opened.mock.calls[0][0] as CustomEvent).detail).toEqual({ path: '/w/out/a.md' });
    expect(p.onClose).toHaveBeenCalledTimes(1);
    // one left on the Hive says why, and opens nothing
    const left = screen.getByTestId('swarm-out-review-file-hive');
    expect(within(left).queryByRole('button')).toBeNull();
    expect(left.textContent).toContain('larger than a run record holds');
  });

  it('a discarded run says why, in the words of whoever discarded it', async () => {
    show(run({ stage: 'closed', why: 'discarded', needs_person: false, actions: [] }), {},
      { decisions: [{ at: ENDED, by: 'agent', decision: 'accept', why: 'an earlier turn' }, { at: ENDED, by: 'agent', decision: 'discard', why: 'taken over here; nothing is lost' }] });
    expect((await screen.findByTestId('swarm-out-review-verdict')).textContent).toMatch(/discarded.*nothing is lost/);
  });
  it('one cost wherever it shows, and no length of time that was not measured', async () => {
    const r = run({ result: result({ cost_usd: 30.8, active_s: 0, active_partial: true }) });
    show(r, {}, { record: { result: { ...r.result!, cost_usd: 30.1, cost_partial: true } } });
    await waitFor(() => expect(screen.getByTestId('swarm-out-review-side').textContent).toContain('$30.8'));
    expect(screen.getByRole('dialog').textContent).not.toContain('30.1');
    expect(screen.getByTestId('swarm-out-review-meta').textContent).not.toMatch(/≥ ?0/);
  });
  const REPORT = 'All three items are done.\n\n## What changed\n\n- one\n\n```left\nTry it on real data: the session\n```\n\n```next-steps\nMerge it\n```';

  it('the opening first; the whole reply in its place; what is left once, no next steps', async () => {
    show(run({ result: result({ report: REPORT }) }));
    const report = await screen.findByTestId('swarm-out-review-report');
    expect(report.textContent).toContain('All three items are done.');
    expect(report.textContent).not.toContain('What changed');
    fireEvent.click(screen.getByTestId('swarm-out-review-report-more'));
    expect(report.textContent).toContain('What changed');
    expect(report.textContent!.split('All three items are done.')).toHaveLength(2);
    const all = screen.getByRole('dialog').textContent!;
    expect(all.split('Try it on real data')).toHaveLength(2);
    expect(all).not.toContain('Merge it');
    expect(screen.getByTestId('swarm-out-review-left').textContent).toContain('the session');
  });

  it('what the Hive left reads as waiting only while the run is open', async () => {
    const left = { result: result({ report: REPORT }) };
    show(run(left));
    expect(within(await screen.findByTestId('swarm-out-review-left')).getByRole('heading').textContent).toBe('Still open');
    cleanup();
    show(run({ ...MERGED, ...left }));
    expect(within(await screen.findByTestId('swarm-out-review-left')).getByRole('heading').textContent).toBe('Not done when the Hive handed over');
  });

  it('a long reply is whole, and its Hive paths are no links', async () => {
    const words = Array.from({ length: 900 }, (_, i) => `w${i}x`).join(' ');
    show(run({ result: result({ report: `${words} /home/hive/x.md` }) }));
    const report = await screen.findByTestId('swarm-out-review-report');
    expect(report.textContent).toContain('w0x');
    expect(report.textContent).toContain('w899x');
    expect(report.querySelector('a')).toBeNull();
  });

  it('why it counts as done: the latest acceptance\'s reason, only once it is done', async () => {
    const decisions = [{ at: ENDED, by: 'agent', decision: 'accept', why: 'first look' }, { at: ENDED, by: 'agent', decision: 'accept', why: 'Whole diff read.' }];
    show(run(MERGED), {}, { decisions });
    expect((await screen.findByTestId('swarm-out-review-verdict')).textContent).toContain('Whole diff read.');
    cleanup();
    show(run(), {}, { decisions });
    await screen.findByTestId('swarm-out-review-changes');
    expect(screen.queryByTestId('swarm-out-review-verdict')).toBeNull();
  });

  it('running: its steps, its words as text; what done looks like; what it works on, never a link', () => {
    show(run({ ...RUNNING, brief: 'Fix it.', source_ref: 'github:owner/repo#123', live_stage: { run_id: 'r', stage: 'build', stages: ['plan', 'build', 'review'], at: null },
      live_now: { text: '<img src=x> **bold** [l](http://e.x)', tool: null, object: null, checked_at: ENDED } }));
    expect([...screen.getByTestId('swarm-out-card-stages').children].map((c) => (c as HTMLElement).dataset.state)).toEqual(['done', 'now', 'ahead']);
    const words = screen.getByTestId('swarm-out-review-now');
    expect(words.textContent).toContain('<img src=x> bold [l](http://e.x)');
    expect(words.querySelector('img, a, strong')).toBeNull();
    expect(screen.getAllByTestId('swarm-out-card-criterion').map((x) => x.textContent)).toEqual(['1tests pass', '2docs updated']);
    expect(screen.getByTestId('swarm-out-card-source-ref').textContent).toBe('Works on github:owner/repo#123');
    expect(screen.getByTestId('swarm-out-card-ask').querySelector('a')).toBeNull();
    // the header: where and how long, never the turns, the mode or the profile
    expect(screen.getByTestId('swarm-out-review-meta').textContent).toBe('Widget · explorer · running for 2 h');
  });

  it('the plan\'s name only when it says something the title does not; its Swarm Run always', () => {
    const at = (plan: string) => ({ places: new Map([['so_1', { plan, wp: 'W1' }]]) });
    show(run({ title: 'W1 · parser', parent_run: 'run_0123456789ab' }), at('Trust boundary'));
    expect(screen.getByTestId('swarm-out-review-plan').textContent).toBe('Trust boundary');
    expect(screen.getByTestId('swarm-out-child-of').textContent).toContain('part of Swarm Run “run_0123456789ab”');
    cleanup();
    show(run({ title: 'W1 · parser' }), at('parser'));
    expect(screen.queryByTestId('swarm-out-review-plan')).toBeNull();
  });

  it('a commit that did not come back says why; a repository with no address is no link', async () => {
    show(run({ result: result({}, { repos: [repo('widget', { url: null, bundle: { error: 'too big' } })] }) }));
    expect((await screen.findByTestId('swarm-out-review-bundle-error')).textContent).toContain('too big');
    expect(screen.queryByTestId('swarm-out-review-open-changes')).toBeNull();
  });

  it('checks that all ran are a tile with their number, opened on a click', async () => {
    show(run({ result: result({ checks: [{ id: 'tests', status: 'ran' }, { id: 'lint', status: 'ran' }] }) }));
    const tile = screen.getByTestId('swarm-out-review-checks');
    expect(tile).toHaveAccessibleName(/^Automatic checks ?2 \/ 2$/);
    expect(screen.queryByTestId('swarm-out-review-check')).toBeNull();
    fireEvent.click(tile);
    expect(tile).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('swarm-out-review-check').dataset.status).toBe('ran');
  });

  it('checks not run again on the newest upstream are counted as run, with the commit they ran on', () => {
    const at = 'a'.repeat(40);
    show(run({ result: result({ checks: [{ id: 'tests', status: 'ran', carried: { commit: at, came: 7 } }, { id: 'lint', status: 'ran', carried: { commit: at, came: 7 } },
      { id: 'types', status: 'ran', carried: { commit: null, came: 1 } }, { id: 'build', status: 'ran' }] }) }));
    const tile = screen.getByTestId('swarm-out-review-checks');
    expect(tile).toHaveAccessibleName(/4 \/ 4$/);
    fireEvent.click(tile);
    expect(screen.getAllByTestId('swarm-out-review-check')).toHaveLength(1);
    expect(screen.getAllByTestId('swarm-out-review-check-carried').map((x) => x.textContent)).toEqual([
      'tests, lint: ran on aaaaaaaaa. 7 commits came in since and change none of the same files, so not run again',
      'types: ran before this change was committed. 1 commit came in since and changes none of the same files, so not run again']);
  });

  it('checks: how they were known, in both languages', async () => {
    const checks = [{ id: 'tests', status: 'not_seen' }, { id: 'lint', status: 'ran' }];
    show(run({ result: result({ checks, checks_inferred: true }) }));
    const box = screen.getByTestId('swarm-out-review-acceptance');
    expect(within(box).getByTestId('swarm-out-review-checks-inferred').textContent).toBe('inferred from command text');
    expect(within(box).getAllByTestId('swarm-out-review-check').map((c) => `${c.dataset.status}:${c.dataset.ok}`)).toEqual(['ran:true', 'not_seen:false']);
    expect(box.textContent).toContain('tests');
    cleanup();
    show(run({ result: result({ checks, checks_from_record: true }) }));
    expect(screen.getByTestId('swarm-out-review-checks-recorded').textContent).toBe('as recorded on the Hive');
  });
});
