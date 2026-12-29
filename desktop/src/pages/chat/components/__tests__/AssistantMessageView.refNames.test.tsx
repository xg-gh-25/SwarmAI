/**
 * An internal id in an assistant's reply reads as the name of what it stands for
 * (pages/chat/refNames.ts, RefName, services/refNames.ts).
 *
 * Questions, on the REAL AssistantMessageView and MarkdownRenderer (only the HTTP call is a
 * stand-in):
 * - a known id in a sentence, or as a whole inline code span, is a chip with its title; the
 *   id is in the tooltip, on hover and on keyboard focus; alone in brackets it is an icon and
 *   the name is not written again;
 * - an unknown id, a failed lookup, fenced code, a link and a command that holds an id are
 *   exactly as written, and the last three are never asked for;
 * - the id at the end of streaming text is not asked for until something follows it;
 * - Copy copies the markdown with the ids; a title is text, never markup;
 * - a commit is asked for on the first hover or focus only;
 * - one request carries every id of a reply, at most fifty; a click opens what the id names;
 * - a user's message and any other MarkdownRenderer are untouched.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';
import type { ContentBlock, Message } from '../../../../types';

const post = vi.hoisted(() => vi.fn());
vi.mock('../../../../services/api', () => ({ default: { post, get: vi.fn().mockRejectedValue(new Error('no backend')) } }));
const copied = vi.hoisted(() => vi.fn());
vi.mock('../../../../utils/clipboard', () => ({ copyToClipboard: copied }));
vi.mock('../../../../contexts/HealthContext', () => ({
  useHealth: () => ({ health: { status: 'connected' }, triggerHealthCheck: vi.fn() }),
}));
const card = vi.hoisted(() => ({ onShown: (() => {}) as () => void }));
vi.mock('../RefRunCard', () => ({
  RefRunCard: (p: { dispatchId: string; onShown: () => void }) => {
    card.onShown = p.onShown;
    return <input data-testid="run-card" data-id={p.dispatchId} />;
  },
}));

import MarkdownRenderer from '../../../../components/common/MarkdownRenderer';
import { ToastProvider } from '../../../../contexts/ToastContext';
import { setOverlayCtxBridge } from '../../../../components/layout/overlayRegistry';
import { OPEN_CANVAS_RUNS_EVENT } from '../../../../utils/canvasRuns';
import { REF_TAG, rehypeRefNames } from '../../refNames';
import { AssistantMessageView } from '../AssistantMessageView';
import { UserMessageView } from '../UserMessageView';
import { APP_ZOOM_EVENT } from '../../../../utils/layoutViewport';
import { atAppZoom } from '../../../../__tests__/helpers/appZoom';

const SO = 'so_0123456789ab';
const PL = 'pl_0a1b2c3d';
const RUN = 'run_0a1b2c3d';
const SHA = 'abc1234';
const NAMES: Record<string, Record<string, unknown>> = {
  [SO]: { kind: 'dispatch', title: 'Fix the signer timeout', dispatch_id: SO, state: 'closed', why: 'discarded' },
  [PL]: { kind: 'plan', title: 'Three part cleanup', owner: 's-one' },
  [RUN]: { kind: 'run', title: 'Retry a dropped upload', state: 'running', listed: true },
  'tracker#42': { kind: 'dispatch', title: 'By its outside object', dispatch_id: SO },
  'PROJ-7': { kind: 'dispatch', title: 'By its key', dispatch_id: SO },
  [SHA]: { kind: 'commit', title: 'fix: two parts', repo: 'alpha' },
};

/** every id asked for so far, in order */
const asked = (): string[] => post.mock.calls.flatMap(([, body]) => (body as { ids: string[] }).ids);

vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });

beforeEach(() => {
  post.mockReset();
  copied.mockReset();
  post.mockImplementation(async (_url: string, body: { ids: string[] }) => ({
    data: { names: Object.fromEntries(body.ids.filter((i) => i in NAMES).map((i) => [i, NAMES[i]])) },
  }));
});

const inApp = (ui: ReactElement, client = new QueryClient()) => (
  <QueryClientProvider client={client}><ToastProvider>{ui}</ToastProvider></QueryClientProvider>
);
const message = (text: string): Message => ({
  id: 'm1', role: 'assistant', content: [{ type: 'text', text } as ContentBlock], timestamp: new Date().toISOString(),
});
const view = (text: string, props: Partial<Parameters<typeof AssistantMessageView>[0]> = {}) =>
  <AssistantMessageView message={message(text)} sessionId="s-one" {...props} />;
const show = (text: string, props = {}) => render(inApp(view(text, props)));
/** the reply's chips, once all *n* are named */
const chips = (n = 1) => waitFor(() => {
  const got = screen.getAllByTestId('ref-name');
  expect(got).toHaveLength(n);
  return got;
});
/** long enough for the pointer's rest and for a batch to go out and come back */
const settle = (ms = 400) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
/** focus as the Tab key gives it (jsdom matches :focus-visible for no focus) */
function tabTo(el: HTMLElement) {
  const matches = el.matches.bind(el);
  el.matches = (q: string) => (q === ':focus-visible' ? document.activeElement === el : matches(q));
  act(() => el.focus());
}
const body = (c: HTMLElement) => (c.querySelector('.markdown-content') as HTMLElement).textContent;

describe('an id in a reply', () => {
  it('is a chip with the title, in a sentence and as a whole inline code span', async () => {
    const { container } = show(`I sent ${SO}, planned \`${PL}\` and started ${RUN}.`);
    expect((await chips(3)).map((c) => [c.dataset.kind, c.dataset.mode, c.querySelector('bdi')?.textContent])).toEqual([
      ['dispatch', 'chip', 'Fix the signer timeout'], ['plan', 'chip', 'Three part cleanup'], ['run', 'chip', 'Retry a dropped upload']]);
    expect(body(container)).not.toMatch(/so_|pl_|run_/);
    expect(container.querySelector('code')).toBeNull();
    // one request for the whole reply
    expect(post.mock.calls.map((c) => c.slice(0, 2))).toEqual([['/swarm-out/names', { ids: [SO, PL, RUN] }]]);
  });

  it("is also a dispatch's source_ref, whatever it names, and stops where the sentence goes on", async () => {
    show(`任务tracker#42，还有PROJ-7。See run:${RUN}.`);
    expect((await chips(3)).map((c) => c.querySelector('bdi')?.textContent))
      .toEqual(['By its outside object', 'By its key', 'Retry a dropped upload']);
  });

  it.each([
    ['full width', `the timeout fix（${SO}）is in`, '（', '）is in'],
    ['ASCII', `the timeout fix (${SO}) is in`, '(', ') is in'],
    ['square', `the timeout fix [${SO}] is in`, '[', '] is in'],
    ['inline code', `the timeout fix（\`${SO}\`）is in`, '（', '）is in'],
    ['emphasised', `the timeout fix（**${SO}**）is in`, '（', '）is in'],
  ])('alone in brackets (%s) is an icon: the name is not written again', async (_, text, open, close) => {
    const { container } = show(text);
    const [icon] = await chips();
    expect(icon.dataset.mode).toBe('icon');
    expect(icon.getAttribute('aria-label')).toBe('Swarm Out run: Fix the signer timeout');
    expect(body(container)).toBe(`the timeout fix${open === '（' ? '' : ' '}${open}send${close}`);   // the icon's ligature
  });

  it('is found next to a label, a colon, an arrow and a hash is found after its label', async () => {
    const { container } = show(`id=${SO}: ok, ${PL}->${RUN}! and commit:${SHA}.`);
    await chips(3);
    expect(body(container)).toBe('id=sendFix the signer timeout: ok, account_treeThree part cleanup->conversion_pathRetry a dropped upload! and commit:abc1234.');
    expect(screen.getByTestId('ref-commit').textContent).toBe(SHA);
    expect(asked()).toEqual([SO, PL, RUN]);
  });

  it('is not an icon when the brackets hold anything else', async () => {
    show(`two of them (${SO}, ${RUN})`);
    expect((await chips(2)).map((c) => c.dataset.mode)).toEqual(['chip', 'chip']);
  });

  it('shows the title, kind, state and the id in the tooltip, on hover and on keyboard focus', async () => {
    show(`I sent ${SO} now`);
    const [chip] = await chips();
    fireEvent.mouseEnter(chip);
    const tip = await screen.findByRole('tooltip');
    expect([...tip.children].map((c) => c.textContent)).toEqual(['Fix the signer timeout', 'Swarm Out run · Discarded', SO]);
    expect(chip.getAttribute('aria-describedby')).toBe(tip.id);
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('tooltip')).toBeNull();
    act(() => chip.focus());                       // a click's focus, or focus coming back
    expect(screen.queryByRole('tooltip')).toBeNull();
    act(() => chip.blur());
    tabTo(chip);
    expect(await screen.findByRole('tooltip')).toBeTruthy();
    act(() => chip.blur());
    expect(screen.queryByRole('tooltip')).toBeNull();
  });

  it('keeps the tooltip while the page scrolls under a visible id, and closes it with the id', async () => {
    show(`I sent ${SO} now`);
    const [chip] = await chips();
    let top = 100;
    const at = () => ({ top, bottom: top + 20, left: 50, right: 200, width: 150, height: 20 }) as DOMRect;
    chip.getBoundingClientRect = at;
    chip.getClientRects = () => [at()] as unknown as DOMRectList;
    tabTo(chip);
    const tip = await screen.findByRole('tooltip');
    expect(tip.style.top).toBe('126px');
    top = 60;
    fireEvent.scroll(document);
    expect(screen.getByRole('tooltip').style.top).toBe('86px');
    // pressing on the tooltip to select its id blurs the anchor: it stays until the pointer leaves
    fireEvent.mouseEnter(tip);
    act(() => chip.blur());
    expect(screen.getByRole('tooltip')).toBeTruthy();
    top = -40;
    fireEvent.scroll(document);
    expect(screen.queryByRole('tooltip')).toBeNull();
  });

  it('stands under its id at an app zoom, no higher than its share of the window; a zoom closes it', async () => {
    const back = atAppZoom(1.25);
    show(`I sent ${SO} now`);
    const [chip] = await chips();
    const at = () => ({ top: 100, bottom: 120, left: 50, right: 200, width: 150, height: 20 }) as DOMRect;
    chip.getBoundingClientRect = at;
    chip.getClientRects = () => [at()] as unknown as DOMRectList;
    tabTo(chip);
    const { left, top, maxHeight } = (await screen.findByRole('tooltip')).style;
    expect([left, top, parseFloat(maxHeight)]).toEqual(['40px', '102px', expect.closeTo((window.innerHeight / 1.25) * 0.4, 1)]);
    act(() => { window.dispatchEvent(new Event(APP_ZOOM_EVENT)); });
    expect(screen.queryByRole('tooltip')).toBeNull();
    back();
  });

  it('opens nothing for a pointer that only passes over it', async () => {
    show(`I sent ${SO} now, \`${SHA}\``);
    const [chip] = await chips();
    const commit = screen.getByTestId('ref-commit');
    for (const el of [chip, commit]) { fireEvent.mouseEnter(el); fireEvent.mouseLeave(el); }
    await settle();
    expect(screen.queryByRole('tooltip')).toBeNull();
    expect(asked()).toEqual([SO]);
  });

  it('is exactly as written when nobody knows it, or the lookup failed', async () => {
    const text = 'I sent so_ffffffffffff and `run_ffffffff` (pl_ffffffff)';
    const known = show(text);
    await settle();
    expect(asked()).toHaveLength(3);
    expect(body(known.container)).toBe('I sent so_ffffffffffff and run_ffffffff (pl_ffffffff)');
    expect(known.container.querySelector('code')?.textContent).toBe('run_ffffffff');
    expect(screen.queryByTestId('ref-name')).toBeNull();
    known.unmount();
    post.mockRejectedValue(new Error('down'));
    const failed = show(`I sent ${SO} now`);
    await settle();
    expect(body(failed.container)).toBe(`I sent ${SO} now`);
    expect(screen.queryByTestId('ref-name')).toBeNull();
  });

  it('is untouched, and never asked for, in fenced code, a link, a longer code span or a path', async () => {
    const { container } = show([
      '```', SO, '```', '', '```bash', `follow ${PL}`, '```', '', `[${SO}](https://example.com/${SO}) and https://example.com/${RUN}`, '',
      `run \`swarm_out follow ${SO}\` or see out/${SO}/log`,
    ].join('\n'));
    await settle();
    expect(post).not.toHaveBeenCalled();
    expect(container.querySelector('code')?.textContent?.trim()).toBe(SO);
    expect(container.querySelector('pre')?.textContent).toContain(`follow ${PL}`);
    expect(container.querySelector('a')?.textContent).toBe(SO);
    expect(container.textContent).toContain(`swarm_out follow ${SO} or see out/${SO}/log`);
  });

  it('is not looked up while it is still being written', async () => {
    const client = new QueryClient();
    const live = (text: string) => inApp(view(text, { isStreaming: true }), client);
    const { rerender, container } = render(live('I sent so_012345'));
    await settle();
    rerender(live(`I sent ${SO}`));
    await act(async () => { await new Promise((r) => setTimeout(r, 400)); });   // past the 200 ms render throttle
    expect(container.textContent).toContain(SO);
    expect(post).not.toHaveBeenCalled();
    // a code span or a link not closed yet may turn out to be a command or a link
    rerender(live(`I sent ${SO} with \`follow ${RUN} no`));
    await chips();
    expect(asked()).toEqual([SO]);
    // the end of the turn ends the wait
    rerender(inApp(view(`I sent ${SO} with ${RUN}`, { isStreaming: false }), client));
    await waitFor(() => expect(asked()).toEqual([SO, RUN]));
  });

  it('is looked up at the end of a text the agent has gone on from, while the turn still streams', async () => {
    const content = [{ type: 'text', text: `I sent ${SO}` }, { type: 'tool_use', id: 't1', name: 'Bash', input: {} }] as ContentBlock[];
    render(inApp(<AssistantMessageView message={{ ...message(''), content }} sessionId="s-one" isStreaming />));
    expect((await chips())[0].querySelector('bdi')?.textContent).toBe('Fix the signer timeout');
  });

  it('is not looked up while the text on the screen is behind the one received', async () => {
    const client = new QueryClient();
    const turn = (...content: unknown[]) => inApp(<AssistantMessageView message={{ ...message(''), content: content as ContentBlock[] }} sessionId="s-one" isStreaming />, client);
    const { rerender } = render(turn({ type: 'text', text: 'I sent' }));
    rerender(turn({ type: 'text', text: 'I sent tracker#4' }));
    await settle(250);
    // the rest of the id and the call after it come in one go: the throttle still shows `tracker#4`
    rerender(turn({ type: 'text', text: 'I sent tracker#42' }, { type: 'tool_use', id: 't1', name: 'Bash', input: {} }));
    expect((await chips())[0].querySelector('bdi')?.textContent).toBe('By its outside object');
    expect(asked()).toEqual(['tracker#42']);
  });

  it('is what Copy copies: the markdown with the ids', async () => {
    const text = `I sent **${SO}** (\`${RUN}\`), commit \`${SHA}\`.`;
    show(text);
    await chips(2);
    fireEvent.click(await screen.findByTitle(/copy/i));
    expect(copied).toHaveBeenCalledWith(text);
  });

  it('shows a title as text, never as markup', async () => {
    const title = '<img src=x onerror=alert(1)> **bold** [x](https://example.com)';
    post.mockResolvedValue({ data: { names: { [SO]: { kind: 'dispatch', title, dispatch_id: SO } } } });
    const { container } = show(`I sent ${SO} now`);
    const [chip] = await chips();
    expect(chip.querySelector('bdi')?.innerHTML).toBe(title.replace(/</g, '&lt;').replace(/>/g, '&gt;'));
    expect(container.querySelector('.markdown-content img, .markdown-content strong, .markdown-content a')).toBeNull();
  });

  it('asks for at most fifty in one request', async () => {
    show(Array.from({ length: 60 }, (_, i) => `so_${i.toString(16).padStart(12, '0')}`).join(' ') + ' end');
    await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    expect(post.mock.calls.map(([, b]) => (b as { ids: string[] }).ids.length)).toEqual([50, 10]);
  });
});

describe('the marking step', () => {
  it('never enters a code block, even one that is only an id', () => {
    const code = { type: 'element', tagName: 'code', properties: {}, children: [{ type: 'text', value: SO }] };
    const tree = (tagName: string) => ({ type: 'root', children: [{ type: 'element', tagName, properties: {}, children: [code] }] });
    const marked = (t: ReturnType<typeof tree>) => { rehypeRefNames()(t); return JSON.stringify(t).includes(REF_TAG); };
    expect(marked(tree('pre'))).toBe(false);
    expect(marked(tree('p'))).toBe(true);
  });

  it('stays quick on a text made to be slow, and marks a bounded number of ids', () => {
    const run = (value: string) => {
      const t = { type: 'root', children: [{ type: 'element', tagName: 'p', properties: {}, children: [{ type: 'text', value }] }] };
      const from = performance.now();
      rehypeRefNames({ live: true })(t);
      return { ms: performance.now() - from, marks: JSON.stringify(t).split(REF_TAG).length - 1 };
    };
    // quadratic, each of these took seconds
    for (const slow of ['.'.repeat(40_000) + 'a', '['.repeat(40_000) + ']x', '`'.repeat(40_000) + 'x', 'a:'.repeat(40_000)]) {
      expect(run(slow).ms).toBeLessThan(500);
    }
    expect(run(`${SO} `.repeat(1000) + 'end').marks).toBe(200);
  });
});

describe('a commit hash', () => {
  it('keeps its text and is asked for on the first hover only', async () => {
    const { container } = show(`Landed \`${SHA}\` and def5678 today`);
    await settle();
    expect(post).not.toHaveBeenCalled();
    const [known, unknown] = screen.getAllByTestId('ref-commit');
    expect(body(container)).toBe(`Landed ${SHA} and def5678 today`);
    fireEvent.mouseEnter(known);
    const tip = await screen.findByRole('tooltip');
    expect([...tip.children].map((c) => c.textContent)).toEqual(['fix: two parts', 'Commit · alpha', SHA]);
    expect(asked()).toEqual([SHA]);
    fireEvent.mouseLeave(known);
    fireEvent.mouseEnter(known);
    await settle();
    expect(asked()).toEqual([SHA]);
    fireEvent.mouseLeave(known);
    fireEvent.mouseEnter(unknown);
    await waitFor(() => expect(asked()).toEqual([SHA, 'def5678']));
    await settle();
    expect(screen.queryByRole('tooltip')).toBeNull();
    expect(body(container)).toBe(`Landed ${SHA} and def5678 today`);
  });

  it('is asked for again when the lookup failed', async () => {
    post.mockRejectedValueOnce(new Error('down'));
    show(`Landed ${SHA} today`);
    const commit = screen.getByTestId('ref-commit');
    fireEvent.mouseEnter(commit);
    await settle();
    expect(screen.queryByRole('tooltip')).toBeNull();
    fireEvent.mouseLeave(commit);
    await settle();
    fireEvent.mouseEnter(commit);
    expect((await screen.findByRole('tooltip')).textContent).toContain('fix: two parts');
    expect(asked()).toEqual([SHA, SHA]);
  });

  it('is asked for on keyboard focus too', async () => {
    show(`Landed ${SHA} today`);
    tabTo(screen.getByTestId('ref-commit'));
    expect((await screen.findByRole('tooltip')).textContent).toContain('fix: two parts');
  });

  it('in running text needs a digit and a letter; a number and a word are neither', () => {
    show('took 1234567 ms, a defaced facade, 2026 rows, `1234567`');
    expect(screen.getAllByTestId('ref-commit').map((e) => e.textContent)).toEqual(['1234567']);   // the code span
  });
});

describe('a click', () => {
  it("opens a dispatch's card, a plan this session answers for in its Canvas, a run in Pipelines", async () => {
    const events: [string, unknown][] = [];
    const on = (e: Event) => events.push([e.type, (e as CustomEvent).detail]);
    window.addEventListener(OPEN_CANVAS_RUNS_EVENT, on);
    window.addEventListener('swarm:show-pipeline', on);
    show(`${SO} and ${PL} and ${RUN} all`);
    const [so, pl, run] = await chips(3);
    fireEvent.click(so);
    expect((await screen.findByTestId('run-card')).dataset.id).toBe(SO);
    fireEvent.click(pl);
    fireEvent.click(run);
    expect(events).toEqual([[OPEN_CANVAS_RUNS_EVENT, { sessionId: 's-one' }], ['swarm:show-pipeline', { runId: RUN }]]);
    window.removeEventListener(OPEN_CANVAS_RUNS_EVENT, on);
    window.removeEventListener('swarm:show-pipeline', on);
  });

  it('keeps the card, and what was typed in it, when the turn ends', async () => {
    const client = new QueryClient();
    const tool = [{ type: 'tool_use', id: 't1', name: 'Bash', input: {} }, { type: 'tool_result', toolUseId: 't1', content: 'ok' }];
    const turn = (isStreaming: boolean) => inApp(<AssistantMessageView sessionId="s-one" isStreaming={isStreaming}
      message={{ ...message(''), content: [...tool, { type: 'text', text: `I sent ${SO}, now it runs` }] as ContentBlock[] }} />, client);
    const { rerender } = render(turn(true));
    const [chip] = await chips();
    fireEvent.click(chip);
    expect(chip.getAttribute('aria-busy')).toBe('true');
    const box = await screen.findByTestId('run-card');
    act(() => card.onShown());
    expect(chip.getAttribute('aria-busy')).toBeNull();
    fireEvent.change(box, { target: { value: 'a correction' } });
    rerender(turn(false));
    await waitFor(() => expect(screen.getByTestId('turn-result')).toBeTruthy());
    expect(chip.isConnected).toBe(false);          // the text moved to RESULT: the chip is another one
    expect(screen.getByTestId('run-card')).toBe(box);
    expect((box as HTMLInputElement).value).toBe('a correction');
  });

  it('in the tooltip is not a click on the text under it: the work of that text stays as it is', async () => {
    const work = (id: string) => [{ type: 'tool_use', id, name: 'Bash', input: {} }, { type: 'tool_result', toolUseId: id, content: 'ok' }];
    const content = [...work('t1'), { type: 'text', text: `I sent ${SO} now` }, ...work('t2')] as ContentBlock[];
    render(inApp(<AssistantMessageView message={{ ...message(''), content }} sessionId="s-one" isStreaming />));
    const [chip] = await chips();
    const text = chip.closest('[data-testid="phase-text"]') as HTMLElement;
    const before = text.dataset.open;
    expect(before).toBeDefined();
    fireEvent.mouseEnter(chip);
    fireEvent.click(await screen.findByRole('tooltip'));
    expect(text.dataset.open).toBe(before);
    fireEvent.click(text);
    expect(text.dataset.open).not.toBe(before);
  });

  it("goes to Swarm Out for a plan another session answers for", async () => {
    const showSwarmOut = vi.fn();
    setOverlayCtxBridge({ showSwarmOut } as unknown as Parameters<typeof setOverlayCtxBridge>[0]);
    show(`${PL} it is`, { sessionId: 's-two' });
    fireEvent.click((await chips())[0]);
    expect(showSwarmOut).toHaveBeenCalledTimes(1);
    setOverlayCtxBridge({} as unknown as Parameters<typeof setOverlayCtxBridge>[0]);
  });

  it('is not offered where there is nowhere to go: a run Pipelines does not list, a read-only preview', async () => {
    post.mockResolvedValue({ data: { names: { [RUN]: { ...NAMES[RUN], listed: false } } } });
    const old = show(`${RUN} it is`);
    expect((await chips())[0].tagName).toBe('SPAN');
    old.unmount();
    post.mockResolvedValue({ data: { names: NAMES } });
    show(`${SO} and ${PL} and ${RUN} all`, { readOnly: true });
    expect((await chips(3)).map((c) => [c.tagName, c.tabIndex])).toEqual([['SPAN', 0], ['SPAN', 0], ['SPAN', 0]]);
  });
});

describe('everywhere else', () => {
  it("a user's message and a file's markdown keep their ids and ask for nothing", async () => {
    const user: Message = { ...message(`look at ${SO} please`), role: 'user' };
    const { container } = render(inApp(<><UserMessageView message={user} /><MarkdownRenderer content={`file ${SO} and \`${SHA}\` end`} /></>));
    await settle();
    expect(post).not.toHaveBeenCalled();
    expect(container.textContent).toContain(`look at ${SO} please`);
    expect(container.textContent).toContain(`file ${SO} and ${SHA} end`);
    expect(container.querySelector('[data-testid^="ref-"]')).toBeNull();
  });
});
