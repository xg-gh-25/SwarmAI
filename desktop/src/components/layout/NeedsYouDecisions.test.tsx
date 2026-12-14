/**
 * Needs You: the person decides on the card (design 2026-12-14-needs-you-direct-actions).
 * For each kind in the design's table:
 * - the card shows its decision buttons and not the chat buttons (Handle in chat / Add to
 *   the chat input), and keeps a secondary "Ask Swarm in chat" that fills the input;
 * - each button calls its route with the right ids (asserted on the api client, so the
 *   URL and body are what the backend receives), then the queue is read again;
 * - a refused call shows the backend's reason;
 * - an irreversible button does nothing until it is confirmed.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import en from '../../i18n/locales/en.json';
import zh from '../../i18n/locales/zh.json';

vi.mock('react-i18next', () => {
  const look = (key: string) => key.split('.').reduce<unknown>(
    (node, part) => (node as Record<string, unknown> | undefined)?.[part], en) as string | undefined;
  return {
    useTranslation: () => ({
      t: (key: string, o?: Record<string, unknown>) => {
        const raw = (typeof o?.count === 'number' ? look(`${key}_${o.count === 1 ? 'one' : 'other'}`) : undefined)
          ?? look(key) ?? (o?.defaultValue as string | undefined) ?? key;
        return typeof raw === 'string' ? raw.replace(/\{\{(\w+)\}\}/g, (_, n: string) => String(o?.[n] ?? '')) : key;
      },
    }),
  };
});

const fetchAttention = vi.fn();
vi.mock('../../services/attention', async (orig) => ({
  ...(await orig<Record<string, unknown>>()),
  attentionService: { fetchAttention: (...a: unknown[]) => fetchAttention(...a) },
}));
const http = { get: vi.fn(), post: vi.fn(), patch: vi.fn() };
vi.mock('../../services/api', async (orig) => ({
  ...(await orig<Record<string, unknown>>()),
  default: {
    get: (...a: unknown[]) => http.get(...a),
    post: (...a: unknown[]) => http.post(...a),
    patch: (...a: unknown[]) => http.patch(...a),
  },
}));

import { NeedYouContent } from './NeedYouOverlay';
import { NeedsYouRow } from './NeedsYouRow';
import { OPEN_SETTINGS_EVENT } from '../common/settingsEvents';
import { sizeText } from './NeedsYouFileDecisions';

const D = en.needYou.decide;

const item = (id: string, source: string, context: Record<string, unknown>, extra: Record<string, unknown> = {}) => ({
  id, tier: 'review', source, brain: 'P', title: `title of ${id}`, summary: `summary of ${id}`, detail: '',
  handler: 'person', since: null, auto: null, dispatch: { message: `prompt of ${id}`, context }, ...extra,
});

const freshQc = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });
const wrap = (qc: QueryClient) => ({ children }: { children: ReactNode }) =>
  <QueryClientProvider client={qc}>{children}</QueryClientProvider>;

function show(it: ReturnType<typeof item>, props: Partial<{ onDispatch: ReturnType<typeof vi.fn>; close: ReturnType<typeof vi.fn>;
  onContinue: ReturnType<typeof vi.fn> }> = {}) {
  fetchAttention.mockResolvedValue({ items: [it], counts: { blocking: 0, review: 1, person: 1, agent: 0 } });
  const onDispatch = props.onDispatch ?? vi.fn(() => true);
  const close = props.close ?? vi.fn();
  render(<NeedYouContent onDispatch={onDispatch} close={close} onContinue={props.onContinue} />, { wrapper: wrap(freshQc()) });
  return { onDispatch, close };
}

/** The card shows its own decision, not the chat buttons, and keeps Ask Swarm. */
async function decidedHere(): Promise<HTMLElement> {
  const card = await screen.findByTestId('needs-you-card');
  expect(within(card).getByTestId('needs-you-decision')).toBeInTheDocument();
  expect(within(card).queryByTestId('needs-you-send')).toBeNull();
  expect(within(card).queryByTestId('needs-you-fill')).toBeNull();
  expect(within(card).getByTestId('needs-you-ask-swarm')).toHaveTextContent(en.needYou.askSwarm);
  return card;
}

/** Answer one GET url with *data*; every other read still fails. */
function answerGet(url: string, data: unknown) {
  http.get.mockImplementation(async (u: string) => {
    if (u === url) return { data };
    throw new Error(`not this test's read: ${u}`);
  });
}

const reread = () => waitFor(() => expect(fetchAttention).toHaveBeenCalledTimes(2));

beforeEach(() => {
  fetchAttention.mockReset();
  // only the reads a card makes answer; any other widget's read fails (its own error state)
  http.get.mockReset().mockRejectedValue(new Error('not this test\'s read'));
  http.post.mockReset().mockResolvedValue({ data: {} });
  http.patch.mockReset().mockResolvedValue({ data: {} });
});

describe('escalation', () => {
  const ESC = item('escalation:esc_1', 'escalation', { kind: 'escalation', project: 'P', escalation_id: 'esc_1', level: 2,
    options: [{ id: '0', label: 'SQLite' }, { id: '1', label: 'Postgres' }], recommended: '1' });

  it("one button per option, SwarmAI's pick primary and marked; a pick answers that option", async () => {
    show(ESC);
    await decidedHere();
    const opts = screen.getAllByTestId('needs-you-option');
    expect(opts.map((b) => b.textContent)).toEqual(['SQLite', `Postgres${D.escalation.recommended}`]);
    expect(opts[1].className).toContain('btn-primary');
    expect(opts[0].className).toContain('btn-secondary');
    fireEvent.click(opts[1]);
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/escalations/P/esc_1/decide', { option: '1' }));
    await reread();
  });

  it('Ask Swarm in chat fills the input with the prompt', async () => {
    const { onDispatch } = show(ESC);
    fireEvent.click(await screen.findByTestId('needs-you-ask-swarm'));
    expect(onDispatch).toHaveBeenLastCalledWith('prompt of escalation:esc_1', { autoSend: false });
  });

  it('a refused answer shows the reason and the queue is not read again', async () => {
    http.post.mockRejectedValue(new Error('Escalation esc_1 is already resolved'));
    show(ESC);
    fireEvent.click((await screen.findAllByTestId('needs-you-option'))[1]);
    expect(await screen.findByTestId('needs-you-decide-error')).toHaveTextContent('Escalation esc_1 is already resolved');
    expect(fetchAttention).toHaveBeenCalledTimes(1);
  });
});

describe('card titles and asks', () => {
  it("a rule proposal's card is titled by the rule, not by how often it was seen", async () => {
    show(item('governance:GC2', 'governance', { kind: 'governance', proposal_id: 'GC2' },
      { title: 'Read the config first', summary: 'Seen 3 times · SwarmAI suggests a new rule', detail: 'checked' }));
    const card = await screen.findByTestId('needs-you-card');
    expect(card.querySelector('span[title]')).toHaveTextContent('Read the config first');
  });

  it('a held push says what it needs', async () => {
    show(item('ship:ship_hold:l2', 'ship', { kind: 'ship_hold', repo: '/r', branch: 'main', landing: 'l2' }));
    expect(await screen.findByTestId('needs-you-ask')).toHaveTextContent(en.needYou.ask.ship_hold);
  });
});

describe('governance', () => {
  const GOV = item('governance:GC1', 'governance', { kind: 'governance', proposal_id: 'GC1', rule: 'Read before writing',
    checked: 'AGENT R15', evidence: ['e1', 'e2', 'e3'] }, { brain: null });

  it.each([['accept', 'needs-you-governance-accept'], ['reject', 'needs-you-governance-reject'],
    ['defer', 'needs-you-governance-defer']])('%s decides the proposal', async (decision, testid) => {
    show(GOV);
    const card = await decidedHere();
    expect(card).toHaveTextContent('Read before writing');
    expect(card).toHaveTextContent('AGENT R15');
    expect(within(card).getAllByRole('listitem')).toHaveLength(3);
    fireEvent.click(screen.getByTestId(testid));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/eval/governance/decision', { proposal_id: 'GC1', decision }));
    await reread();
  });
});

describe('paused run', () => {
  const base = { kind: 'paused_run', project: 'P', run_id: 'run_1', owner_session_id: 'sess-1',
    continue_prompt: 'Continue pipeline run run_1 (project P).' };

  it("a decision's option answers it, then the run's own session opens with the continue prompt", async () => {
    http.post.mockResolvedValue({ data: { owner_session_id: 'sess-1' } });
    const onContinue = vi.fn(async () => true);
    const { close } = show(item('paused_run:run_1', 'paused_run', { ...base, state: 'decision', request_id: 'q1',
      question: 'Ship A or B?', options: [{ id: 'A', label: 'ship A' }, { id: 'B', label: 'ship B' }] }), { onContinue });
    const card = await decidedHere();
    expect(card).toHaveTextContent('Ship A or B?');
    fireEvent.click(screen.getAllByTestId('needs-you-option')[1]);
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/pipelines/run_1/decision', { request_id: 'q1', option_id: 'B' }));
    await waitFor(() => expect(onContinue).toHaveBeenCalledWith('sess-1',
      'I answered decision q1 on Needs You: B — ship B. Continue pipeline run run_1 (project P).'));
    expect(close).toHaveBeenCalled();
  });

  it('a stopped run resumes, then continues in its session; Drop asks first, then cancels', async () => {
    http.patch.mockImplementation(async (url: string) => ({ data: url.endsWith('/resume') ? { owner_session_id: 'sess-1' } : {} }));
    const onContinue = vi.fn(async () => false);
    show(item('paused_run:run_1', 'paused_run', { ...base, state: 'stopped' }), { onContinue });
    await decidedHere();
    fireEvent.click(screen.getByTestId('needs-you-run-cancel'));
    expect(http.patch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('needs-you-run-cancel-confirm-no'));
    expect(screen.queryByTestId('needs-you-run-cancel-confirm')).toBeNull();
    fireEvent.click(screen.getByTestId('needs-you-run-resume'));
    await waitFor(() => expect(http.patch).toHaveBeenCalledWith('/pipelines/run_1/resume'));
    await waitFor(() => expect(onContinue).toHaveBeenCalledWith('sess-1', 'Continue pipeline run run_1 (project P).'));
    // its session could not open: the card says where to continue
    expect(await screen.findByTestId('needs-you-run-note')).toHaveTextContent('run_1');
    fireEvent.click(screen.getByTestId('needs-you-run-cancel'));
    fireEvent.click(screen.getByTestId('needs-you-run-cancel-confirm-yes'));
    await waitFor(() => expect(http.patch).toHaveBeenCalledWith('/pipelines/run_1/cancel'));
  });

  it('an idle run (active, nobody driving it) continues in its session without a resume', async () => {
    const onContinue = vi.fn(async () => true);
    show(item('paused_run:run_1', 'paused_run', { ...base, state: 'idle' }), { onContinue });
    fireEvent.click(await screen.findByTestId('needs-you-run-resume'));
    await waitFor(() => expect(onContinue).toHaveBeenCalledWith('sess-1', 'Continue pipeline run run_1 (project P).'));
    expect(http.patch).not.toHaveBeenCalled();
  });

  it('a run whose working copy could not be made keeps the chat buttons', async () => {
    show(item('paused_run:run_1', 'paused_run', { ...base, state: 'worktree' }));
    expect(await screen.findByTestId('needs-you-send')).toBeInTheDocument();
    expect(screen.queryByTestId('needs-you-decision')).toBeNull();
  });
});

describe('template drift', () => {
  const DIFF = '--- SELF.md (yours)\n+++ SELF.md (new)\n@@ -1,2 +1,2 @@\n # SELF\n-old line\n+new line';

  it('an edited copy: the diff, merge in chat, replace only after a confirm, or keep mine', async () => {
    answerGet('/context-template-drift/SELF.md', { file: 'SELF.md', kind: 'edited', template_sha256: 'f'.repeat(64), diff: DIFF });
    const { onDispatch } = show(item('template_drift:SELF.md:abc', 'template_drift',
      { kind: 'template_drift', file: 'SELF.md', drift: 'edited', template_sha256: 'f'.repeat(64) }, { brain: null }));
    await decidedHere();
    expect(await screen.findByTestId('needs-you-drift-diff')).toHaveTextContent('+new line');
    expect(http.get).toHaveBeenCalledWith('/context-template-drift/SELF.md');
    expect(screen.getByTestId('needs-you-drift-merge').className).toContain('btn-primary');
    fireEvent.click(screen.getByTestId('needs-you-drift-merge'));
    expect(onDispatch).toHaveBeenLastCalledWith('prompt of template_drift:SELF.md:abc', { autoSend: true });
    fireEvent.click(screen.getByTestId('needs-you-drift-replace'));
    expect(http.post).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('needs-you-drift-replace-confirm-yes'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/context-template-drift/SELF.md/replace', { template_sha256: 'f'.repeat(64) }));
    fireEvent.click(screen.getByTestId('needs-you-drift-keep'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/context-template-drift/SELF.md/resolve'));
  });

  it('an untouched copy takes the new version or keeps mine; nothing to merge', async () => {
    answerGet('/context-template-drift/SELF.md', { file: 'SELF.md', kind: 'untouched', template_sha256: 'f'.repeat(64), diff: DIFF });
    show(item('template_drift:SELF.md:abc', 'template_drift', { kind: 'template_drift', file: 'SELF.md', drift: 'untouched' }));
    await decidedHere();
    expect(screen.queryByTestId('needs-you-drift-merge')).toBeNull();
    fireEvent.click(screen.getByTestId('needs-you-drift-apply'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/context-template-drift/SELF.md/apply'));
    await reread();
  });

  it('an unrecorded copy is compared in chat only', async () => {
    show(item('template_drift:SELF.md:abc', 'template_drift', { kind: 'template_drift', file: 'SELF.md', drift: 'unrecorded' }));
    expect(await screen.findByTestId('needs-you-send')).toBeInTheDocument();
    expect(screen.queryByTestId('needs-you-decision')).toBeNull();
  });
});

describe('a kept skill copy', () => {
  it('says how much it changes, shows the diff on demand, keeps it, or lets it go after a confirm', async () => {
    answerGet('/ddd/brains/A/kept-skill-copies/s_ddd-manager', { path: '/ws/Projects/A/4-capabilities/s_ddd-manager', changed_lines: 4,
      files: [{ file: 'SKILL.md', diff: '--- a\n+++ b\n@@ -1 +1 @@\n-old\n+<b>mine</b>', note: null },
        { file: 'extra.md', diff: null, note: 'not in the product\'s version (3 lines)' }] });
    show(item('brain_skill:A:s_ddd-manager', 'brain_skill', { kind: 'brain_skill_copy', brain: 'A', skill: 's_ddd-manager' }));
    await decidedHere();
    expect(await screen.findByTestId('needs-you-skill-summary')).toHaveTextContent('2 files, 4 lines changed');
    expect(http.get).toHaveBeenCalledWith('/ddd/brains/A/kept-skill-copies/s_ddd-manager');
    expect(screen.queryByTestId('needs-you-skill-file')).toBeNull();
    fireEvent.click(screen.getByTestId('needs-you-skill-diff'));
    // untrusted text stays text: the tag is shown, never rendered
    expect(screen.getAllByTestId('needs-you-skill-file')[0]).toHaveTextContent('+<b>mine</b>');
    expect(document.querySelector('[data-testid="needs-you-skill-file"] b')).toBeNull();
    fireEvent.click(screen.getByTestId('needs-you-skill-let-go'));
    expect(http.post).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('needs-you-skill-let-go-confirm-yes'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/ddd/brains/A/kept-skill-copies/s_ddd-manager/let-go'));
    fireEvent.click(screen.getByTestId('needs-you-skill-keep'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/ddd/brains/A/kept-skill-copies/s_ddd-manager/keep'));
  });
});

describe('newly read repositories', () => {
  it('one row per path: Keep, or Remove after a confirm', async () => {
    show(item('local_root:Demo', 'local_root', { kind: 'local_root', brain: 'Demo', paths: ['/code/app', '/code/lib'] }));
    await decidedHere();
    const rows = screen.getAllByTestId('needs-you-root');
    expect(rows.map((r) => r.getAttribute('data-path'))).toEqual(['/code/app', '/code/lib']);
    fireEvent.click(within(rows[0]).getByTestId('needs-you-root-keep'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/ddd/brains/Demo/local-roots/keep', { path: '/code/app' },
      { headers: { 'Content-Type': 'application/json' } }));
    fireEvent.click(within(rows[1]).getByTestId('needs-you-root-remove'));
    expect(http.post).toHaveBeenCalledTimes(1);
    fireEvent.click(within(rows[1]).getByTestId('needs-you-root-remove-confirm-yes'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/ddd/brains/Demo/local-roots/remove', { path: '/code/lib' },
      { headers: { 'Content-Type': 'application/json' } }));
  });
});

describe('a held push', () => {
  const HOLD = item('ship:ship_hold:l1', 'ship', { kind: 'ship_hold', repo: '/r', branch: 'main', landing: 'l1' }, { brain: null });

  it('Let it be pushed releases the hold as the person', async () => {
    show(HOLD);
    await decidedHere();
    fireEvent.click(screen.getByTestId('needs-you-ship-release'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/ship/release/person', { repo: '/r', landing: 'l1' }));
    await reread();
  });

  it('Revert asks first, then sends the choice to chat with the prompt (no route)', async () => {
    const { onDispatch } = show(HOLD);
    fireEvent.click(await screen.findByTestId('needs-you-ship-revert'));
    expect(onDispatch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('needs-you-ship-revert-confirm-yes'));
    expect(onDispatch).toHaveBeenLastCalledWith(`prompt of ship:ship_hold:l1\n\n${D.ship.revertChoice}`, { autoSend: true });
    expect(http.post).not.toHaveBeenCalled();
  });
});

describe('a job that cannot sign in', () => {
  it('Sign in opens Settings on the page where the sign-in is renewed', async () => {
    const seen: unknown[] = [];
    const on = (e: Event) => seen.push((e as CustomEvent).detail);
    window.addEventListener(OPEN_SETTINGS_EVENT, on);
    try {
      show(item('job_auth:j1', 'job', { kind: 'job_auth', job_id: 'j1', settings_tab: 'aws-account' }, { brain: null }));
      await decidedHere();
      fireEvent.click(screen.getByTestId('needs-you-sign-in'));
      expect(seen).toEqual([{ tab: 'aws-account' }]);
    } finally {
      window.removeEventListener(OPEN_SETTINGS_EVENT, on);
    }
  });
});

describe('stale ToDos', () => {
  it('one row per ToDo: Keep touches it, Cancel cancels it', async () => {
    show(item('todo:stale_pending', 'todo', { kind: 'todo_stale', status: 'pending', days: 30,
      todos: [{ id: 't1', title: 'Write the report', since: '2026-10-01T00:00:00Z' }, { id: 't2', title: 'Old idea', since: null }] },
      { brain: null }));
    await decidedHere();
    const rows = screen.getAllByTestId('needs-you-todo');
    expect(rows[0]).toHaveTextContent('Write the report');
    fireEvent.click(within(rows[0]).getByTestId('needs-you-todo-keep'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/todos/t1/keep'));
    fireEvent.click(within(rows[1]).getByTestId('needs-you-todo-cancel'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/todos/t2/mark-cancelled'));
  });
});

describe('a preserved database', () => {
  const DB = { kind: 'db_recovery', isolated_path: '/app/data.db.corrupt-1', variant: 'db', store: 'data.db',
    size: 5 * 1024 * 1024, modified_at: new Date(Date.now() - 3 * 3600_000).toISOString(), decision: null, recover_error: null };

  it('shows the file, its size and age; Try to recover records it; Discard asks first', async () => {
    show(item('db_recovery:/app/data.db.corrupt-1', 'db_recovery', DB, { brain: null, tier: 'blocking' }));
    await decidedHere();
    expect(screen.getByTestId('needs-you-db-file')).toHaveTextContent('/app/data.db.corrupt-1');
    expect(screen.getByTestId('needs-you-db-file')).toHaveTextContent('5.0 MB');
    expect(screen.getByTestId('needs-you-db-file')).toHaveTextContent('3 h');
    expect(screen.getByTestId('needs-you-db-discard').className).toContain('btn-danger');
    fireEvent.click(screen.getByTestId('needs-you-db-discard'));
    expect(http.post).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('needs-you-db-discard-confirm-no'));
    fireEvent.click(screen.getByTestId('needs-you-db-recover'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/db-recovery/recover', { isolated_path: '/app/data.db.corrupt-1' }));
    fireEvent.click(screen.getByTestId('needs-you-db-discard'));
    fireEvent.click(screen.getByTestId('needs-you-db-discard-confirm-yes'));
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/db-recovery/discard', { isolated_path: '/app/data.db.corrupt-1' }));
  });

  it('a recorded recovery says it takes effect after a restart and offers nothing to click again', async () => {
    show(item('db_recovery:x', 'db_recovery', { ...DB, decision: 'recover' }, { brain: null }));
    expect(await screen.findByTestId('needs-you-db-recorded')).toHaveTextContent(D.db.recorded);
    expect(screen.queryByTestId('needs-you-db-recover')).toBeNull();
    expect(screen.queryByTestId('needs-you-db-discard')).toBeNull();
  });

  it('a damaged copy is refused with the backend reason', async () => {
    http.post.mockRejectedValue(new Error('The preserved copy is still damaged'));
    show(item('db_recovery:x', 'db_recovery', DB, { brain: null }));
    fireEvent.click(await screen.findByTestId('needs-you-db-recover'));
    expect(await screen.findByTestId('needs-you-decide-error')).toHaveTextContent('The preserved copy is still damaged');
  });

  it('a preserved settings file can only be discarded; one left in place is handled in chat', async () => {
    show(item('db_recovery:c', 'db_recovery', { ...DB, isolated_path: '/app/config.json.corrupt-1', variant: 'file', store: 'config.json' }));
    await decidedHere();
    expect(screen.queryByTestId('needs-you-db-recover')).toBeNull();
    expect(screen.getByTestId('needs-you-db-discard')).toBeInTheDocument();
  });

  it('a file left in place keeps the chat buttons', async () => {
    show(item('db_recovery:c', 'db_recovery', { kind: 'db_recovery', isolated_path: '/app/config.json', variant: 'in_place' }));
    expect(await screen.findByTestId('needs-you-send')).toBeInTheDocument();
  });
});

describe('the staged change card and the Welcome card', () => {
  it('a staged change keeps Ask Swarm in chat next to Adopt / Discard', async () => {
    answerGet('/context-staging', { items: [] });
    const { onDispatch } = show(item('context_staging:TOOLS.md:a', 'context_staging', { kind: 'context_staged', file: 'TOOLS.md', ids: ['a'] }));
    fireEvent.click(await screen.findByTestId('needs-you-ask-swarm'));
    expect(onDispatch).toHaveBeenLastCalledWith('prompt of context_staging:TOOLS.md:a', { autoSend: false });
  });

  it('on the Welcome card, a kind decided on its card opens Needs You instead of filling the chat', () => {
    const onFill = vi.fn();
    const seen = vi.fn();
    window.addEventListener('swarm:show-needs-you', seen);
    try {
      render(<NeedsYouRow item={item('governance:GC1', 'governance', { kind: 'governance', proposal_id: 'GC1' }) as never}
        onFill={onFill} onSend={() => {}} />);
      fireEvent.click(screen.getByTestId('needs-you-row-fill'));
      expect(seen).toHaveBeenCalledTimes(1);
      expect(onFill).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('swarm:show-needs-you', seen);
    }
  });
});

describe('labels', () => {
  it('every decision label is in both languages', () => {
    const keys = (o: Record<string, unknown>, p = ''): string[] => Object.entries(o).flatMap(([k, v]) =>
      v && typeof v === 'object' ? keys(v as Record<string, unknown>, `${p}${k}.`) : [`${p}${k}`]);
    expect(keys(zh.needYou.decide).sort()).toEqual(keys(en.needYou.decide).sort());
    expect(zh.needYou.askSwarm).toBe('在对话里问 Swarm');
    expect(zh.needYou.decide.drift.merge).toBe('让 Swarm 合并，我再看');
  });

  it('sizes read as people read them', () => {
    expect([sizeText(512), sizeText(12 * 1024), sizeText(1.3 * 1024 * 1024), sizeText(null)]).toEqual(['512 B', '12 KB', '1.3 MB', '']);
  });
});
