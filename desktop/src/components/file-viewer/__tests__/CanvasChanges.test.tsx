/**
 * CanvasChanges — the Canvas Changes tab: what THIS session's transcript says it
 * changed (nav + detail), and its wiring in FileViewerPanel.
 *
 * What is tested: "Files changed" lists each turn's card, newest first, as recorded
 * (status letter, name, directory, +/−), "+N more files" for a card's omitted rows,
 * "N older turns" past the cap, and says when earlier messages were not scanned; a
 * file opens its diff via tree-diff (its row's root + two trees); "Not merged yet" lists, above
 * them, each worktree's branch → destination with its commits and files, the uncommitted ones
 * marked, and is absent without one; "Landed" lists each
 * landing (branch → destination, commit count, on / not on) and opens its commits and
 * files, a file's diff via tree-diff with the landing's two trees; what could not be
 * read about landings is said; "Feature checks" lists, under Landed, each repo the
 * session replayed walks in (counts, "N not checked again", or "not known" after a restart)
 * and opens the run card's FeatureChecks view, and is absent without a replay; "Acceptance
 * screenshots" lists each Hive run's pictures under its task's title, says they are evidence,
 * counts none as a changed file and shows one on a click, says when they were cleared, and is
 * reached from the list's top line; an
 * empty session says so; the tab reads
 * Changes only; a newly opened file brings the Artifacts tab forward; the Changes
 * tab hides (never unmounts) the file viewer.
 *
 * Methodology: canvasSessionService mocked; the store is pointed at a session and
 * refreshed per test.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, act, within } from '@testing-library/react';
import { useState } from 'react';
import { readFileSync } from 'node:fs';

const artifacts = vi.fn();
const changes = vi.fn();
const treeDiff = vi.fn();
const treeDiffSession = vi.fn();
vi.mock('../../../services/canvasSession', async (orig) => {
  const real = await orig<typeof import('../../../services/canvasSession')>();
  real.canvasSessionService.artifacts = (s: string) => artifacts(s);
  real.canvasSessionService.changes = (s: string) => changes(s);
  real.canvasSessionService.treeDiff = (r: string, a: string, b: string, p: string, sid?: string) => {
    treeDiffSession(sid);
    return treeDiff(r, a, b, p);
  };
  return real;
});

import { ChangesCount, ChangesDetail, ChangesNav, ChangesRefresh, diffLineClass, diffRows, type ChangesSelection } from '../CanvasChanges';
import { CanvasChat } from '../canvasChat';
import api from '../../../services/api';
import { resetCanvasComments, toReview, type CanvasComment } from '../../../services/canvasComments';
import { refreshCanvasChanges, resetCanvasSession, setActiveCanvasSession, setCanvasStreaming } from '../../../services/canvasSession';

const SHA = 'a'.repeat(40);
const file = (path: string, over: Record<string, unknown> = {}) => ({
  path, absolutePath: `/r/swarmai/${path}`, repo: 'swarmai', status: 'modified', added: 3, deleted: 1,
  binary: false, diffable: true, gitRoot: '/r/swarmai', start: 's1', end: 'e1', ...over,
});
const CHANGES = {
  turns: [
    { id: 'm2:0', at: '2026-10-24T20:31:00Z', files: [file('src/a.ts'), file('src/new.ts', { status: 'added', added: 4, deleted: 0 })], omitted: 2 },
    { id: 'm1:0', at: '2026-10-24T19:05:00Z', files: [file('src/a.ts', { start: 's0', end: 'e0' })], omitted: 0 },
  ],
  olderTurns: 3,
  landed: [
    { repo: 'swarmai', gitRoot: '/r/swarmai', dest: 'main', branch: 'session/abc-fix', turn: 'none',
      onto: SHA, new: 'b'.repeat(40), count: 2, state: 'on',
      subjects: [{ sha: 'bbbbbbb', subject: 'fix: two' }, { sha: 'ccccccc', subject: 'feat: one' }],
      files: [file('src/l.ts', { start: 'T0', end: 'N0' })] },
    { repo: 'swarmai', gitRoot: '/r/swarmai', dest: 'main', branch: 'session/abc-old', turn: 'none',
      onto: 'c'.repeat(40), new: 'd'.repeat(40), count: 1, state: 'off',
      subjects: [{ sha: 'ddddddd', subject: 'old' }], files: [], omitted: 5 },
  ],
  landedTruncated: true,
  unverified: 1,
  unknown: [{ repo: 'other', reason: 'no-reflog' }],
  scannedAll: false,
};

function Tab() {
  const [sel, setSel] = useState<ChangesSelection>(null);
  return <><ChangesCount /><ChangesNav selected={sel} onSelect={setSel} /><ChangesDetail selected={sel} /></>;
}

async function load(c: unknown) {
  changes.mockResolvedValue(c);
  setActiveCanvasSession('s1');
  await act(async () => { await refreshCanvasChanges(); });
}

beforeEach(() => {
  resetCanvasSession();
  [artifacts, changes, treeDiff].forEach((m) => m.mockReset());
});

describe('Changes tab (this session\'s transcript)', () => {
  it('lists each turn\'s card newest first, as recorded, with what was left off', async () => {
    await load(CHANGES);
    render(<Tab />);
    const turns = await screen.findAllByTestId('changes-turn');
    expect(turns).toHaveLength(2);
    const files = screen.getAllByTestId('changes-file');
    expect(files.map((f) => f.textContent)).toEqual([
      expect.stringMatching(/M.*a\.ts.*src.*\+3 −1/),
      expect.stringMatching(/A.*new\.ts.*src.*\+4/),
      expect.stringMatching(/M.*a\.ts/),
    ]);
    expect(files[0].querySelector('[data-testid="changes-row-copy"]')).toBeTruthy();
    expect(turns[0].textContent).toContain('2 more files');
    expect(screen.getByTestId('changes-older').textContent).toContain('3 older turns');
    expect(screen.getByTestId('changes-not-scanned')).toBeTruthy();
    // the badge counts distinct files: a.ts twice + new.ts once + the landed l.ts
    expect(screen.getByTestId('changes-count').textContent).toBe('3');
    expect(changes).toHaveBeenCalledWith('s1');
    expect(artifacts).not.toHaveBeenCalled();
  });

  it('a file opens its diff via tree-diff with its own row\'s root and trees', async () => {
    await load(CHANGES);
    treeDiff.mockResolvedValue('diff --git a/x b/x\n@@ -1 +1 @@\n-old\n+new');
    render(<Tab />);
    fireEvent.click((await screen.findAllByTestId('changes-file'))[2]);
    expect(treeDiff).toHaveBeenCalledWith('/r/swarmai', 's0', 'e0', 'src/a.ts');
    expect(treeDiffSession).toHaveBeenLastCalledWith('s1');     // read where the session's repos are
    const patch = await screen.findByTestId('changes-patch');
    expect(patch.textContent).toContain('+new');
    expect(patch.textContent).not.toContain('diff --git');
    expect(screen.getAllByTestId('changes-file')[2].className).toContain('canvas-row-sel');
    expect(screen.getAllByTestId('changes-file')[0].className).not.toContain('canvas-row-sel');
  });

  it('the same path in two repos is two rows: own key, own selection, own diff', async () => {
    const other = { gitRoot: '/r/docs', absolutePath: '/r/docs/README.md', repo: 'docs', start: 'd0', end: 'd1' };
    await load({ ...CHANGES, landed: [], turns: [{ id: 'm5:0', at: 't', omitted: 0,
      files: [file('README.md'), file('README.md', other)] }] });
    treeDiff.mockResolvedValue('@@ -1 +1 @@\n-a\n+b');
    render(<Tab />);
    const rows = await screen.findAllByTestId('changes-file');
    expect(rows).toHaveLength(2);
    fireEvent.click(rows[1]);
    expect(treeDiff).toHaveBeenCalledWith('/r/docs', 'd0', 'd1', 'README.md');
    const after = screen.getAllByTestId('changes-file');
    expect(after[1].className).toContain('canvas-row-sel');
    expect(after[0].className).not.toContain('canvas-row-sel');
    expect(screen.getByTestId('changes-count').textContent).toBe('2');
  });

  it('a session with only a landing still has a count badge', async () => {
    await load({ ...CHANGES, turns: [] });
    render(<Tab />);
    expect((await screen.findByTestId('changes-count')).textContent).toBe('1');
  });

  it('a diff no longer there says so', async () => {
    await load(CHANGES);
    treeDiff.mockResolvedValue(null);
    render(<Tab />);
    fireEvent.click((await screen.findAllByTestId('changes-file'))[1]);
    expect(await screen.findByText(/no longer available/)).toBeTruthy();
  });

  it('a binary or file-only row asks for no diff', async () => {
    await load({ ...CHANGES, turns: [{ id: 'm9:0', at: 't', omitted: 0, files: [
      file('logo.png', { binary: true, added: null, deleted: null }), file('huge.json', { diffable: false })] }] });
    render(<Tab />);
    fireEvent.click((await screen.findAllByTestId('changes-file'))[0]);
    expect((await screen.findByTestId('changes-no-diff')).textContent).toContain('binary');
    fireEvent.click(screen.getAllByTestId('changes-file')[1]);
    expect((await screen.findByTestId('changes-no-diff')).textContent).toContain('Too large');
    expect(treeDiff).not.toHaveBeenCalled();
  });

  it('while the turn streams: no Changes request, refresh disabled; at its end exactly one', async () => {
    await load(CHANGES);
    changes.mockClear();
    await act(async () => { await setCanvasStreaming('s1', true); });
    render(<><ChangesRefresh /><Tab /></>);           // opening the tab mid-turn reads nothing
    const btn = screen.getByTestId('canvas-changes-refresh') as HTMLButtonElement;
    expect(btn.disabled).toBe(true);
    await act(async () => { await refreshCanvasChanges(); await refreshCanvasChanges('s1'); });
    expect(changes).not.toHaveBeenCalled();
    await act(async () => { await setCanvasStreaming('s1', false); });
    expect(changes).toHaveBeenCalledTimes(1);
    expect(btn.disabled).toBe(false);
    await act(async () => { await setCanvasStreaming('s1', false); });   // no edge: nothing
    expect(changes).toHaveBeenCalledTimes(1);
  });

  const UNMERGED = {
    id: 'unmerged:/sw/fix/swarmai', repo: 'swarmai', gitRoot: '/r/swarmai', branch: 'session/abc-fix', dest: 'main', count: 12,
    subjects: ['five', 'four', 'three', 'two', 'one'].map((n, i) => ({ sha: `eeeeee${i}`, subject: `docs: ${n}` })),
    files: [file('README.md', { absolutePath: '/sw/fix/swarmai/README.md', start: 'B0', end: 'W0', uncommitted: false }),
      file('src/open.ts', { absolutePath: '/sw/fix/swarmai/src/open.ts', start: 'B0', end: 'W0', uncommitted: true })],
    omitted: 0,
  };

  it('not merged yet: first in the list, its commits, its files with the uncommitted ones marked, each with its diff', async () => {
    await load({ ...CHANGES, unmerged: [UNMERGED], unmergedUnknown: [{ repo: 'other', branch: 'session/abc-x', reason: 'timeout' }] });
    treeDiff.mockResolvedValue('@@ -1 +1 @@\n-old\n+new');
    render(<Tab />);
    const group = await screen.findByTestId('changes-unmerged');
    const nav = screen.getByTestId('changes-nav');
    expect(nav.textContent!.indexOf('Not merged yet')).toBe(0);
    expect(group.textContent).toContain('session/abc-fix → main');
    expect(group.textContent).toContain('12 commits · 1 uncommitted');
    const commits = () => within(group).getAllByTestId('changes-commit').map((c) => c.textContent);
    expect(commits()).toEqual(['eeeeee0 docs: five', 'eeeeee1 docs: four', 'eeeeee2 docs: three']);
    const more = within(group).getByTestId('changes-more-commits');
    expect(more.textContent).toBe('▸ 9 more commits');
    fireEvent.click(more);
    expect(commits()).toHaveLength(5);
    expect(group.textContent).toContain('7 more commits');
    const rows = within(group).getAllByTestId('changes-file');
    expect(rows.map((r) => within(r).queryByTestId('changes-uncommitted') !== null)).toEqual([false, true]);
    expect(screen.getByTestId('changes-unmerged-note').textContent).toBe('Could not read session/abc-x in other (timeout).');
    fireEvent.click(rows[1]);
    expect(treeDiff).toHaveBeenCalledWith('/r/swarmai', 'B0', 'W0', 'src/open.ts');
    expect((await screen.findByTestId('changes-patch')).textContent).toContain('+new');
    expect(screen.getByTestId('changes-state').textContent).toBe('· swarmai · not merged yet · uncommitted');
    // the badge counts its files too: a.ts, new.ts, l.ts + README.md, open.ts
    expect(screen.getByTestId('changes-count').textContent).toBe('5');
  });

  it('a file changed in a worktree and then landed counts once', async () => {
    await load({ ...CHANGES, turns: [{ id: 'm9:0', at: 't', omitted: 0, files: [file('src/l.ts', { absolutePath: '/sw/fix/swarmai/src/l.ts' })] }] });
    render(<ChangesCount />);
    expect(screen.getByTestId('changes-count').textContent).toBe('1');
  });

  it('not merged yet: alone it is not an empty session; none, no section', async () => {
    await load({ turns: [], olderTurns: 0, landed: [], landedTruncated: false, unverified: 0, unknown: [], scannedAll: true,
      featureChecks: [], unmerged: [{ ...UNMERGED, count: 0, subjects: [], files: [UNMERGED.files[1]] }], unmergedUnknown: [] });
    render(<Tab />);
    expect((await screen.findByTestId('changes-unmerged')).textContent).toContain('1 uncommitted');
    expect(screen.queryByTestId('changes-commit')).toBeNull();
    await load(CHANGES);
    expect(screen.queryByTestId('changes-unmerged')).toBeNull();
    expect(screen.getByTestId('changes-nav').textContent).not.toContain('Not merged yet');
  });

  it('landed: branch → destination, count, on / not on; a landing opens its commits and files', async () => {
    await load(CHANGES);
    treeDiff.mockResolvedValue('@@ -1 +1 @@\n+landed');
    render(<Tab />);
    const rows = await screen.findAllByTestId('changes-landing');
    expect(rows[0].textContent).toMatch(/session\/abc-fix.*main.*2 commits.*on main/);
    expect(rows[1].textContent).toMatch(/session\/abc-old.*1 commit.*not on main/);
    fireEvent.click(rows[0]);
    const detail = await screen.findByTestId('changes-detail');
    expect(detail.textContent).toContain('fix: two');
    // a one-file landing opens its file
    expect(await screen.findByTestId('changes-landing-file')).toBeTruthy();
    expect((await screen.findByTestId('changes-patch')).textContent).toContain('+landed');
    expect(treeDiff).toHaveBeenCalledWith('/r/swarmai', 'T0', 'N0', 'src/l.ts');
    fireEvent.click(rows[1]);
    expect(await screen.findByText(/5 more files/)).toBeTruthy();
  });

  it("a Hive's change reads by its run's title, in the list and when opened", async () => {
    const [l] = CHANGES.landed;
    treeDiff.mockResolvedValue('@@ -1 +1 @@\n+landed');
    await load({ ...CHANGES, landed: [{ ...l, branch: 'hive/so_0123456789ab', title: 'Sign-in keeps the draft' }] });
    render(<Tab />);
    const row = await screen.findByTestId('changes-landing');
    expect(row.textContent).toMatch(/Sign-in keeps the draft.*swarmai.*2 commits.*on main/);
    fireEvent.click(row);
    const title = await screen.findByTestId('changes-detail-title');
    expect(title.textContent).toMatch(/Sign-in keeps the draft.*swarmai/);
    expect(document.body.innerHTML).not.toContain('so_0123456789ab');
  });

  it('what could not be read about landings is said', async () => {
    await load(CHANGES);
    render(<Tab />);
    const notes = (await screen.findAllByTestId('changes-landed-note')).map((n) => n.textContent).join(' ');
    expect(notes).toContain('Some landings could not be read yet');     // one line, never one per repository
    expect(notes).not.toContain('other');
    expect(notes).toContain('More landings');
    expect(notes).toContain('1 landing record');
  });

  it('a session with only landings is not empty', async () => {
    await load({ turns: [], olderTurns: 0, scannedAll: true, landed: CHANGES.landed.slice(0, 1),
      landedTruncated: false, unverified: 0, unknown: [] });
    render(<Tab />);
    expect(await screen.findByTestId('changes-landing')).toBeTruthy();
    expect(screen.queryByText(/No code changes/)).toBeNull();
  });

  it('a session with no changes says so', async () => {
    await load({ turns: [], olderTurns: 0, scannedAll: true, landed: [], landedTruncated: false, unverified: 0, unknown: [] });
    render(<Tab />);
    expect(await screen.findByText(/No code changes in this session yet/)).toBeTruthy();
    expect(screen.queryByTestId('changes-count')).toBeNull();
  });

  // design 2026-12-03-feature-map-evidence-retention-and-native-review §5.3 (T10)
  const SHOT = '/home/u/.swarm-ai/feature_map/SwarmAI/swarmai/evidence/l1/0-end.png';
  const FC = {
    repo: 'swarmai', blocking: false, changedExpectations: [], error: '', missingKnown: true,
    missing: ['todo-view-55s5', 'jobs-view-k98s'],
    rows: [
      { feature: 'pipeline-view-vmna', walk: 'opens', project: 'regular', result: 'pass', preExisting: false,
        files: [SHOT], cleared: false, commit: 'fedcba987', dirty: true },
      { feature: 'pipeline-view-vmna', walk: 'opens', project: 'compact', result: 'fail', preExisting: false,
        files: [], cleared: true, commit: 'fedcba987', dirty: false },
      { feature: 'chat-stop-p9ds', walk: 'stops', project: 'regular', result: 'flaky', preExisting: false,
        files: [], cleared: false, commit: '012345678', dirty: false },
      { feature: 'chat-stop-p9ds', walk: 'stops', project: 'compact', result: 'fail', preExisting: false,
        files: [], cleared: false, commit: '012345678', dirty: false },
    ],
  };

  it('feature checks: a section under Landed, one row per repo with its counts and what it did not replay', async () => {
    await load({ ...CHANGES, featureChecks: [FC, { ...FC, repo: 'docs', missing: [], rows: [FC.rows[0]] }] });
    render(<Tab />);
    const section = await screen.findByTestId('changes-feature-section');
    expect(section.textContent).toBe('Feature checks');
    const nav = screen.getByTestId('changes-nav');
    const order = Array.from(nav.querySelectorAll('[data-testid="changes-landing"], [data-testid="changes-feature-section"]'))
      .map((e) => e.getAttribute('data-testid'));
    expect(order[order.length - 1]).toBe('changes-feature-section');   // under Files changed and Landed
    const rows = screen.getAllByTestId('changes-feature-repo');
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain('swarmai');
    expect(within(rows[0]).getByTestId('changes-feature-counts').textContent).toBe('✓ 1✗ 2~ 1');
    expect(within(rows[0]).getByTestId('changes-feature-missing').textContent).toBe('2 not checked again');
    expect(within(rows[1]).queryByTestId('changes-feature-missing')).toBeNull();
    expect(screen.queryByTestId('changes-feature-missing-unknown')).toBeNull();
    // each repo is its own selection
    fireEvent.click(rows[1]);
    const after = screen.getAllByTestId('changes-feature-repo');
    expect(after[1].className).toContain('canvas-row-sel');
    expect(after[0].className).not.toContain('canvas-row-sel');
    expect(within(screen.getByTestId('changes-detail')).getByTestId('changes-detail-title').textContent).toContain('docs');
  });

  it('feature checks: a repo opens the run card\'s FeatureChecks view, with commit, uncommitted changes and the cleared note', async () => {
    await load({ ...CHANGES, featureChecks: [FC] });
    render(<Tab />);
    fireEvent.click(await screen.findByTestId('changes-feature-repo'));
    expect(screen.getByTestId('changes-feature-repo').className).toContain('canvas-row-sel');
    const detail = screen.getByTestId('changes-detail');
    const box = within(detail).getByTestId('pipeline-card-feature-checks');
    const rows = within(box).getAllByTestId('pipeline-card-feature-row');
    expect(rows).toHaveLength(4);
    expect(rows[0].textContent).toContain('pipeline-view-vmna · opens');
    expect(rows[0].textContent).toContain('regular · fedcba987 · uncommitted changes');
    expect(within(rows[0]).getAllByTestId('pipeline-card-feature-shot')).toHaveLength(1);
    expect(rows[1].textContent).toContain('compact · fedcba987');
    expect(rows[1].textContent).not.toContain('uncommitted');
    expect(within(rows[1]).getByTestId('pipeline-card-feature-cleared')).toBeTruthy();
    expect(within(box).getAllByTestId('pipeline-card-feature-missing').map((m) => m.textContent))
      .toEqual([expect.stringContaining('todo-view-55s5'), expect.stringContaining('jobs-view-k98s')]);
    // native wording: no gate to be "off", no final tree
    expect(within(box).getAllByTestId('pipeline-card-feature-missing')[0].textContent)
      .toContain("touched by this session's commits, not checked again since");
    expect(box.textContent).not.toMatch(/listed only|final tree/i);
    // the header says the counts, not the block's title again
    expect(within(detail).getByTestId('changes-state').textContent).toContain('1 passed · 2 failed · 1 flaky · 0 could not run');
    expect(within(detail).queryByTestId('changes-feature-unknown-note')).toBeNull();
  });

  it('feature checks: failed walks show next to the tab\'s count badge', async () => {
    await load({ ...CHANGES, featureChecks: [FC] });
    render(<Tab />);
    expect((await screen.findByTestId('changes-feature-fails')).textContent).toBe('✗ 2');
    expect(screen.getByTestId('changes-count').textContent).toBe('3');
  });

  it('feature checks: a read that failed says "not read", never "the app restarted"', async () => {
    await load({ ...CHANGES, featureChecks: [{ repo: '', rows: [], missing: [], missingKnown: false, blocking: false,
      changedExpectations: [], error: 'feature checks not read: OSError' }] });
    render(<Tab />);
    const row = await screen.findByTestId('changes-feature-repo');
    expect(within(row).getByTestId('changes-feature-error').textContent).toBe('not read');
    expect(within(row).queryByTestId('changes-feature-missing-unknown')).toBeNull();
    fireEvent.click(row);
    expect(screen.queryByTestId('changes-feature-unknown-note')).toBeNull();
    expect(screen.getByTestId('pipeline-card-feature-checks').textContent).toContain('OSError');
    expect(screen.queryByTestId('changes-feature-fails')).toBeNull();
  });

  it('feature checks: what was not replayed is said to be not known after a restart, never "none"', async () => {
    await load({ ...CHANGES, featureChecks: [{ ...FC, missing: [], missingKnown: false }] });
    render(<Tab />);
    const row = await screen.findByTestId('changes-feature-repo');
    expect(within(row).getByTestId('changes-feature-missing-unknown').textContent).toMatch(/not known/);
    fireEvent.click(row);
    expect(screen.getByTestId('changes-feature-unknown-note').textContent).toMatch(/not all of its commits were seen/);
  });

  it('feature checks: no section when the session replayed nothing', async () => {
    await load({ ...CHANGES, featureChecks: [] });
    render(<Tab />);
    await screen.findAllByTestId('changes-turn');
    expect(screen.queryByTestId('changes-feature-section')).toBeNull();
    expect(screen.queryByTestId('changes-feature-repo')).toBeNull();
  });

  it('a session whose only change is a replay is not empty', async () => {
    await load({ turns: [], olderTurns: 0, scannedAll: true, landed: [], landedTruncated: false, unverified: 0,
      unknown: [], featureChecks: [FC] });
    render(<Tab />);
    expect(await screen.findByTestId('changes-feature-repo')).toBeTruthy();
    expect(screen.queryByText(/No code changes/)).toBeNull();
  });

  // design 2026-10-26-artifacts-one-rule §2c
  const RUN = {
    id: 'so_0123456789ab', title: 'Canvas: show what is not merged', merged: true, at: '2026-10-30T05:00:00Z',
    pictures: [{ path: 'after/changes-regular.png', absolutePath: '/w/after/changes-regular.png' },
      { path: 'before/changes-regular.png', absolutePath: '/w/before/changes-regular.png' }],
  };
  const EMPTY = { turns: [], olderTurns: 0, scannedAll: true, landed: [], landedTruncated: false, unverified: 0, unknown: [] };

  it('acceptance screenshots: the last section, each run by its task, said to be evidence, no changed files', async () => {
    await load({ ...CHANGES, featureChecks: [FC], acceptance: [RUN, { ...RUN, id: 'so_ba9876543210', title: '', merged: false,
      pictures: [{ path: 'x.png', absolutePath: '/w/x.png' }] }] });
    render(<Tab />);
    expect((await screen.findByTestId('changes-acceptance-section')).textContent).toBe('Acceptance screenshots 3');
    expect(screen.getByTestId('changes-acceptance-note').textContent).toMatch(/evidence, not finished work/);
    const order = Array.from(screen.getByTestId('changes-nav').querySelectorAll('[data-testid$="-section"]')).map((e) => e.getAttribute('data-testid'));
    expect(order).toEqual(['changes-feature-section', 'changes-acceptance-section']);
    const [first, second] = screen.getAllByTestId('changes-acceptance-run');
    expect(first.textContent).toContain('Canvas: show what is not merged');
    expect(within(first).getByTestId('changes-acceptance-merged').textContent).toBe('merged');
    // two pictures of one name are told apart by their folder, and no row claims "after"
    expect(within(first).getAllByTestId('changes-acceptance-picture').map((r) => r.textContent))
      .toEqual(['IMGchanges-regular.pngafter', 'IMGchanges-regular.pngbefore']);
    expect(second.textContent).toContain('A task on a Hive');
    expect(within(second).queryByTestId('changes-acceptance-merged')).toBeNull();
    expect(screen.getByTestId('changes-nav').textContent).not.toMatch(/so_[0-9a-f]{12}/);
    expect(screen.getByTestId('changes-count').textContent).toBe('3');      // as without them
  });

  it('acceptance screenshots: a click shows the picture under its file name and task; one that is gone says so', async () => {
    await load({ ...EMPTY, acceptance: [RUN] });
    render(<Tab />);
    const rows = await screen.findAllByTestId('changes-acceptance-picture');
    expect(screen.queryByText(/No code changes/)).toBeNull();
    expect(screen.queryByTestId('changes-count')).toBeNull();
    fireEvent.click(rows[1]);
    expect(rows[1].className).toContain('canvas-row-sel');
    const title = screen.getByTestId('changes-detail-title').textContent;
    expect(title).toContain('before/changes-regular.png');
    expect(title).toContain('Acceptance screenshot · Canvas: show what is not merged');
    const picture = screen.getByTestId('changes-picture');
    expect(picture.getAttribute('src')).toContain(`/api/workspace/file/raw?path=${encodeURIComponent('/w/before/changes-regular.png')}`);
    const opened = vi.fn();
    const heard = (e: Event) => opened((e as CustomEvent).detail);
    document.addEventListener('swarm:open-file', heard);
    fireEvent.click(screen.getByTestId('changes-picture-open'));             // the Canvas's own viewer: zoom, comments
    document.removeEventListener('swarm:open-file', heard);
    expect(opened).toHaveBeenCalledWith({ path: '/w/before/changes-regular.png' });
    fireEvent.error(picture);
    expect(screen.getByTestId('changes-picture-gone')).toBeTruthy();
    fireEvent.click(rows[0]);                                                // the next one is asked for again
    expect(screen.getByTestId('changes-picture').getAttribute('alt')).toBe('after/changes-regular.png');
  });

  it('acceptance screenshots: once cleared the run stays and says so; what is left says the others were', async () => {
    await load({ ...EMPTY, acceptance: [{ ...RUN, pictures: [], cleared: 2 }, { ...RUN, id: 'so_ba9876543210', cleared: 1 }, { ...RUN, id: 'so_aa9876543210', cleared: 0 }] });
    render(<Tab />);
    const [all, some, none] = await screen.findAllByTestId('changes-acceptance-run');
    expect(all.textContent).toContain('Canvas: show what is not merged');
    expect(within(all).getByTestId('changes-acceptance-cleared').textContent).toBe('Screenshots cleared');
    expect(within(all).queryByTestId('changes-acceptance-picture')).toBeNull();
    expect(within(some).getByTestId('changes-acceptance-cleared').textContent).toBe('Other screenshots cleared');
    expect(within(some).getAllByTestId('changes-acceptance-picture')).toHaveLength(2);
    expect(within(none).queryByTestId('changes-acceptance-cleared')).toBeNull();
    expect(screen.queryByTestId('changes-to-acceptance')).toBeNull();          // they are the first section already
    const words = (lang: string) => JSON.parse(readFileSync(`src/i18n/locales/${lang}/ui/CanvasChanges.json`, 'utf8'));
    expect(words('zh').screenshotsCleared).toBe('截图已清理');
  });

  it('acceptance screenshots: the list\'s top line has their count and goes to them', async () => {
    await load({ ...CHANGES, featureChecks: [FC], acceptance: [RUN] });
    render(<Tab />);
    const jump = await screen.findByTestId('changes-to-acceptance');
    expect(jump.textContent).toBe('image2');
    expect(jump.getAttribute('aria-label')).toBe('Go to the 2 acceptance screenshots');
    expect(jump.parentElement).toBe(screen.getByTestId('changes-nav').firstElementChild);   // no line of its own
    const nav = screen.getByTestId('changes-nav');
    const section = screen.getByTestId('changes-acceptance-section').parentElement!;
    Object.defineProperty(nav, 'offsetTop', { value: 10 });
    Object.defineProperty(section, 'offsetTop', { value: 510 });
    fireEvent.click(jump);
    expect(nav.parentElement!.scrollTop).toBe(500);
    expect(document.activeElement).toBe(section);
  });

  it('acceptance screenshots: nothing to go to once all were cleared', async () => {
    await load({ ...CHANGES, acceptance: [{ ...RUN, pictures: [], cleared: 2 }] });
    render(<Tab />);
    expect((await screen.findByTestId('changes-acceptance-section')).textContent?.trim()).toBe('Acceptance screenshots');
    expect(screen.queryByTestId('changes-to-acceptance')).toBeNull();
  });

  it('acceptance screenshots: no section without one', async () => {
    await load({ ...CHANGES, acceptance: [] });
    render(<Tab />);
    await screen.findAllByTestId('changes-turn');
    expect(screen.queryByTestId('changes-acceptance-section')).toBeNull();
    expect(screen.queryByTestId('changes-acceptance-note')).toBeNull();
  });

  it('diff line classes', () => {
    expect(diffLineClass('+x')).toContain('git-added');
    expect(diffLineClass('-x')).toContain('git-deleted');
    expect(diffLineClass('+++ b/x')).toContain('text-muted');
    expect(diffLineClass(' x')).toBe('');
  });
});

describe('FileViewerPanel Canvas tabs', () => {
  it('Changes hides the viewer (mounted); a newly opened file brings Artifacts back', async () => {
    vi.resetModules();
    let mounts = 0;
    function ViewerStub() {
      const [n] = useState(() => ++mounts);
      return <div data-testid="file-viewer-stub">{n}</div>;
    }
    vi.doMock('../FileViewer', () => ({ default: ViewerStub }));
    vi.doMock('../CanvasOutputRail', () => ({ CanvasOutputRail: () => <div data-testid="rail-stub" /> }));
    const { default: FileViewerPanel } = await import('../FileViewerPanel');
    const base = {
      onClose: () => {}, pinned: false, onTogglePin: () => {},
      referencedFiles: { written: [] } as never, tabScopeKey: 't1',
      collapse: { railed: false, full: false, outputsCollapsed: false }, setCollapse: () => {}, isOpen: true, onRevealCanvas: () => {},
    };
    const { rerender } = render(<FileViewerPanel {...base} />);
    await act(async () => { fireEvent.click(screen.getByTestId('canvas-tab-changes')); });
    expect(screen.getByTestId('file-viewer-stub').closest('.hidden')).not.toBeNull();
    rerender(<FileViewerPanel {...base} initialFile={{ filePath: 'Knowledge/x.md', fileName: 'x.md' }} />);
    expect(screen.getByTestId('file-viewer-stub').closest('.hidden')).toBeNull();
    expect(screen.getByTestId('canvas-tab-artifacts').getAttribute('aria-selected')).toBe('true');
    expect(mounts).toBe(1);
  });
});

// ── a comment on a changed line (design 2026-12-27-canvas-review-in-place §8) ──
describe('a comment on a line of a diff', () => {
  const DIFF = 'diff --git a/x b/x\nindex 1..2 100644\n--- a/x\n+++ b/x\n@@ -10,4 +10,4 @@ f()\n keep\n--- dashes\n-old()\n+++plus\n+new()\n end\n';
  const post = vi.spyOn(api, 'post');
  const get = vi.spyOn(api, 'get');
  beforeEach(() => {
    localStorage.clear();
    resetCanvasComments();
    post.mockReset().mockResolvedValue({ data: {} });
    get.mockReset().mockResolvedValue({ data: { comments: [] } });
  });
  const saved = () => post.mock.calls.map((c) => (c[1] as { comment: CanvasComment }).comment);
  async function open(sessionId: string | null = 's1', chat = true) {
    await load({ ...CHANGES, landed: [] });
    treeDiff.mockResolvedValue(DIFF);
    const view = render(chat ? <CanvasChat.Provider value={{ sessionId }}><Tab /></CanvasChat.Provider> : <Tab />);
    fireEvent.click((await screen.findAllByTestId('changes-file'))[0]);
    await screen.findByTestId('changes-patch');
    return view;
  }
  const number = (i: number) => screen.getAllByTestId('patch-number')[i];
  const say = (text: string) => {
    fireEvent.change(screen.getByTestId('patch-comment-input'), { target: { value: text } });
    fireEvent.click(screen.getByTestId('patch-comment-add'));
  };

  it('knows each line\'s side and numbers, also of one that looks like a header', () => {
    expect(diffRows(DIFF).filter((r) => r.type)).toEqual([
      { text: ' keep', type: 'unchanged', old: 10, now: 10 }, { text: '--- dashes', type: 'removed', old: 11 },
      { text: '-old()', type: 'removed', old: 12 }, { text: '+++plus', type: 'added', now: 11 },
      { text: '+new()', type: 'added', now: 12 }, { text: ' end', type: 'unchanged', old: 13, now: 13 },
    ]);
    expect(diffRows('@@ -0,0 +1 @@\n+a\n\\ No newline at end of file').map((r) => r.now)).toEqual([undefined, 1, undefined]);
  });

  it('a removed line: its old number and no new one; an added line: the other way round', async () => {
    await open();
    expect(screen.getAllByTestId('patch-number').map((b) => b.textContent)).toEqual(['10', '11', '12', '11', '12', '13']);
    fireEvent.click(number(2));
    expect(screen.getByTestId('comment-box-quote').textContent).toBe('old()');
    say('why is it gone');
    fireEvent.click(number(4));
    say('name it');
    fireEvent.click(number(0));
    say('both');
    expect(saved().map((c) => [c.path, c.text, c.anchor])).toEqual([
      ['/r/swarmai/src/a.ts', 'why is it gone', { kind: 'block', diff: 'removed', quote: 'old()', old_line: 12 }],
      ['/r/swarmai/src/a.ts', 'name it', { kind: 'block', diff: 'added', quote: 'new()', line_start: 12 }],
      ['/r/swarmai/src/a.ts', 'both', { kind: 'block', diff: 'unchanged', quote: 'keep', line_start: 10, old_line: 10 }],
    ]);
    expect(toReview({ ...saved()[0], created_at: '' } as CanvasComment)).toMatchObject({ lineStart: 12, diffContext: { type: 'removed', oldLineNumber: 12, newLineNumber: undefined } });
  });

  it('a pending one is marked on its line only, opens there, and is counted with Send below', async () => {
    await open();
    expect(screen.queryByTestId('changes-bar')).toBeNull();
    fireEvent.click(number(4));                                   // the added 12, not the removed 12
    say('name it');
    expect(screen.getAllByTestId('patch-number').map((b) => b.className.includes('patch-number-on'))).toEqual([false, false, false, false, true, false]);
    expect(within(screen.getByTestId('changes-bar')).getByTestId('review-tray-count').getAttribute('aria-label')).toBe('1 comment');
    expect(within(screen.getByTestId('changes-bar')).getByTestId('review-tray-send')).toBeTruthy();
    fireEvent.click(number(4));
    expect((screen.getByTestId('patch-comment-input') as HTMLTextAreaElement).value).toBe('name it');
  });

  it('by keyboard: one stop, the arrows go from number to number, Escape goes back to it', async () => {
    await open();
    expect(screen.getAllByTestId('patch-number').map((b) => b.tabIndex)).toEqual([0, -1, -1, -1, -1, -1]);
    number(0).focus();
    fireEvent.keyDown(number(0), { key: 'ArrowUp' });
    expect(document.activeElement).toBe(number(0));
    fireEvent.keyDown(number(0), { key: 'ArrowDown' });
    expect(document.activeElement).toBe(number(1));
    fireEvent.click(number(1));                                   // what Enter on a button does
    fireEvent.keyDown(screen.getByTestId('patch-comment-input'), { key: 'Escape' });
    expect(screen.queryByTestId('patch-comment-box')).toBeNull();
    expect(document.activeElement).toBe(number(1));
  });

  it('typed words are not dropped by a press on the diff', async () => {
    await open();
    fireEvent.click(number(2));
    fireEvent.change(screen.getByTestId('patch-comment-input'), { target: { value: 'half a' } });
    fireEvent.mouseDown(screen.getAllByTestId('patch-line')[7]);
    expect((screen.getByTestId('patch-comment-input') as HTMLTextAreaElement).value).toBe('half a');
    // and a press in the box itself is its own: it moves the caret
    expect(fireEvent.mouseDown(screen.getByTestId('patch-comment-input'))).toBe(true);
  });

  it('typed words on a landing\'s file stay when the turn ends and the tab is read again', async () => {
    const landed = [{ ...CHANGES.landed[0], files: [file('src/l.ts'), file('src/m.ts')] }];
    await load({ ...CHANGES, turns: [], landed });
    treeDiff.mockResolvedValue(DIFF);
    render(<CanvasChat.Provider value={{ sessionId: 's1' }}><Tab /></CanvasChat.Provider>);
    fireEvent.click(await screen.findByTestId('changes-landing'));
    fireEvent.click(screen.getAllByTestId('changes-landing-file')[1]);
    await screen.findByTestId('changes-patch');
    fireEvent.click(number(2));
    fireEvent.change(screen.getByTestId('patch-comment-input'), { target: { value: 'half a' } });
    await load({ ...CHANGES, landed: structuredClone(landed) });
    expect((screen.getByTestId('patch-comment-input') as HTMLTextAreaElement).value).toBe('half a');
  });

  it('a screen reader hears the side and the line, not only a number', async () => {
    await open();
    expect(number(2).getAttribute('aria-label')).toBe('Comment on line 12, removed: old()');
    expect(number(4).getAttribute('aria-label')).toBe('Comment on line 12, added: new()');
  });

  it('no chat: the numbers are only numbers', async () => {
    await open('s1', false);
    expect(screen.queryAllByTestId('patch-number')).toEqual([]);
  });
});
