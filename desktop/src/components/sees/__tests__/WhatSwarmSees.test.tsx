/**
 * "What Swarm sees in this chat": what the narrow list says in every case, what a press on a row
 * asks the Canvas for, and that opening it only reads (each endpoint once, again after a turn).
 * What the Canvas then shows is ReadInCanvas.test.tsx.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import i18n from '../../../i18n';
import { setRemote } from '../../../services/remoteSession';
import { TSCCPopoverButton } from '../../../pages/chat/components/TSCCPopoverButton';
import { dayOf, refOf, sizeOf } from '../seesData';
import { hit, HITS, KEY, meta, part, PARTS, recall, scan, withPart } from './fixtures';

const get = vi.hoisted(() => ({ meta: vi.fn(), recall: vi.fn(), scan: vi.fn(), copy: vi.fn() }));
vi.mock('../../../services/tscc', () => ({ getSystemPromptMetadata: get.meta, getRecallSnapshot: get.recall, getSecurityScan: get.scan }));
vi.mock('../../../utils/clipboard', () => ({ copyToClipboard: get.copy }));

const said = (id: string) => screen.getByTestId(id).textContent;
/** What a row says, from left to right. */
const row = (id: string) => Array.from(screen.getByTestId(`sees-part-${id}`).children).map((e) => e.textContent).filter(Boolean);
const under = (g: string) => Array.from(screen.getByTestId(`sees-group-${g}`).querySelectorAll('.sw-row')).map((r) => (r.querySelector('code') ?? r.querySelector('span:not(.material-symbols-outlined)'))!.textContent);
const press = (id: string) => fireEvent.click(screen.getByTestId(id));
const find = (value: string) => fireEvent.change(screen.getByTestId('sees-find'), { target: { value } });
async function open(props: Partial<Parameters<typeof TSCCPopoverButton>[0]> = {}) {
  const view = render(<TSCCPopoverButton sessionId="s1" metadata={null} {...props} />);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  await act(async () => {});
  return view;
}

let asked: Record<string, unknown>[] = [];
const heard = (e: Event) => asked.push((e as CustomEvent).detail);
const rect = Element.prototype.getBoundingClientRect;
beforeEach(() => {
  Object.values(get).forEach((f) => f.mockReset());
  get.meta.mockResolvedValue(meta());
  get.recall.mockResolvedValue(recall());
  get.scan.mockResolvedValue(scan());
  get.copy.mockResolvedValue(true);
  asked = [];
  document.addEventListener('swarm:open-file', heard);
  vi.stubGlobal('innerWidth', 1440);
  vi.stubGlobal('innerHeight', 900);
  Element.prototype.getBoundingClientRect = () => ({ x: 1080, y: 815, left: 1080, top: 815, right: 1108, bottom: 843, width: 28, height: 28, toJSON: () => ({}) });
});
afterEach(async () => {
  document.removeEventListener('swarm:open-file', heard);
  Element.prototype.getBoundingClientRect = rect;
  setRemote(null);
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

describe('the list', () => {
  it('says how much, and names everything by group: files by their file name, how they are loaded and their size', async () => {
    await open();
    expect(said('sees-verdict')).toBe('49Ktokens before your first word, 5% of what the model can read at once. Nothing was cut. No passwords or keys in it.');
    expect(['works', 'you', 'learned', 'chat'].map(under)).toEqual([
      ['SOUL.md', 'AGENT.md', 'Safety and basics'], ['TOOLS.md'], ['EVOLUTION.md', 'MEMORY.md', 'TIMELINE.md'],
      ['Looked up for your message', 'Export design', 'Where did the export button go?', 'Atlas Brain']]);
    expect(Array.from(document.querySelectorAll('.sw-list h4')).map((h) => h.textContent)).toEqual(['How Swarm works38K', 'You160', 'What it learned10K', 'Only in this chat680']);
    expect(row('soul')).toEqual(['SOUL.md', 'Judgment and character', 'Whole', '6.4K']);
    expect(row('evolution')).toEqual(['EVOLUTION.md', 'Corrections', 'Rules only', '8.3K of 91K']);
    expect(row('timeline')).toEqual(['TIMELINE.md', 'Key events', 'Month summaries', '850 of 179K']);
    expect(row('frame')).toEqual(['Safety and basics', '594']);
    expect(screen.getByRole('button', { name: 'TIMELINE.md, Key events, Month summaries, 850 of 179K tokens' })).toBeInTheDocument();
    for (const none of ['sees-missing', 'sees-key', 'sees-none', 'sees-failed']) expect(screen.queryByTestId(none)).toBeNull();
  });

  it('a file that only its shared parts go in of, one that grew to no more than what went in, and one an older Hive says nothing of', async () => {
    get.meta.mockResolvedValue(meta({}, [
      part('steering', 'you', 90, { file: 'STEERING.md', facts: { load: 'shared', file_tokens: 900 } }),
      part('evolution', 'learned', 81, { file: 'EVOLUTION.md', facts: { load: 'rules', titles: 0, file_tokens: 70 } }),
      part('memory', 'learned', 830, { file: 'MEMORY.md' })]));
    await open();
    expect(row('steering')).toEqual(['STEERING.md', 'Your rules', 'Shared parts only', '90 of 900']);
    expect(row('evolution')).toEqual(['EVOLUTION.md', 'Corrections', 'Rules only', '81']);
    expect(row('memory')).toEqual(['MEMORY.md', 'Memory', '830']);
    press('sees-how');
    expect(said('sees-how-steps')).toContain('3 files, always in the same order. Of Corrections only the rules go in');
  });

  it('nothing found, nothing looked up yet, and what could not be read are three things', async () => {
    get.recall.mockResolvedValue(recall({ hits: [] }));
    const { unmount } = await open();
    expect(row('looked')).toEqual(['Looked up for your message', 'Nothing found', '550']);
    unmount();
    await act(async () => {});
    get.meta.mockResolvedValue(meta({}, PARTS.filter((p) => p.id !== 'looked')));
    get.recall.mockResolvedValue(recall({ ran: false, keywords: [], hits: [] }));
    const again = await open();
    expect(said('sees-not-looked')).toBe('Nothing looked up yet');
    expect(screen.queryByTestId('sees-part-looked')).toBeNull();
    again.unmount();
    await act(async () => {});
    get.meta.mockResolvedValue(meta());
    get.recall.mockRejectedValue(new Error('x'));
    await open();
    expect(said('sees-not-looked')).toBe('What was looked up could not be read.');
    press('sees-part-looked');           // its text as it was given can be read all the same
    expect(asked).toEqual([expect.objectContaining({ name: 'Looked up for your message', sees: { sessionId: 's1', part: 'looked', given: true } })]);
  });

  it('a core file that did not go in: said first, its row kept and not to be pressed, and the chat can be restarted', async () => {
    get.meta.mockResolvedValue(meta({ degraded: 'missing: SOUL.md' }, withPart('soul', { missing: true, text: '', tokens: 0 })));
    const onRestart = vi.fn();
    const { rerender } = await open({ onRestart });
    expect(said('sees-missing')).toContain('SOUL.md did not go inSwarm answers in this chat without it. Restarting the chat puts it in');
    expect(row('soul')).toEqual(['SOUL.md', 'did not go in']);
    expect(screen.getByTestId('sees-part-soul').tagName).toBe('DIV');
    expect(said('sees-verdict')).not.toContain('Nothing was cut');
    rerender(<TSCCPopoverButton sessionId="s1" metadata={null} onRestart={onRestart} busy />);
    expect(screen.getByTestId('sees-restart')).toBeDisabled();
    expect(said('sees-missing')).toContain('Swarm is answering.');
    rerender(<TSCCPopoverButton sessionId="s1" metadata={null} onRestart={onRestart} restartOff />);
    expect(screen.getByTestId('sees-restart')).toBeDisabled();
    rerender(<TSCCPopoverButton sessionId="s1" metadata={null} onRestart={onRestart} />);
    press('sees-restart');
    expect(onRestart).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId('sees-panel')).toBeNull();
  });

  it('a key: what it begins with and which file it is in; "Show me where" asks for the given text at its line', async () => {
    get.scan.mockResolvedValue(KEY);
    await open();
    expect(said('sees-key')).toContain('A key is in what Swarm is givenIt begins with AK*** and stands in TOOLS.md. It goes to the model with every message of every chat.');
    expect(said('sees-verdict')).not.toContain('No passwords');
    press('sees-key-where');
    press('sees-part-tools');           // the row too: the file itself would show the key
    expect(asked.map((d) => d.sees)).toEqual([{ sessionId: 's1', part: 'tools', given: true, line: 4 }, { sessionId: 's1', part: 'tools', given: true }]);
    expect(asked.every((d) => d.path === undefined)).toBe(true);
  });

  it('a model that reads little: the number warns, and says what happens', async () => {
    get.meta.mockResolvedValue(meta({ window: 80_000 }));
    await open();
    expect(screen.getByTestId('sees-verdict')).toHaveAttribute('data-much');
    expect(said('sees-verdict')).toContain('61% of what this model can read at once. Nothing is cut, but a long conversation will be summed up sooner.');
  });

  it('nothing yet, and a read that failed, which can be tried again', async () => {
    get.meta.mockResolvedValue(meta({ totalTokens: 0 }, []));
    const { unmount } = await open();
    expect(said('sees-none')).toContain('Your next message puts it together');
    expect(screen.queryByTestId('sees-find')).toBeNull();
    unmount();
    await act(async () => {});
    get.meta.mockRejectedValueOnce(new Error('off')).mockResolvedValue(meta());
    await open({ metadata: meta() });
    expect(said('sees-failed')).toContain('This could not be read');
    fireEvent.click(within(screen.getByTestId('sees-failed')).getByRole('button'));
    expect(await screen.findByTestId('sees-verdict')).toBeInTheDocument();
  });

  it('a Hive with an older SwarmAI gives a total and no parts: that is not "nothing yet"', async () => {
    get.meta.mockResolvedValue(meta({ totalTokens: 41_000 }, []));
    await open();
    expect(screen.getByTestId('sees-failed')).toBeInTheDocument();
  });

  it('what could not be looked through for keys is said, and can be tried again', async () => {
    get.scan.mockRejectedValueOnce(new Error('x'));
    await open();
    expect(said('sees-verdict')).toContain('Could not look for passwords and keys.');
    fireEvent.click(within(screen.getByTestId('sees-verdict')).getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(said('sees-verdict')).toContain('No passwords or keys in it.'));
  });

  it('reads each thing once per opening, and once more when a turn ended', async () => {
    const { rerender } = await open();
    for (const f of [get.meta, get.recall, get.scan]) expect(f).toHaveBeenCalledTimes(1);
    get.meta.mockResolvedValue(meta({ window: 80_000 }));
    rerender(<TSCCPopoverButton sessionId="s1" metadata={meta()} />);
    await waitFor(() => expect(said('sees-verdict')).toContain('61%'));
    for (const f of [get.meta, get.recall, get.scan]) expect(f).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    await act(async () => {});
    fireEvent.click(screen.getByRole('button', { expanded: false }));
    await act(async () => {});
    for (const f of [get.meta, get.recall, get.scan]) expect(f).toHaveBeenCalledTimes(3);
  });

  it('copies all of it, in the order of the list; nothing while the texts are not there yet', async () => {
    get.meta.mockReturnValueOnce(new Promise(() => {}));
    const { unmount } = await open({ metadata: meta({}, PARTS.map((p) => ({ ...p, text: '' }))) });
    expect(screen.getByRole('button', { name: /Copy all of it/ })).toBeDisabled();
    unmount();
    await act(async () => {});
    await open();
    fireEvent.click(screen.getByRole('button', { name: /Copy all of it/ }));
    expect(get.copy.mock.lastCall![0]).toMatch(/^## Soul[^]*Working words\.[^]*text of frame[^]*AK\*\*\*[^]*text of timeline\n\nas the model reads it[^]*A rule of the Brain\.$/);
    expect(await screen.findByText('Copied')).toBeInTheDocument();
  });

  it('is written in Chinese too, with no space after a full stop', async () => {
    await i18n.changeLanguage('zh');
    await open();
    expect(said('sees-verdict')).toContain('5%。没有删减。里面没有密码或密钥。');
    expect(row('evolution')).toEqual(['EVOLUTION.md', '纠正', '只带规则', '8.3K / 全文 91K']);
    expect(row('timeline')).toEqual(['TIMELINE.md', '大事记', '月度摘要', '850 / 全文 179K']);
    expect(document.body.textContent).not.toMatch(/ui\.WhatSwarmSees/);
  });
});

describe('what a press asks for', () => {
  it('the file itself when Swarm gets all of it; the text it was given for anything else', async () => {
    get.meta.mockResolvedValue(meta({}, withPart('agent', { facts: { load: 'whole', changed: 1, now_tokens: 32_000 } })));
    await open();
    for (const id of ['soul', 'agent', 'evolution', 'frame', 'brain']) press(`sees-part-${id}`);
    fireEvent.click(screen.getAllByTestId('sees-hit')[0]);
    const sees = (id: string, given: boolean, over = {}) => ({ unfold: true, sees: { sessionId: 's1', part: id, given, ...over } });
    expect(asked).toEqual([
      { path: '.context/SOUL.md', ...sees('soul', false) },
      { name: 'AGENT.md', ...sees('agent', true) }, { name: 'EVOLUTION.md', ...sees('evolution', true) },
      { name: 'Safety and basics', ...sees('frame', true) }, { name: 'Atlas Brain', ...sees('brain', true) },
      { name: 'Looked up for your message', ...sees('looked', true, { hit: refOf(HITS, 0) }) }]);
  });

  it('in a Hive chat never a file of this machine', async () => {
    setRemote('s1');
    await open();
    press('sees-part-soul');
    expect(asked).toEqual([{ name: 'SOUL.md', unfold: true, sees: { sessionId: 's1', part: 'soul', given: true } }]);
  });

  it('the row of what is on show is marked, and the arrow keys go on from it through the rows in sight', async () => {
    const { rerender } = await open();
    const at = (shown: object) => rerender(<TSCCPopoverButton sessionId="s1" metadata={null} shown={{ sessionId: 's1', given: true, ...shown } as never} />);
    at({ part: 'soul' });
    expect(Array.from(document.querySelectorAll('[data-on]')).map((r) => r.getAttribute('data-testid'))).toEqual(['sees-part-soul']);
    const key = (k: string) => fireEvent.keyDown(document.activeElement!, { key: k });
    key('ArrowDown'); key('ArrowDown'); key('ArrowUp');
    expect(asked.map((d) => (d.sees as { part: string }).part)).toEqual(['agent', 'frame', 'agent']);
    expect(screen.getByTestId('sees-part-agent')).toHaveFocus();
    at({ part: 'looked', hit: refOf(HITS, 1) });
    expect(Array.from(document.querySelectorAll('[data-on]')).map((r) => r.textContent)).toEqual(['forumWhere did the export button go?']);
    rerender(<TSCCPopoverButton sessionId="s1" metadata={null} shown={{ sessionId: 'another', part: 'soul', given: true }} />);
    expect(document.querySelector('[data-on]')).toBeNull();
  });
});

describe('find in all of it', () => {
  it('each part says how often it has the words, over bold words; those without are dimmed; sizes and what is around give way', async () => {
    await open();
    find('RULE');
    await waitFor(() => expect(row('soul')).toEqual(['SOUL.md', 'Judgment and character', '2']));
    expect([row('evolution'), row('brain')]).toEqual([['EVOLUTION.md', 'Corrections', '1'], ['Atlas Brain', '1']]);
    expect(screen.getByTestId('sees-part-agent')).toHaveAttribute('data-without');
    for (const gone of ['sees-verdict', 'sees-hit']) expect(screen.queryByTestId(gone)).toBeNull();
    find('and another rule');                         // one place, though a bold word stands in it
    await waitFor(() => expect(row('soul')).toEqual(['SOUL.md', 'Judgment and character', '1']));
    find('export');                                   // in what was looked up: its names and its texts
    await waitFor(() => expect(row('looked')).toEqual(['Looked up for your message', '3']));
    find('no such words');
    expect(await screen.findByText('Not in any part', { selector: 'p' })).toBeInTheDocument();
    press('sees-find-clear');
    expect(screen.getByTestId('sees-verdict')).toBeInTheDocument();
    expect(screen.getByTestId('sees-find')).toHaveFocus();
  });

  it('with nothing on show, typing opens nothing and Enter opens the first part that has the words', async () => {
    await open();
    find('rule');
    await waitFor(() => expect(row('soul')).toContain('2'));
    expect(asked).toEqual([]);
    fireEvent.keyDown(screen.getByTestId('sees-find'), { key: 'Enter' });
    expect(asked).toEqual([{ name: 'SOUL.md', unfold: true, sees: { sessionId: 's1', part: 'soul', given: true } }]);
  });
});

it('twenty things looked up are twenty rows', async () => {
  get.recall.mockResolvedValue(recall({ hits: Array.from({ length: 20 }, (_, i) => hit({ ...HITS[i % 2], title: `Thing ${i}` })) }));
  await open();
  expect(screen.getAllByTestId('sees-hit').map((h) => h.textContent!.replace(/^[a-z]+(?=Thing)/, ''))).toEqual(Array.from({ length: 20 }, (_, i) => `Thing ${i}`));
});

it('sizes and days', () => {
  expect([7, 480, 994, 995, 7060, 9950, 38_400].map(sizeOf)).toEqual(['7', '480', '990', '1.0K', '7.1K', '10K', '38K']);
  const now = new Date(2026, 5, 1);
  expect([dayOf('2026-08-08', 'en', now), dayOf('2025-08-08', 'en', now), dayOf('2026-08-08', 'zh', now), dayOf('', 'en'), dayOf('soon', 'en')])
    .toEqual(['8 Aug', '8 Aug 2025', '8月8日', '', '']);
});
