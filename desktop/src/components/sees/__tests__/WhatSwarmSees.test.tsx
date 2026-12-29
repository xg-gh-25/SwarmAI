/**
 * "What Swarm sees in this chat": what the panel says in every case, the reader over it, and
 * that opening it only reads (each endpoint once, again after a turn).
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import i18n from '../../../i18n';
import type { PromptPart, RecallHit, RecallSnapshot, SecurityScanResult, SystemPromptMetadata } from '../../../types';
import { TSCCPopoverButton } from '../../../pages/chat/components/TSCCPopoverButton';
import { setOverlayCtxBridge } from '../../layout/overlayRegistry';
import { dayOf, factOf, sizeOf } from '../seesData';

const get = vi.hoisted(() => ({ meta: vi.fn(), recall: vi.fn(), scan: vi.fn(), chat: vi.fn(), copy: vi.fn() }));
vi.mock('../../../services/tscc', () => ({ getSystemPromptMetadata: get.meta, getRecallSnapshot: get.recall, getSecurityScan: get.scan }));
vi.mock('../../../services/chat', () => ({ chatService: { getSession: get.chat } }));
vi.mock('../../../utils/clipboard', () => ({ copyToClipboard: get.copy }));

const part = (id: string, group: PromptPart['group'], tokens: number, over: Partial<PromptPart> = {}): PromptPart =>
  ({ id, group, nameKey: id, file: null, tokens, text: `text of ${id}`, missing: false, facts: {}, ...over });
const PARTS = [
  part('soul', 'works', 6400, { file: 'SOUL.md', facts: { load: 'whole' }, text: '# Soul\n\nA rule, and another **Rule**.' }),
  part('agent', 'works', 31000, { file: 'AGENT.md', text: 'Working words.' }),
  part('tools', 'you', 160, { file: 'TOOLS.md', text: '## Deploy\n\n- region: us-west-2\n- key = AK***\n- ask' }),
  part('memory', 'learned', 830, { file: 'MEMORY.md', facts: { load: 'whole' } }),
  part('looked', 'chat', 550, { text: 'as the model reads it' }),
  part('brain', 'chat', 130, { facts: { brain: 'Atlas' } }),
  part('chats', 'chat', 30, { facts: { count: 2 } }),
];
/** With the files that are not given whole, and what is in every chat and is no file. */
const LISTED = [
  ...PARTS,
  part('evolution', 'learned', 8300, { file: 'EVOLUTION.md', facts: { load: 'rules', titles: 12, file_tokens: 91_400 } }),
  part('timeline', 'learned', 850, { file: 'TIMELINE.md', facts: { load: 'summaries', file_tokens: 179_200 } }),
  part('frame', 'works', 1400),
];
const total = (parts: PromptPart[]) => parts.reduce((n, p) => n + p.tokens, 0);
const meta = (over: Partial<SystemPromptMetadata> = {}, parts = PARTS): SystemPromptMetadata =>
  ({ parts, totalTokens: total(parts), window: 1_000_000, degraded: '', projectAgent: null, ...over });
const hit = (over: Partial<RecallHit>): RecallHit => ({ kind: 'doc', title: '', folder: '', date: '', text: '', path: '', sessionId: '', ...over });
const HITS = [
  hit({ title: 'Export design', folder: 'Designs', date: '2025-04-28', path: 'Knowledge/Designs/e.md',
    text: 'See [the page](https://example.com/x) and ![a chart](https://example.com/p.png).\n\n<img src=x onerror="alert(1)"> and <b>bold</b>' }),
  hit({ kind: 'chat', title: 'Where did the export button go?', sessionId: 's-old', text: 'Under the **file tree**.' }),
];
const recall = (over: Partial<RecallSnapshot> = {}): RecallSnapshot => ({ ran: true, keywords: ['export', 'button'], hits: HITS, ...over });
const scan = (over: Partial<SecurityScanResult> = {}): SecurityScanResult => ({ scanned: true, secrets: [], secretCount: 0, emails: [], ...over });
const KEY = scan({ secrets: [{ part: 'tools', line: 4, value: 'AK***' }], secretCount: 1, emails: ['jo***@example.com'] });

const said = (id: string) => screen.getByTestId(id).textContent;
/** What a row of the file list says, column by column. */
const row = (id: string) => Array.from(screen.getByTestId(`sees-part-${id}`).querySelectorAll('code, .sw-name > span, .sw-load, em')).map((e) => e.textContent).filter(Boolean);
const mark = () => Array.from(document.querySelectorAll('mark')).map((m) => m.textContent);
async function open(props: Partial<Parameters<typeof TSCCPopoverButton>[0]> = {}) {
  const view = render(<TSCCPopoverButton sessionId="s1" metadata={null} ringPct={12} {...props} />);
  fireEvent.click(screen.getByRole('button', { name: 'What Swarm sees in this chat' }));
  await act(async () => {});
  return view;
}
const escape = () => fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });

const rect = Element.prototype.getBoundingClientRect;
beforeEach(() => {
  Object.values(get).forEach((f) => f.mockReset());
  get.meta.mockResolvedValue(meta());
  get.recall.mockResolvedValue(recall());
  get.scan.mockResolvedValue(scan());
  get.copy.mockResolvedValue(true);
  vi.stubGlobal('innerWidth', 1440);
  vi.stubGlobal('innerHeight', 900);
  Element.prototype.getBoundingClientRect = () => ({ x: 1080, y: 815, left: 1080, top: 815, right: 1108, bottom: 843, width: 28, height: 28, toJSON: () => ({}) });
});
afterEach(async () => {
  Element.prototype.getBoundingClientRect = rect;
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

describe('the panel', () => {
  it('says how much, what was looked up, what only this chat has and what every chat has', async () => {
    await open();
    expect(said('sees-verdict')).toBe('39Ktokens before your first word, 4% of what the model can read at once. Nothing was cut. The 12% beside the message box also counts the conversation and its tools.');
    expect(within(screen.getByTestId('sees-bar')).getAllByRole('button').map((b) => b.textContent!.replace('expand_more', '')))
      .toEqual(['This chat710', 'How Swarm works37K', 'You160', 'What it learned830']);
    expect(said('sees-safety')).toContain('No passwords or keys in it.');
    expect(said('sees-looked')).toContain('Searched for export, button');
    expect(screen.getAllByTestId('sees-hit').map((h) => h.textContent)).toEqual([
      expect.stringContaining('Export designLibrary · design · 28 Apr 2025'), expect.stringContaining('Where did the export button go?Past chat')]);
    expect(said('sees-part-brain')).toContain('Atlas BrainWhat it is, how work is done in it · 130');
    expect(said('sees-part-chats')).toContain('Your other chats2 open · 30');
    expect(screen.queryByTestId('sees-part-looked')).toBeNull();      // it has its own card
    expect(row('soul')).toEqual(['SOUL.md', 'Judgment and character', 'Whole', '6.4K']);
    for (const none of ['sees-missing', 'sees-key', 'sees-none', 'sees-failed']) expect(screen.queryByTestId(none)).toBeNull();
    expect(screen.getByTestId('sees-looked')).toHaveClass('lk-focus');
  });

  it('lists every context file with how it is loaded and its size; the total is the rows', async () => {
    get.meta.mockResolvedValue(meta({}, LISTED));
    await open();
    expect(row('evolution')).toEqual(['EVOLUTION.md', 'Corrections', 'Rules only: mistakes made more than once whole, the 12 newest others as titles', '8.3K of 91K']);
    expect(row('memory')).toEqual(['MEMORY.md', 'Memory', 'Whole', '830']);
    expect(row('timeline')).toEqual(['TIMELINE.md', 'Key events', 'Month summaries only', '850 of 179K']);
    expect(said('sees-files-total')).toBe('6 files, 47.5K tokens in every chat');
    // each group's files under its name, and the one that is no file outside the list and its count
    const under = (g: string) => Array.from(screen.getByTestId(`sees-group-${g}`).querySelectorAll('code')).map((c) => c.textContent);
    expect([under('works'), under('you'), under('learned')]).toEqual([['SOUL.md', 'AGENT.md'], ['TOOLS.md'], ['MEMORY.md', 'EVOLUTION.md', 'TIMELINE.md']]);
    expect(within(screen.getByTestId('sees-files')).queryByTestId('sees-part-frame')).toBeNull();
    fireEvent.click(screen.getByTestId('sees-part-frame'));
    expect(said('sees-text')).toBe('text of frame');
    escape();
    fireEvent.click(screen.getByRole('button', { name: 'TIMELINE.md, Key events, Month summaries only, 850 of 179K tokens' }));
    expect(said('sees-text')).toBe('text of timeline');
  });

  it('the total is what a person gets who adds the rows up', async () => {
    const parts = ['soul', 'agent', 'swarmai', 'self'].map((id) => part(id, 'works', 1040, { file: `${id.toUpperCase()}.md`, facts: { load: 'whole' } }));
    get.meta.mockResolvedValue(meta({}, [...parts, part('memory', 'learned', 358, { file: 'MEMORY.md', facts: { load: 'whole' } })]));
    await open();
    expect(row('soul')[3]).toBe('1.0K');
    expect(said('sees-files-total')).toBe('5 files, 4.4K tokens in every chat');      // 4 x 1.0K and 358, not 4,518
  });

  it('few corrections: as many titles as there are, and no size of the file that is less than what went in', async () => {
    const evolution = (titles: number) => part('evolution', 'learned', 81, { file: 'EVOLUTION.md', facts: { load: 'rules', titles, file_tokens: 70 } });
    get.meta.mockResolvedValue(meta({}, [evolution(3)]));
    const { unmount } = await open();
    expect(row('evolution').slice(2)).toEqual(['Rules only: mistakes made more than once whole, the 3 newest others as titles', '81']);
    unmount();
    get.meta.mockResolvedValue(meta({}, [evolution(0)]));
    await open();
    expect(row('evolution')[2]).toBe('Rules only: mistakes made more than once whole');
  });

  it('the reader says the same size, and that it is not the whole file', async () => {
    get.meta.mockResolvedValue(meta({}, LISTED));
    await open();
    fireEvent.click(screen.getByTestId('sees-part-timeline'));
    expect(document.querySelector('.sw-about')).toHaveTextContent('TIMELINE.md · 850 of 179K tokensMonth summaries only');
    fireEvent.click(screen.getByTestId('sees-read-soul'));
    expect(document.querySelector('.sw-about')!.textContent).toBe('SOUL.md · 6.4K tokens');
  });

  it('a Hive that does not say how a file is loaded, or says it in a new way: the row without it', async () => {
    get.meta.mockResolvedValue(meta({}, [part('evolution', 'learned', 8300, { file: 'EVOLUTION.md' }), part('memory', 'learned', 830, { file: 'MEMORY.md', facts: { load: 'later' } })]));
    await open();
    expect(row('evolution')).toEqual(['EVOLUTION.md', 'Corrections', '8.3K']);
    expect(row('memory')).toEqual(['MEMORY.md', 'Memory', '830']);
    expect(document.querySelector('.sw-cols')).not.toHaveTextContent('How it is loaded');      // a name over nothing
    fireEvent.click(screen.getByTestId('sees-how'));
    expect(document.querySelector('.sw-how')!.textContent).not.toContain('only the rules');
  });

  it('nothing found, and nothing looked up yet, are two things', async () => {
    get.recall.mockResolvedValue(recall({ hits: [] }));
    const { unmount } = await open();
    expect(said('sees-looked')).toMatch(/Nothing found for your message.*export, button.*told to search again/);
    unmount();
    get.recall.mockResolvedValue(recall({ ran: false, keywords: [], hits: [] }));
    await open();
    expect(said('sees-looked')).toContain('Nothing looked up yet');
    expect(said('sees-looked')).not.toContain('Searched for');
  });

  it('a core file that did not go in: named first, its row kept, and the chat can be restarted', async () => {
    const parts = [part('soul', 'works', 0, { file: 'SOUL.md', missing: true, text: '' }), ...PARTS.slice(1)];
    get.meta.mockResolvedValue(meta({ degraded: 'missing: SOUL.md' }, parts));
    const onRestart = vi.fn();
    const { rerender } = await open({ onRestart });
    expect(said('sees-missing')).toContain('Judgment and character did not go in');
    expect(said('sees-missing')).toContain('without its SOUL file. Restarting');
    expect(row('soul')).toEqual(['SOUL.md', 'Judgment and character', 'did not go in']);
    expect(screen.getByTestId('sees-part-soul')).toHaveAttribute('data-missing');
    expect(said('sees-files-total')).toBe('3 files, 32.0K tokens in every chat');
    expect(document.querySelector('.sw-files-head')).toHaveTextContent('1 did not go in');
    expect(said('sees-verdict')).not.toContain('Nothing was cut');
    expect(screen.getByTestId('sees-looked')).not.toHaveClass('lk-focus');      // one tinted card
    rerender(<TSCCPopoverButton sessionId="s1" metadata={null} onRestart={onRestart} busy />);
    expect(screen.getByTestId('sees-restart')).toBeDisabled();
    expect(said('sees-missing')).toContain('Swarm is answering.');
    rerender(<TSCCPopoverButton sessionId="s1" metadata={null} onRestart={onRestart} restartOff />);
    expect(screen.getByTestId('sees-restart')).toBeDisabled();
    expect(said('sees-missing')).not.toContain('Swarm is answering.');       // no connection, say
    rerender(<TSCCPopoverButton sessionId="s1" metadata={null} onRestart={onRestart} />);
    fireEvent.click(screen.getByTestId('sees-restart'));
    expect(onRestart).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId('sees-panel')).toBeNull();
  });

  it('a key: what it begins with and where it is, then the reader at its line', async () => {
    get.scan.mockResolvedValue(KEY);
    await open();
    expect(said('sees-safety')).toContain('1 key, 1 email address (jo***@example.com)');
    expect(said('sees-key')).toContain('It begins with AK*** and stands in Your tools. It goes to the model with every message of every chat.');
    fireEvent.click(within(screen.getByTestId('sees-key')).getByRole('button', { name: /Show me where/ }));
    expect(screen.getByTestId('sees-read-tools')).toHaveAttribute('aria-current', 'true');
    expect(said('sees-key-line')).toBe('The key is in this line: - key = AK***');
    expect(document.querySelector('.sw-line')).toHaveTextContent('key = AK***');
    expect(document.querySelectorAll('.sw-line')).toHaveLength(1);
  });

  it('a model that reads little: the number warns, and says what happens', async () => {
    get.meta.mockResolvedValue(meta({ window: 80_000 }));
    await open();
    expect(screen.getByTestId('sees-verdict')).toHaveAttribute('data-much');
    expect(said('sees-verdict')).toContain('49% of what this model can read at once. Nothing is cut, but a long conversation will be summed up sooner.');
  });

  it('nothing yet, and a read that failed, which can be tried again', async () => {
    get.meta.mockResolvedValue(meta({ totalTokens: 0 }, []));
    const { unmount } = await open();
    expect(said('sees-none')).toContain('Your next message puts it together');
    expect(screen.queryByRole('button', { name: /Read it all/ })).toBeNull();
    unmount();
    get.meta.mockRejectedValueOnce(new Error('off')).mockResolvedValue(meta());
    await open({ metadata: meta() });
    expect(said('sees-failed')).toContain('This could not be read');
    expect(screen.queryByRole('button', { name: /Read it all/ })).toBeNull();      // it would read "Reading…" for ever
    fireEvent.click(within(screen.getByTestId('sees-failed')).getByRole('button'));
    expect(await screen.findByTestId('sees-verdict')).toBeInTheDocument();
  });

  it('a Hive with an older SwarmAI gives a total and no parts: that is not "nothing yet"', async () => {
    get.meta.mockResolvedValue(meta({ totalTokens: 41_000 }, []));
    await open();
    expect(screen.getByTestId('sees-failed')).toBeInTheDocument();
  });

  it('what could not be looked up or scanned is said, and the rest is there', async () => {
    get.recall.mockRejectedValue(new Error('x'));
    get.scan.mockRejectedValue(new Error('x'));
    await open();
    expect(said('sees-safety')).toContain('Could not look for passwords and keys.');
    expect(said('sees-looked')).toContain('What was looked up could not be read.');
    fireEvent.click(within(screen.getByTestId('sees-looked')).getByRole('button', { name: /Read it/ }));
    expect(said('sees-text')).toBe('as the model reads it');
    escape();
    get.scan.mockResolvedValue(scan());
    fireEvent.click(within(screen.getByTestId('sees-safety')).getByRole('button', { name: /Try again/ }));
    await waitFor(() => expect(said('sees-safety')).toContain('No passwords or keys in it.'));
  });

  it('a press on the bar lights the group it leads to, in view already or not', async () => {
    await open();
    fireEvent.click(screen.getByTestId('sees-bar-you'));
    expect(screen.getByTestId('sees-group-you')).toHaveAttribute('data-told');
    expect(screen.getByTestId('sees-group-you')).toHaveFocus();
    expect(screen.getByTestId('sees-group-works')).not.toHaveAttribute('data-told');
  });

  it('a ring that is behind is not said to count more', async () => {
    await open({ ringPct: 0 });
    expect(said('sees-verdict')).toMatch(/Nothing was cut\.$/);
  });

  it('says how it is put together, with the files that went in', async () => {
    const parts = [part('soul', 'works', 0, { file: 'SOUL.md', missing: true, text: '' }), ...PARTS.slice(1), part('evolution', 'learned', 9, { file: 'EVOLUTION.md', facts: { load: 'rules' } })];
    get.meta.mockResolvedValue(meta({}, parts));
    await open();
    fireEvent.click(screen.getByTestId('sees-how'));
    const first = document.querySelector('.sw-how li')!.textContent;
    expect(first).toContain('4 files, always in the same order. Of Corrections only the rules go in');
    expect(first).not.toContain('Key events');
  });

  it('reads each thing once per opening, and once more when a turn ended', async () => {
    const { rerender } = await open();
    fireEvent.click(screen.getAllByTestId('sees-hit')[0]);
    escape();
    for (const f of [get.meta, get.recall, get.scan]) expect(f).toHaveBeenCalledTimes(1);
    get.meta.mockResolvedValue(meta({ window: 80_000 }));
    rerender(<TSCCPopoverButton sessionId="s1" metadata={meta()} ringPct={12} />);
    await waitFor(() => expect(said('sees-verdict')).toContain('49%'));
    for (const f of [get.meta, get.recall, get.scan]) expect(f).toHaveBeenCalledTimes(2);
  });

  it('is written in Chinese too, with no space after a full stop', async () => {
    await i18n.changeLanguage('zh');
    render(<TSCCPopoverButton sessionId="s1" metadata={null} ringPct={12} />);
    fireEvent.click(screen.getByRole('button', { expanded: false }));
    await act(async () => {});
    expect(said('sees-verdict')).toContain('4%。没有删减。输入框旁的 12% 还包括对话和工具。');
    expect(said('sees-part-brain')).toContain('Atlas Brain');
    expect(document.body.textContent).not.toMatch(/ui\.WhatSwarmSees/);
  });

  it('lists the files in Chinese too', async () => {
    await i18n.changeLanguage('zh');
    get.meta.mockResolvedValue(meta({}, LISTED));
    render(<TSCCPopoverButton sessionId="s1" metadata={null} />);
    fireEvent.click(screen.getByRole('button', { expanded: false }));
    await act(async () => {});
    expect(row('evolution')).toEqual(['EVOLUTION.md', '纠正', '只带规则：反复犯的错给全文，其余给最近 12 条标题', '8.3K / 全文 91K']);
    expect(row('timeline')).toEqual(['TIMELINE.md', '大事记', '只带月度摘要', '850 / 全文 179K']);
    expect(said('sees-files-total')).toBe('6 个文件，每个对话 47.5K token');
    expect(document.body.textContent).not.toMatch(/ui\.WhatSwarmSees/);
  });
});

describe('the reader', () => {
  it('opens at the hit that was pressed, titled as in the panel; its text does nothing', async () => {
    await open();
    fireEvent.click(screen.getAllByTestId('sees-hit')[1]);
    const on = document.querySelectorAll('.sw-hit[data-on]');
    expect(on).toHaveLength(1);
    expect(on[0]).toHaveTextContent('Where did the export button go?');
    const text = screen.getByTestId('sees-text');
    expect(text.querySelector('a, img, b')).toBeNull();
    expect(text).toHaveTextContent('the page (https://example.com/x) and a chart.');
    expect(text).toHaveTextContent('<img src=x onerror="alert(1)"> and <b>bold</b>');
  });

  it('opens the chat, or the file, that a hit is from', async () => {
    const resumeSession = vi.fn(() => true);
    setOverlayCtxBridge({ resumeSession } as never);
    get.chat.mockResolvedValue({ id: 's-old' });
    const files: unknown[] = [];
    const heard = (e: Event) => files.push((e as CustomEvent).detail);
    document.addEventListener('swarm:open-file', heard);
    await open();
    fireEvent.click(screen.getAllByTestId('sees-hit')[1]);
    fireEvent.click(screen.getByRole('button', { name: /Open the chat/ }));
    await waitFor(() => expect(resumeSession).toHaveBeenCalledWith({ id: 's-old' }));
    expect(screen.queryByTestId('sees-panel')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'What Swarm sees in this chat' }));
    await act(async () => {});
    fireEvent.click(screen.getAllByTestId('sees-hit')[0]);
    fireEvent.click(screen.getByRole('button', { name: /Open the file/ }));
    expect(files).toEqual([{ path: 'Knowledge/Designs/e.md' }]);
    document.removeEventListener('swarm:open-file', heard);
  });

  it('finds a word in every part: counts, dims the parts without it, goes to the first that has it', async () => {
    await open();
    fireEvent.click(screen.getByTestId('sees-part-agent'));
    fireEvent.change(screen.getByTestId('sees-find'), { target: { value: 'RULE' } });
    await waitFor(() => expect(screen.getByTestId('sees-read-soul')).toHaveAttribute('aria-current', 'true'));
    expect(screen.getByTestId('sees-read-soul')).toHaveTextContent(/2$/);
    expect(mark()).toEqual(['rule', 'Rule']);
    expect(screen.getByTestId('sees-read-agent')).toHaveAttribute('data-without');
    fireEvent.change(screen.getByTestId('sees-find'), { target: { value: 'export' } });      // only in what was looked up
    await waitFor(() => expect(screen.getByTestId('sees-read-looked')).toHaveAttribute('aria-current', 'true'));
    expect(mark()).toEqual(['Export', 'export']);
    fireEvent.change(screen.getByTestId('sees-find'), { target: { value: 'no such words' } });
    expect(await screen.findAllByText('Not in any part')).not.toHaveLength(0);
  });

  it('finds the words as they are read, over bold words and line breaks', async () => {
    get.meta.mockResolvedValue(meta({}, [part('soul', 'works', 9, { file: 'SOUL.md', text: 'Under the **file tree** and\nthe button.\n\n- one **x**\n- two' }), part('agent', 'works', 5)]));
    await open();
    fireEvent.click(screen.getByTestId('sees-part-soul'));
    const find = (value: string) => fireEvent.change(screen.getByTestId('sees-find'), { target: { value } });
    find('the file tree and the');
    await waitFor(() => expect(mark().join('')).toBe('the file tree and\nthe'));
    expect(screen.getByTestId('sees-read-soul')).toHaveTextContent(/1$/);      // three marks, one place
    find('**file');
    await waitFor(() => expect(screen.getAllByText('Not in any part')).not.toHaveLength(0));
    find('x two');                                                              // two list items are two texts
    await waitFor(() => expect(mark()).toEqual([]));
  });

  it('Enter goes to the next place, from part to part, and Shift+Enter back', async () => {
    get.meta.mockResolvedValue(meta({}, [part('soul', 'works', 9, { file: 'SOUL.md', text: 'rule one, rule two' }), part('agent', 'works', 5, { file: 'AGENT.md', text: 'the last rule' })]));
    await open();
    fireEvent.click(screen.getByTestId('sees-part-soul'));
    const find = screen.getByTestId('sees-find');
    fireEvent.change(find, { target: { value: 'rule' } });
    await waitFor(() => expect(mark()).toHaveLength(2));
    const at = () => [screen.getByTestId('sees-text').getAttribute('aria-label'), Array.from(document.querySelectorAll('mark')).findIndex((m) => m.hasAttribute('data-here'))];
    const enter = (shiftKey = false) => fireEvent.keyDown(find, { key: 'Enter', shiftKey });
    const seen = [at()];
    for (const back of [false, false, false, true, true]) { enter(back); seen.push(at()); }
    expect(seen).toEqual([['Judgment and character', 0], ['Judgment and character', 1], ['Working rules', 0],
      ['Judgment and character', 0], ['Working rules', 0], ['Judgment and character', 1]]);
  });

  it('copies nothing while the texts are not there yet', async () => {
    get.meta.mockReturnValue(new Promise(() => {}));
    await open({ metadata: meta({}, PARTS.map((p) => ({ ...p, text: '' }))) });
    fireEvent.click(screen.getByTestId('sees-part-agent'));
    expect(screen.getByRole('button', { name: /Copy$/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Copy all of it/ })).toBeDisabled();
  });

  it('copies the part, or all of it', async () => {
    await open();
    fireEvent.click(screen.getByTestId('sees-part-agent'));
    fireEvent.click(screen.getByRole('button', { name: /Copy$/ }));
    expect(get.copy).toHaveBeenLastCalledWith('Working words.');
    fireEvent.click(screen.getByRole('button', { name: /Copy all of it/ }));
    expect(get.copy.mock.lastCall![0]).toMatch(/^# Soul[^]*Working words\.[^]*as the model reads it[^]*text of chats$/);
    expect(await screen.findAllByText('Copied')).toHaveLength(2);
  });

  it('Escape closes the reader, then the panel, and the button has the focus again', async () => {
    await open();
    fireEvent.click(screen.getByTestId('sees-part-soul'));
    escape();
    expect(screen.queryByTestId('sees-reader')).toBeNull();
    expect(screen.getByTestId('sees-panel')).toBeInTheDocument();
    escape();
    expect(screen.queryByTestId('sees-panel')).toBeNull();
    expect(screen.getByRole('button', { name: 'What Swarm sees in this chat' })).toHaveFocus();
  });

  it('a press in the reader does not close the panel under it; one elsewhere does', async () => {
    await open();
    fireEvent.click(screen.getByTestId('sees-part-soul'));
    fireEvent.mouseDown(screen.getByTestId('sees-text'));
    expect(screen.getByTestId('sees-panel')).toBeInTheDocument();
    escape();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByTestId('sees-panel')).toBeNull();
  });
});

describe('small words', () => {
  it('sizes, days and facts', () => {
    expect([7, 480, 994, 995, 7060, 9950, 38_400].map(sizeOf)).toEqual(['7', '480', '990', '1.0K', '7.1K', '10K', '38K']);
    const now = new Date(2026, 5, 1);
    expect([dayOf('2026-08-08', 'en', now), dayOf('2025-08-08', 'en', now), dayOf('2026-08-08', 'zh', now), dayOf('', 'en'), dayOf('soon', 'en')])
      .toEqual(['8 Aug', '8 Aug 2025', '8月8日', '', '']);
    const fact = (nameKey: string, facts: PromptPart['facts']) => factOf(part(nameKey, 'chat', 1, { facts }), i18n.t);
    expect([fact('ui', { canvas: 'open' }), fact('ui', { canvas: 'folded' }), fact('ui', { canvas: 'closed' })]).toEqual(['Canvas open', 'Canvas folded', 'Canvas closed']);
    expect([fact('runs', { count: 3, running: 1 }), fact('runs', { count: 3, running: 0 }), fact('days', { count: 1 }), fact('days', {})]).toEqual(['1 running', '3 runs', '1 chat', '']);
  });
});
