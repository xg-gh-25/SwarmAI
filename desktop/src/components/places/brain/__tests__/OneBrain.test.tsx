/**
 * One Brain's page, over the real services (./page):
 * - its head, what waits, an unfinished setup, what it is made of, its documents beside it;
 * - Add knowledge, and every group at its foot: how it runs, the Project Agent, the
 *   evaluation, distribution, its repositories;
 * - what goes to a chat closes the page only when a chat took it, and is kept otherwise.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
vi.mock('../../../../services/api', async (orig) => {
  const { api } = await import('./backend');
  return { ...(await orig<object>()), default: api };
});
vi.mock('../../../file-viewer/FileViewer', () => ({ default: (p: { initialFile: { filePath: string } }) => <div data-testid="viewer">{p.initialFile.filePath}</div> }));
vi.mock('../../../swarm-out/live', async (orig) => ({ ...(await orig<object>()), useRuns: () => ({ data: { runs: [], asks: [] }, failed: false, reload: () => {} }) }));
vi.mock('../../../code-intel/CodeGraph', () => ({ CodeGraph: (p: { project: string; repo?: string }) => <div data-testid="code-graph">{p.project}/{p.repo ?? ''}</div> }));
vi.mock('../../../layout/LibraryTree', () => ({
  LibraryTree: (p: { rootPath: string; openPath?: string; showAllFiles?: boolean; onFileOpen: (path: string) => void }) => (
    <button data-testid="tree" data-root={p.rootPath} data-all={p.showAllFiles} data-open={p.openPath} onClick={() => p.onFileOpen(`${p.rootPath}/notes.md`)}>tree</button>),
}));
vi.mock('../../../ship/RepoShip', () => ({ RepoShip: () => null }));
const clip = vi.hoisted(() => ({ copyToClipboard: vi.fn(async (_t: string) => true) }));
vi.mock('../../../../utils/clipboard', () => clip);

import { ApiError } from '../../../../services/api';
import type { BrainDetail, BrainEvalReport, ProjectAgent } from '../../../../services/ddd';
import { openOverlayAt, takeOverlayTarget } from '../../../../utils/overlayTarget';
import { pageFiles } from '../../pageFiles';
import { api, asked, backend, brain, detail, general, hit, resetBackend } from './backend';
import { show } from './page';

const open = async (group?: string) => {
  openOverlayAt('brain-hub', 'SwarmAI');
  const page = show();
  await screen.findByTestId('brain-parts');
  if (group) fireEvent.click(await screen.findByTestId(`brain-more-${group}`));
  return page;
};
const heard = (name: string) => {
  const seen: unknown[] = [];
  const on = (e: Event) => seen.push((e as CustomEvent).detail);
  window.addEventListener(name, on);
  listeners.push(() => window.removeEventListener(name, on));
  return seen;
};
const listeners: Array<() => void> = [];
const sent = (page: Awaited<ReturnType<typeof open>>) => page.onDispatch.mock.lastCall!;

beforeEach(() => { resetBackend(); });
afterEach(() => { listeners.splice(0).forEach((f) => f()); cleanup(); pageFiles.reset(); takeOverlayTarget('brain-hub'); vi.clearAllMocks(); });

describe('its head', () => {
  it('its name, what it is about, how much it knows; only its own Brain is marked so', async () => {
    await open();
    expect(screen.getByTestId('place-title')).toHaveTextContent('SwarmAI');
    expect(screen.getByTestId('brain-about')).toHaveTextContent('What SwarmAI is about');
    expect(screen.getByTestId('brain-status')).toHaveTextContent('700 entries, 40 from this week');
    expect(screen.getByTestId('brain-status')).toHaveTextContent("Swarm's own Brain");
    fireEvent.click(screen.getByTestId('brains-item-AIDLC'));
    expect(screen.getByTestId('brain-status')).not.toHaveTextContent("Swarm's own Brain");
  });

  it('without a description it offers to write one, in a chat that waits for the words', async () => {
    resetBackend([brain('SwarmAI', 7, 0, { description: undefined })]);
    const page = await open();
    fireEvent.click(screen.getByTestId('brain-describe'));
    expect(sent(page)[0]).toContain('Projects/SwarmAI/aim.json');
    expect(sent(page)[1]).toEqual({ autoSend: false });
  });

  it('its level is said with where it goes, changed in place, and a refusal keeps the old one', async () => {
    const at = (level: string, extra: object = {}) => ({ level, written: true, floor: [], cloud: true, oldList: false, switch: true, ...extra });
    resetBackend();
    backend['/ddd/brains/SwarmAI'] = detail('SwarmAI', { level: at('public') } as Partial<BrainDetail>);
    api.put.mockResolvedValueOnce({ data: at('private', { cloud: false }) });
    await open();
    const pick = await screen.findByTestId('brain-level-pick') as HTMLSelectElement;
    expect(pick.value).toBe('public');
    expect(screen.getByTestId('brain-level-goes')).toHaveTextContent('every Hive of yours, EC2 and Elastic Workers included');
    fireEvent.change(pick, { target: { value: 'private' } });
    await waitFor(() => expect(pick.value).toBe('private'));
    expect(api.put).toHaveBeenLastCalledWith('/ddd/brains/SwarmAI/level', { level: 'private' });
    expect(screen.getByTestId('brain-level-goes')).toHaveTextContent('stays on this computer');
    api.put.mockRejectedValueOnce(new ApiError({ code: 'HTTP_409', message: 'SwarmAI stays internal' }, 409));
    fireEvent.change(pick, { target: { value: 'internal' } });
    await waitFor(() => expect(screen.getByTestId('brain-level-failed')).toHaveTextContent('The level was not changed'));
    expect(pick.value).toBe('private');
  });

  it('one held up says why and cannot be set to public; one nobody chose says so', async () => {
    resetBackend();
    backend['/ddd/brains/SwarmAI'] = detail('SwarmAI', { level: { level: 'internal', written: true, cloud: true, oldList: false, switch: false, floor: [{ kind: 'repository', name: 'svc' }] } } as Partial<BrainDetail>);
    backend['/ddd/brains/AIDLC'] = detail('AIDLC', { level: { level: 'internal', written: false, cloud: true, oldList: false, switch: true, floor: [] } } as Partial<BrainDetail>);
    await open();
    expect(await screen.findByTestId('brain-level-held')).toHaveTextContent('svc is an internal repository');
    expect(within(screen.getByTestId('brain-level')).getByRole('option', { name: 'Public' })).toBeDisabled();
    expect(screen.getByTestId('brain-level-goes')).toHaveTextContent('Its tasks run only on your own machine');
    expect(screen.queryByTestId('brain-level-switch')).toBeNull();   // Settings lists no switch: no way to it
    fireEvent.click(screen.getByTestId('brains-item-AIDLC'));
    await waitFor(() => expect(screen.getByTestId('brain-level-pick')).toHaveDisplayValue('Not chosen (counts as internal)'));
    const settings = heard('swarm:open-settings');
    fireEvent.click(await screen.findByTestId('brain-level-switch'));
    expect(settings).toEqual([{ tab: 'human-settings' }]);
  });

  it('one that carries the built-in name says what to do about it', async () => {
    resetBackend([brain('general', 7)], general({ shadowed: true }));
    openOverlayAt('brain-hub', 'general');
    show();
    expect(await screen.findByTestId('brain-clash')).toHaveTextContent('rename it');
    // by that name the lists are the built-in Brain's
    expect(screen.queryByTestId('brain-last')).toBeNull();
    expect(screen.queryByTestId('brain-search-in')).toBeNull();
    expect(screen.queryByTestId('brain-more-knowledge')).toBeNull();
  });

  it('what waits is counted by kind and decided in Needs You; nothing waiting, no line', async () => {
    await open();
    expect(screen.queryByTestId('brain-waits')).toBeNull();
    cleanup();
    backend['/ddd/brains/SwarmAI'] = detail('SwarmAI', { pendingBySource: { brain_skill: 2, job: 1 } });
    resetWaits();
    const needs = heard('swarm:show-needs-you');
    await open();
    const line = screen.getByTestId('brain-waits');
    expect(line).toHaveTextContent('1 failing job, 2 other things');
    fireEvent.click(within(line).getByRole('button'));
    expect(needs).toHaveLength(1);
  });
  const resetWaits = () => { backend['/ddd/brains'] = { brains: [brain('SwarmAI', 7, 0, { pendingBySource: { brain_skill: 2, job: 1 }, health: { pending: 3, liveRun: false, lastChangeRelative: '--' } })], pinned: ['SwarmAI'], general: general() }; };

  it('an unfinished setup says how far it is and goes on in a chat', async () => {
    const d = { setupState: 'setting-up' as const, setupProgress: { done: 4, total: 9, next: '② Knowledge/content' }, setupParked: 2 };
    resetBackend([brain('SwarmAI', 7, 0, d)]);
    backend['/ddd/brains/SwarmAI'] = detail('SwarmAI', { setupState: 'setting-up' });
    const page = await open();
    const line = screen.getByTestId('bm-setup');
    expect(line).toHaveTextContent('4 of 9');
    fireEvent.click(within(line).getByRole('button'));
    expect(sent(page)[0]).toContain('SwarmAI');
    expect(sent(page)[1]).toEqual({ autoSend: true });
    expect(page.close).toHaveBeenCalled();
  });

  it('a Brain that could not be read says why, and Retry reads it', async () => {
    backend['/ddd/brains/SwarmAI'] = new ApiError({ code: 'X', message: 'failed', detail: 'locked' } as never, 500);
    openOverlayAt('brain-hub', 'SwarmAI');
    show();
    const err = await screen.findByTestId('brain-detail-error');
    expect(err).toHaveTextContent('locked');
    backend['/ddd/brains/SwarmAI'] = detail();
    fireEvent.click(within(err).getByRole('button'));
    expect(await screen.findByTestId('brain-parts')).toBeInTheDocument();
  });
});

describe('its files', () => {
  it('are on the page from the start, none left out, and one opens beside it', async () => {
    await open();
    const tree = screen.getByTestId('tree');
    expect(tree).toHaveAttribute('data-root', 'Projects/SwarmAI');
    expect(tree).toHaveAttribute('data-all', 'true');
    fireEvent.click(tree);
    expect(await screen.findByTestId('viewer')).toHaveTextContent('Projects/SwarmAI/notes.md');
    expect(screen.getByTestId('tree')).toHaveAttribute('data-open', 'Projects/SwarmAI/notes.md');
  });

  it('the General Brain has them too: its documents', async () => {
    openOverlayAt('brain-hub', 'General');
    show();
    expect(await screen.findByTestId('tree')).toHaveAttribute('data-root', 'Knowledge/Library');
  });
});

describe('what it is made of', () => {
  it('six parts in words; the documents of what it knows with what is new in each', async () => {
    backend['/ddd/brain/recent'] = { decisions: [], week_by_doc: { 'TECH.md': 12 } };
    await open();
    expect(screen.getAllByTestId(/^part-(identity|knowledge|gates|capabilities|delivery|refresher)$/)).toHaveLength(6);
    await waitFor(() => expect(screen.getByTestId('part-file-TECH.md')).toHaveTextContent(/How it is built12 from this week · 5 hours ago/));
    expect(screen.getByTestId('part-file-PRODUCT.md')).not.toHaveTextContent('week');
    expect(within(screen.getByTestId('part-gates')).queryByRole('button')).toBeNull();   // nothing to open
  });

  it('a part opens in place, also with one document in it; the document opens beside the page', async () => {
    await open();
    const part = screen.getByTestId('part-open-identity');
    expect(part).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(part);
    expect(part).toHaveAttribute('aria-expanded', 'true');
    expect(screen.queryByTestId('viewer')).toBeNull();
    fireEvent.click(within(screen.getByTestId('part-identity')).getByTestId('part-file-AGENTS.md'));
    expect(await screen.findByTestId('viewer')).toHaveTextContent('Projects/SwarmAI/AGENTS.md');
  });

  it('a document opens at once; a skill opens its SKILL.md; the open one is marked', async () => {
    await open();
    fireEvent.click(screen.getByTestId('part-file-TECH.md'));
    expect(await screen.findByTestId('viewer')).toHaveTextContent('Projects/SwarmAI/2-understanding/TECH.md');
    expect(screen.getByTestId('part-file-TECH.md')).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByTestId('part-open-capabilities'));
    fireEvent.click(screen.getByTestId('part-file-s_ship-it'));
    await waitFor(() => expect(screen.getByTestId('viewer')).toHaveTextContent('4-capabilities/s_ship-it/SKILL.md'));
    expect(screen.queryByTestId('part-file-experts')).toBeNull();   // a folder: said, not a button
    expect(screen.getByTestId('part-capabilities')).toHaveTextContent('experts');
  });

  it('↑ and ↓ walk its documents, also after a search in it came and went', async () => {
    await open();
    const field = screen.getByTestId('brain-search-in');
    fireEvent.change(field, { target: { value: 'board' } });
    expect(await screen.findByTestId('brain-found')).toBeInTheDocument();
    fireEvent.change(field, { target: { value: '' } });
    fireEvent.click(await screen.findByTestId('part-file-PRODUCT.md'));
    expect(await screen.findByTestId('viewer')).toHaveTextContent('PRODUCT.md');
    fireEvent.keyDown(screen.getByTestId('part-file-PRODUCT.md'), { key: 'ArrowDown' });
    await waitFor(() => expect(screen.getByTestId('viewer')).toHaveTextContent('TECH.md'));
  });

  it('its last decisions, whenever they were', async () => {
    backend['/ddd/brain/recent'] = { decisions: [hit('Long ago', { date: '2025-01-02' })], week_by_doc: {} };
    await open();
    expect(await screen.findByText('Long ago')).toBeInTheDocument();
    expect(asked).toContain('GET /ddd/brain/recent?brain=SwarmAI');
  });
});

describe('Add knowledge', () => {
  const add = (value: string) => {
    const input = screen.getByTestId('bm-add-material-input');
    fireEvent.change(input, { target: { value } });
    fireEvent.keyDown(input, { key: 'Enter' });
  };
  it('collects material by what becomes of it and sends one prompt; with no chat it stays', async () => {
    const page = await open();
    fireEvent.click(screen.getByTestId('bm-add-open'));
    expect(screen.getByTestId('bm-add-send')).toBeDisabled();
    add('https://wiki.acme.dev/runbook'); add('/Users/me/notes/');
    expect(screen.getByTestId('bm-add')).toHaveTextContent('1 to read · 1 to keep');
    page.onDispatch.mockReturnValueOnce(false);
    fireEvent.click(screen.getByTestId('bm-add-send'));
    expect(screen.getByTestId('bm-add')).toHaveTextContent('1 to read · 1 to keep');
    expect(page.close).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('bm-add-send'));
    expect(sent(page)[0]).toContain('Add knowledge to the "SwarmAI" Brain');
    expect(sent(page)[0]).toContain('- https://wiki.acme.dev/runbook');
    expect(page.close).toHaveBeenCalledTimes(1);
  });
  it('what a folder is comes late: it lands although the card was closed and opened meanwhile', async () => {
    let answer: (v: unknown) => void = () => undefined;
    backend['/ddd/starter-kind'] = () => new Promise((ok) => { answer = ok; });
    await open();
    fireEvent.click(screen.getByTestId('bm-add-open'));
    add('/Users/me/work/repo/');
    await waitFor(() => expect(asked.some((a) => a.includes('/ddd/starter-kind'))).toBe(true));
    fireEvent.click(screen.getByTestId('bm-add-open'));
    fireEvent.click(screen.getByTestId('bm-add-open'));
    answer({ path: '/Users/me/work/repo', role: 'GOVERN', why: 'a repository', roots: [] });
    await waitFor(() => expect(screen.getByTestId('bm-add')).toHaveTextContent('1 repository or asset to look after'));
  });

  it('Escape closes it, back on its button; what was added is there again', async () => {
    const page = await open();
    fireEvent.click(screen.getByTestId('bm-add-open'));
    add('https://wiki.acme.dev/runbook');
    fireEvent.keyDown(screen.getByTestId('bm-add-send'), { key: 'Escape' });
    expect(screen.queryByTestId('bm-add')).toBeNull();
    expect(document.activeElement).toBe(screen.getByTestId('bm-add-open'));
    expect(page.close).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('bm-add-open'));
    expect(screen.getByTestId('bm-add')).toHaveTextContent('https://wiki.acme.dev/runbook');
  });
});

describe('how it runs', () => {
  const run = (id: string, extra: object = {}) => ({ id, requirement: id, status: 'running', profile: 'full', progress: '5/8', created_at: '2026-11-01T09:00:00Z', updated_at: '2026-11-01T09:30:00Z', pause_kind: null, needs_you: false, ...extra });

  it('its numbers, and its own runs under way as lanes that open in Pipelines', async () => {
    backend['/pipelines/analytics'] = { overall: null, trend: [], by_project: [{ project: 'SwarmAI', runs: [run('run_go'), run('run_ask', { status: 'paused', needs_you: true, pause_kind: 'decision' })] }, { project: 'AIDLC', runs: [run('run_other')] }] };
    const opened = heard('swarm:show-pipeline');
    await open('map');
    await waitFor(() => expect(screen.getAllByTestId(/^bm-lane-run_/).map((n) => n.dataset.testid)).toEqual(['bm-lane-run_ask', 'bm-lane-run_go']));
    expect(screen.getAllByTestId('bm-lane-dot-run_go')).toHaveLength(8);
    fireEvent.click(screen.getByTestId('bm-lane-run_go'));
    expect(opened).toEqual([{ runId: 'run_go' }]);
  });

  it('its runs as a whole open Pipelines on this Brain', async () => {
    const opened = heard('swarm:show-pipeline');
    await open('map');
    fireEvent.click(screen.getByTestId('bm-runs'));
    expect(opened).toEqual([{ runId: 'brain:SwarmAI' }]);
  });

  it('nothing under way says so; a part opens its group, in view', async () => {
    const into = vi.fn();
    HTMLElement.prototype.scrollIntoView = into;   // jsdom has none
    await open('map');
    await waitFor(() => expect(screen.getByTestId('bm-runs')).toHaveTextContent('nothing under way'));
    into.mockClear();
    fireEvent.click(screen.getByTestId('bm-agent'));
    expect(await screen.findByTestId('bm-panel-agent')).toBeInTheDocument();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('brain-more-agent')));
    expect(into.mock.contexts).toContain(screen.getByTestId('brain-more-agent'));
    delete (HTMLElement.prototype as Partial<HTMLElement>).scrollIntoView;
  });
});

it('each of the six parts on the map leads to its own row; one that may be empty has no warning', async () => {
  await open('map');
  const at = (key: string) => { fireEvent.click(screen.getByTestId(`bm-sec-${key}`)); return document.activeElement; };
  expect(at('identity')).toBe(screen.getByTestId('part-open-identity'));
  expect(at('capabilities')).toBe(screen.getByTestId('part-open-capabilities'));
  expect(screen.getByTestId('part-file-s_ship-it')).toBeInTheDocument();      // unfolded
  expect(at('gates')).toBe(screen.getByTestId('part-gates'));
  expect(screen.getByTestId('bm-sec-gates').querySelector('[data-tone]')).toBeNull();
  expect(screen.getByTestId('bm-sec-identity').querySelector('[data-tone="ok"]')).not.toBeNull();
  fireEvent.click(screen.getByTestId('bm-brain'));
  expect(await screen.findByTestId('brainhub-learned')).toBeInTheDocument();
});

describe('the Project Agent', () => {
  const AGENT = { path: 'project-agent.yaml', revision: 'abcdef123456', identity: 'The **brain** of it.', defaultMode: 'code-change', reservedForHuman: ['push'], gates: ['no_git_push'], problems: [],
    policies: [{ text: 'One run per requirement', path: '2-understanding/TECH.md', line: 12 }],
    modes: [{ id: 'code-change', when: 'a fix', repos: ['swarmai'], setup: [{ command: 'uv sync', source: 'ci', repo: 'swarmai', cwd: 'backend' }], validations: [{ id: 'tsc', command: 'npx tsc', source: 'ci' }], skills: ['s_release'], gates: [] }] } as unknown as ProjectAgent;
  const withAgent = (projectAgent: ProjectAgent | null | undefined) => { backend['/ddd/brains/SwarmAI'] = detail('SwarmAI', { projectAgent } as Partial<BrainDetail>); };

  it('what a run reads: rendered, each requirement with its source, nothing to confirm', async () => {
    withAgent(AGENT);
    await open('agent');
    const def = screen.getByTestId('bm-agent-def');
    expect(screen.getByTestId('pa-identity')).toHaveTextContent('The brain of it.');
    expect(def).toHaveTextContent('uv sync · swarmai/backend');
    expect(screen.getByTestId('pa-gates')).toHaveTextContent('no_git_push');
    fireEvent.click(screen.getByTestId('pa-policy-source-0'));
    expect(await screen.findByTestId('viewer')).toHaveTextContent('Projects/SwarmAI/2-understanding/TECH.md');
    expect(within(def).queryByRole('checkbox')).toBeNull();
  });

  it('a problem is said on the group and in it; no identity and no requirements say so', async () => {
    withAgent({ ...AGENT, problems: ['mode x has no checks'], identity: '', policies: [] } as unknown as ProjectAgent);
    await open('agent');
    expect(screen.getByTestId('brain-more-agent')).toHaveTextContent('has a problem');
    expect(screen.getByTestId('bm-agent-problems')).toHaveTextContent('mode x has no checks');
    expect(screen.getByTestId('pa-identity-missing')).toBeInTheDocument();
    expect(screen.getByTestId('pa-policies-empty')).toBeInTheDocument();
  });

  it('a change goes to a chat; with none to take it, it is copied and the words stay', async () => {
    withAgent(AGENT);
    const page = await open('agent');
    fireEvent.change(screen.getByTestId('bm-agent-note'), { target: { value: 'run lint too' } });
    page.onDispatch.mockReturnValueOnce(false);
    fireEvent.click(screen.getByTestId('bm-agent-revise'));
    await waitFor(() => expect(clip.copyToClipboard).toHaveBeenCalledWith(expect.stringContaining('run lint too')));
    expect(screen.getByTestId('bm-agent-note')).toHaveValue('run lint too');
    fireEvent.click(screen.getByTestId('bm-agent-revise'));
    expect(sent(page)[0]).toContain('Change the Project Agent of the SwarmAI Brain');
    expect(page.close).toHaveBeenCalledTimes(1);
  });

  it('none yet: it is drafted in a chat; and work is sent with a title of its own', async () => {
    const page = await open('agent');
    fireEvent.click(screen.getByTestId('bm-agent-generate'));
    expect(sent(page)[0]).toContain('Draft the Project Agent of the SwarmAI Brain');
    expect(screen.getByTestId('bm-agent-submit')).toBeDisabled();
    fireEvent.change(screen.getByTestId('bm-agent-req'), { target: { value: 'Make the cap count bytes' } });
    fireEvent.click(screen.getByTestId('brain-more-repos'));      // another group, and back: the words are kept
    fireEvent.click(screen.getByTestId('brain-more-agent'));
    fireEvent.click(screen.getByTestId('bm-agent-submit'));
    expect(sent(page)[0]).toContain('Title: Make the cap count bytes\nRequirement: Make the cap count bytes');
  });
});

describe('the evaluation', () => {
  const EVAL = { project: 'SwarmAI', computed_at: '2026-11-01T04:00:00Z', window_days: 30,
    health: { target: 0.9, min_sample: 10, rate: 0.8919, scored: 37, since: '2026-10-29T08:34:00Z', counts: {}, entries: 1931, duplicates: { groups: 1, extra: 1, shown: [{ head: 'Caps count bytes', places: [{ rel: '2-understanding/TECH.md', line: 3 }, { rel: '2-understanding/PROJECT.md', line: 9 }] }] } },
    used: { min_sample: 10, runs: 8, citing: 3, rate: null, since: '2026-10-25T00:00:00Z', shown: [], missed: [{ unit_id: 'u1', run_id: 'run_m', at: '2026-10-31T00:00:00Z', title: 'Same as an entry' }], missed_total: 1,
      written_used: { rate: null, mature_written: 0, mature_used: 0, young_written: 1344, window_days: 14 } } } as unknown as BrainEvalReport;

  it('two numbers and what each rests on; a missed use opens its run, a duplicate its document', async () => {
    backend['/ddd/brains/SwarmAI/eval'] = EVAL;
    const runs = heard('swarm:show-pipeline');
    await open('eval');
    expect(await screen.findByTestId('bm-eval-top-health')).toHaveTextContent('89%');
    expect(screen.getByTestId('brain-more-eval')).toHaveTextContent('89%');
    expect(screen.getByTestId('bm-eval-top-used')).toHaveTextContent('3 / 8');
    fireEvent.click(within(screen.getByTestId('bm-eval-duplist')).getByRole('button'));
    expect(await screen.findByTestId('viewer')).toHaveTextContent('Projects/SwarmAI/2-understanding/TECH.md');
    fireEvent.click(within(screen.getByTestId('bm-eval-missed')).getByRole('button'));   // Pipelines takes the page
    expect(runs).toEqual([{ runId: 'run_m' }]);
  });

  it('what nobody measured says so, and a small sample how small: never a number', async () => {
    backend['/ddd/brains/SwarmAI/eval'] = { ...EVAL, health: { ...EVAL.health, rate: null, scored: null, duplicates: null, entries: null }, used: { ...EVAL.used, runs: 0, citing: 0, missed: null, missed_total: null, written_used: null } };
    await open('eval');
    expect(await screen.findByTestId('bm-eval-top-health')).toHaveTextContent('not measured');
    expect(screen.getByTestId('bm-eval')).not.toHaveTextContent(/\d%|\b0\b/);
    cleanup();
    backend['/ddd/brains/SwarmAI/eval'] = { ...EVAL, health: { ...EVAL.health, rate: null, scored: 3 } };
    await open('eval');
    expect(await screen.findByTestId('bm-eval-top-health')).toHaveTextContent('too few to rate (3)');
  });

  it('unreadable says so', async () => {
    backend['/ddd/brains/SwarmAI/eval'] = new Error('no');
    await open('eval');
    expect(await screen.findByTestId('bm-eval-failed')).toBeInTheDocument();
  });
});

describe('distribution', () => {
  const state = (has: boolean, changed: boolean | null) => ({ has_output: has, output_path: has ? 'dist/aim' : null, last_distribute_time: has ? '2026-11-20T01:00:00Z' : null, source_changed_since: changed });
  it.each([[false, null, 'never'], [true, true, 'out of date'], [true, false, 'up to date'], [true, null, 'cannot be told']])('package %s, changed %s: "%s"', async (has, changed, says) => {
    backend['/ddd/brains/SwarmAI/distribution'] = state(has, changed);
    await open('distribute');
    expect((await screen.findByTestId('distribute-freshness')).textContent!.toLowerCase()).toContain(says);
  });

  it('starts in a chat that waits for the person; with no chat the message is copied', async () => {
    backend['/ddd/brains/SwarmAI/distribution'] = state(false, null);
    const page = await open('distribute');
    page.onDispatch.mockReturnValueOnce(false);
    fireEvent.click(await screen.findByTestId('distribute-button'));
    expect(clip.copyToClipboard).toHaveBeenCalledWith('distribute this ddd: SwarmAI');
    fireEvent.click(screen.getByTestId('distribute-button'));
    expect(sent(page)).toEqual(['distribute this ddd: SwarmAI', { autoSend: false }]);
    expect(clip.copyToClipboard).toHaveBeenCalledTimes(1);
  });
});

describe('its repositories', () => {
  const root = { path: '/work/swarmai', state: 'confirmed', source: 'new-brain', graphBuilt: true };
  const repos = (d: Partial<BrainDetail>) => { backend['/ddd/brains/SwarmAI'] = detail('SwarmAI', d); };

  it('who added each; Remove takes it back, a refusal says why and it stays', async () => {
    backend['/ddd/brains/SwarmAI/local-roots'] = { localRoots: [root] };
    backend['POST /ddd/brains/SwarmAI/local-roots/remove'] = new ApiError({ code: 'X', message: 'no', detail: 'a run is using it' } as never, 409);
    await open('repos');
    const row = await screen.findByTestId('local-root');
    expect(row).toHaveTextContent('added when this Brain was created');
    fireEvent.click(within(row).getByTestId('local-root-remove'));
    expect(await screen.findByTestId('local-root-refused')).toHaveTextContent('a run is using it');
    expect(screen.getByTestId('local-root')).toBeInTheDocument();
    backend['POST /ddd/brains/SwarmAI/local-roots/remove'] = { localRoots: [] };
    fireEvent.click(screen.getByTestId('local-root-remove'));
    expect(await screen.findByTestId('local-roots-none')).toBeInTheDocument();
    expect(asked.at(-1)).toBe('POST /ddd/brains/SwarmAI/local-roots/remove {"path":"/work/swarmai"}');
  });

  it('the code graph is read only when unfolded; with two repositories the status and the graph follow the choice', async () => {
    repos({ hasCodeIntel: true });
    backend['/code-intel/SwarmAI/graphs'] = { graphs: [{ repo: 'app' }, { repo: 'infra' }] };
    const status = { symbol_count: 10, edge_count: 1, file_count: 1, languages: {}, last_indexed_at: '2026-01-01T00:00:00', indexed_commit: null, freshness_status: 'fresh' };
    backend['/code-intel/SwarmAI/summary'] = (p: { repo?: string }) => ({ ...status, symbol_count: p.repo === 'infra' ? 77 : 10, freshness_status: p.repo === 'infra' ? 'rebuilding' : 'fresh' });
    await open('repos');
    expect(asked.some((a) => a.includes('/code-intel/'))).toBe(false);
    fireEvent.click(await screen.findByTestId('codegraph-toggle'));
    expect(await screen.findByTestId('code-graph')).toHaveTextContent('SwarmAI/app');
    fireEvent.change(screen.getByTestId('codegraph-repo'), { target: { value: 'infra' } });
    expect(screen.getByTestId('code-graph')).toHaveTextContent('SwarmAI/infra');
    await waitFor(() => expect(screen.getByTestId('codeintel-status')).toHaveTextContent('77'));
    expect(screen.getByTestId('codeintel-age')).toHaveTextContent('being built again');
    fireEvent.click(screen.getByTestId('codeintel-reindex'));
    expect(api.post).toHaveBeenCalledWith('/code-intel/SwarmAI/reindex');
    expect(screen.getByTestId('codeintel-reindex')).toBeDisabled();
  });

  it('the documents the repositories hold: what to read first, the rest behind a line, the text on a click', async () => {
    repos({ hasSpecs: true });
    backend['/ddd/brains/SwarmAI/specs'] = { available: true, repos: [{ repo: 'app', docs: [{ path: 'docs/design/x.md', tier: 2, flags: [] }, { path: 'README.md', tier: 1, flags: ['stale'] }], api_contracts: [] }] };
    backend['/ddd/brains/SwarmAI/specs/doc'] = { text: '# Read me' };
    await open('repos');
    expect(screen.queryByTestId('codegraph')).toBeNull();   // no graph, no line for it
    fireEvent.click(await screen.findByTestId('specs-toggle'));
    const docs = await screen.findAllByTestId('spec-doc');
    expect(docs[0]).toHaveTextContent('README.md');
    expect(within(docs[0]).getByLabelText(/flag/i)).toBeInTheDocument();
    expect(screen.getByTestId('spec-tier-2')).toHaveTextContent('(1)');
    fireEvent.click(docs[0]);
    expect(await screen.findByText('# Read me')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('spec-doc-close'));
    expect(screen.queryByTestId('spec-doc-view')).toBeNull();
  });
});
