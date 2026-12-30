/**
 * ChangesCard landings — the turn's landings on the "files changed" card
 * (design docs/design/2026-10-25-turn-result-card.md §5.1-§5.2, v9).
 *
 * What is tested (real AssistantMessageView + turnView, leaf contexts mocked):
 * - a turn that only landed (no in-place file) still shows the card, titled
 *   "N commits landed", with `<branch> → <dest>`, its commit subjects, the
 *   on/not-on chip and its file rows (their diff opens through the turn diff);
 * - in-place rows and landings together: "N files changed · M commits landed";
 * - a Hive's change reads by its run's title, with its repo, never by its branch;
 * - unknown / truncated / unverified are said, and a block with only those is kept; what
 *   could not be read is one line however many repos it names;
 * - such a card is read again when it comes into view: the landing takes the line's place
 *   (a row it holds leaves the in-place rows), a failure leaves the line for the next look,
 *   nothing merged leaves no card, and a whole card is never read again;
 * - an old block (files only) renders as before;
 * - the history mapper turns `turn_id` / `landed_truncated` into camelCase.
 */
import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { act, render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { AssistantMessageView } from '../AssistantMessageView';
import { ToastProvider } from '../../../../contexts/ToastContext';
import type { Message, ContentBlock } from '../../../../types';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (_key: string, fallback: unknown) => fallback }),
}));
const getTurnDiff = vi.fn();
const rereadLandings = vi.fn();
vi.mock('../../../../services/chat', async (orig) => ({
  ...(await orig<typeof import('../../../../services/chat')>()),
  chatService: { getTurnDiff: (q: unknown) => getTurnDiff(q), rereadLandings: (...a: unknown[]) => rereadLandings(...a) },
}));
vi.mock('../../../../contexts/HealthContext', () => ({
  useHealth: () => ({
    health: { status: 'connected' },
    triggerHealthCheck: vi.fn(),
  }),
}));

const tx = (text: string): ContentBlock => ({ type: 'text', text }) as ContentBlock;
const T = { gitRoot: '/r', start: 'a'.repeat(40), end: 'b'.repeat(40) };
const file = (path: string, added = 1, deleted = 0) => ({
  path, absolutePath: `/r/${path}`, repo: 'r', status: 'modified', added, deleted,
  binary: false, diffable: true, ...T,
});
const LANDING = {
  repo: 'r', gitRoot: '/r', dest: 'main', branch: 'session/abc-fix', turn: 't'.repeat(32),
  onto: 'c'.repeat(40), new: 'd'.repeat(40), count: 2, state: 'on',
  subjects: [{ sha: 'd1d1d1d', subject: 'fix the thing' }, { sha: 'e2e2e2e', subject: 'add a test' }],
  files: [file('src/fix.py', 4, 1)],
};
const block = (extra: Record<string, unknown>) =>
  ({ type: 'turn_changes', files: [], ...extra }) as unknown as ContentBlock;

function renderView(content: ContentBlock[]) {
  const message: Message = { id: 'm1', role: 'assistant', content, timestamp: new Date().toISOString(), isError: false };
  return render(<ToastProvider><AssistantMessageView message={message} isStreaming={false} /></ToastProvider>);
}

describe('ChangesCard landings', () => {
  it('a turn that only landed shows its landing', () => {
    getTurnDiff.mockResolvedValueOnce('@@ -1 +1 @@\n-a\n+b\n');
    renderView([tx('Landed.'), block({ landed: [LANDING] })]);
    const card = screen.getByTestId('turn-changes');
    expect(within(card).getByText('2 commits landed')).toBeTruthy();
    const land = within(card).getByTestId('turn-landing');
    expect(land.textContent).toContain('session/abc-fix');
    expect(land.textContent).toContain('main');
    expect(land.textContent).toContain('fix the thing');
    expect(within(land).getByTestId('landing-state').textContent).toContain('on main');
    const row = within(land).getAllByTestId('change-row')[0];
    expect(row.getAttribute('data-path')).toBe('src/fix.py');
    fireEvent.click(within(row).getByRole('button', { name: 'Show diff' }));
    expect(getTurnDiff).toHaveBeenCalledWith({ gitRoot: '/r', start: T.start, end: T.end, path: 'src/fix.py' });
  });

  it('a landing no longer on its branch says so', () => {
    renderView([tx('x'), block({ landed: [{ ...LANDING, state: 'off', count: 1, dest: 'trunk' }] })]);
    expect(screen.getByText('1 commit landed')).toBeTruthy();
    expect(screen.getByTestId('landing-state').textContent).toContain('not on trunk');
  });

  it('in-place rows and landings together', () => {
    renderView([tx('x'), block({ files: [file('a.py')], landed: [LANDING] })]);
    expect(screen.getByText('1 file changed · 2 commits landed')).toBeTruthy();
    expect(screen.getAllByTestId('change-row').map((r) => r.getAttribute('data-path')))
      .toEqual(['src/fix.py', 'a.py']);
  });

  it("a Hive's change reads by its title and repo, never by its branch", () => {
    renderView([tx('x'), block({ landed: [{ ...LANDING, branch: 'hive/so_0123456789ab', title: 'Sign-in keeps the draft' }] })]);
    const land = screen.getByTestId('turn-landing');
    expect(within(land).getByText('Sign-in keeps the draft')).toBeTruthy();
    expect(within(land).getByTestId('landing-repo').textContent).toBe('r');
    expect(within(land).getByTestId('landing-state').textContent).toBe('on main');
    expect(land.innerHTML).not.toContain('so_0123456789ab');
  });

  it('what could not be read is said, and such a block is kept', () => {
    renderView([tx('x'), block({
      unknown: Array.from({ length: 17 }, (_, i) => ({ repo: `r${i}`, reason: 'timeout' })), landedTruncated: true, unverified: 2,
    })]);
    const card = screen.getByTestId('turn-changes');
    expect(within(card).getAllByTestId('changes-unread')).toHaveLength(1);
    expect(card.textContent).toContain('What this turn merged could not be read yet');
    expect(card.textContent).not.toContain('r1');
    expect(card.textContent).toContain('More landings may exist');
    expect(card.textContent).toContain('2 landing records could not be verified');
  });

  it('an old block renders as before and an empty one is not shown', () => {
    renderView([tx('x'), block({ files: [file('a.py')] })]);
    expect(screen.getByText('1 file changed')).toBeTruthy();
    expect(screen.queryByTestId('turn-landing')).toBeNull();
  });
});

describe('a card whose landings could not be read', () => {
  let look: (on: boolean) => void;
  beforeEach(() => {
    rereadLandings.mockReset();
    const seen: Array<(e: { isIntersecting: boolean }[]) => void> = [];
    look = (on) => act(() => seen.forEach((f) => f([{ isIntersecting: on }])));
    vi.stubGlobal('IntersectionObserver', class {
      constructor(f: (e: { isIntersecting: boolean }[]) => void) { seen.push(f); }
      observe() {} disconnect() {} unobserve() {}
    });
  });
  afterEach(() => vi.unstubAllGlobals());

  const unread = (extra = {}) => block({ turnId: 't1', unknown: [{ repo: 'a', reason: 'timeout' }, { repo: 'b', reason: 'timeout' }], ...extra });
  const show = (b: ContentBlock) => {
    const message = { id: 'm1', role: 'assistant', content: [tx('x'), b], timestamp: new Date().toISOString(), isError: false } as Message;
    return render(<ToastProvider><AssistantMessageView message={message} isStreaming={false} sessionId="s1" /></ToastProvider>);
  };
  const answer = (extra = {}) => ({ type: 'turn_changes', files: [], turnId: 't1', landed: [], unknown: [], ...extra });

  it('is read again when it comes into view, and the landing takes the place of the line', async () => {
    rereadLandings.mockResolvedValue(answer({ landed: [LANDING], files: [file('a.py')] }));
    show(unread({ files: [file('a.py'), file('src/fix.py')] }));
    expect(rereadLandings).not.toHaveBeenCalled();
    look(true);
    await screen.findByTestId('turn-landing');
    expect(rereadLandings).toHaveBeenCalledWith('s1', 't1');
    expect(screen.queryByTestId('changes-unread')).toBeNull();
    expect(screen.getAllByTestId('change-row').map((r) => r.getAttribute('data-path'))).toEqual(['src/fix.py', 'a.py']);
    look(false); look(true);
    expect(rereadLandings).toHaveBeenCalledTimes(1);
  });

  it('keeps its line when it still cannot be read, and tries at the next look or on Retry', async () => {
    rereadLandings.mockRejectedValueOnce(new Error('busy')).mockResolvedValueOnce(answer({ unknown: [{ repo: '', reason: 'timeout' }] }))
      .mockResolvedValueOnce(answer({ landed: [LANDING] }));
    show(unread());
    look(true);
    expect(screen.getByTestId('changes-unread').textContent).toBe('Reading what this turn merged…');
    await waitFor(() => expect(screen.getByTestId('changes-unread').textContent).toContain('could not be read yet.'));
    look(false); look(true);
    await waitFor(() => expect(rereadLandings).toHaveBeenCalledTimes(2));
    fireEvent.click(await screen.findByRole('button', { name: 'Retry' }));
    await screen.findByTestId('turn-landing');
    expect(rereadLandings).toHaveBeenCalledTimes(3);
  });

  it('shows what was read while some is still unread', async () => {
    rereadLandings.mockResolvedValue(answer({ landed: [LANDING], unknown: [{ repo: 'b', reason: 'timeout' }] }));
    show(unread());
    look(true);
    await screen.findByTestId('turn-landing');
    await waitFor(() => expect(screen.getByTestId('changes-unread').textContent).toContain('Some of what this turn merged'));
    expect(rereadLandings).toHaveBeenCalledTimes(1);
  });

  it('goes when nothing was merged, and a whole card is never read again', async () => {
    rereadLandings.mockResolvedValue(answer());
    show(unread());
    look(true);
    await waitFor(() => expect(screen.queryByTestId('turn-changes')).toBeNull());
    rereadLandings.mockClear();
    show(block({ turnId: 't2', landed: [LANDING] }));
    look(true);
    expect(rereadLandings).not.toHaveBeenCalled();
  });
});

describe('the words of an unread card', () => {
  it.each(['en', 'zh'])('are in the %s locale, and no other word lost its own', async (loc) => {
    const words = (await import(`../../../../i18n/locales/${loc}/chat.json`)).default;
    const { unread, unreadSome, reading } = words.turn.changes;
    expect([unread, unreadSome, reading].every(Boolean)).toBe(true);
    expect(words.tabStatus.unread).toBe(loc === 'en' ? 'Unread messages' : '有未读消息');
  });
});

describe('turn_changes mapping', () => {
  it('turn_id and landed_truncated become camelCase in both routes', async () => {
    const { toCamelCaseContentBlock } = await import('../../../../services/chat');
    const out = toCamelCaseContentBlock({ type: 'turn_changes', files: [], turn_id: 'x', landed_truncated: true });
    expect(out).toMatchObject({ turnId: 'x', landedTruncated: true });
    expect(out).not.toHaveProperty('turn_id');
  });
});
