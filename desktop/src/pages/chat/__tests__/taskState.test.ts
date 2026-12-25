/**
 * The task state of a chat (pages/chat/taskState): is the asked work finished?
 *
 * Questions: which state each set of facts gives, and which wins when several hold; that
 * "finished" needs every source to have answered; that an answer listing something left is
 * not finished, and that the list never overrides a fact; how a transcript says its last turn
 * ended, a Stop recorded as an error included.
 */
import { describe, it, expect } from 'vitest';
import type { ContentBlock, Message } from '../../../types';
import { backgroundItems, deriveTaskState, readLastTurn, type LastTurn, type TaskFacts, type TaskItem } from '../taskState';

const LEFT = ['Push the branch: waits for you', 'The nightly run: waits for CI'];
const DONE: LastTurn = { end: 'completed', at: '2026-12-01T10:00:00Z', card: false };
const RUN: TaskItem = { type: 'run', id: 'so_1', title: 'Port the parser' };
const AGENT: TaskItem = { type: 'agent', id: 'toolu_a', title: 'Review the parser' };
const facts = (over: Partial<TaskFacts> = {}): TaskFacts => ({
  running: false, queued: false, prompt: null, lastTurn: DONE,
  work: { source: 'known', items: [] }, runs: { source: 'known', live: [], waiting: null }, modelWait: null, ...over,
});
const QUESTION = { type: 'question' as const, id: 'q1', title: 'Which way?' };

it('what goes on in the background is said in every state; a run the state waits on is not repeated', () => {
  const of = (over: Partial<TaskFacts>) => { const f = facts(over); return backgroundItems(f, deriveTaskState(f)); };
  const live = { work: { source: 'known' as const, items: [AGENT] }, runs: { source: 'known' as const, live: [RUN], waiting: null } };
  expect(of({ ...live, running: true })).toEqual([AGENT, RUN]);
  expect(of({ ...live, prompt: QUESTION })).toEqual([AGENT, RUN]);
  expect(of({ ...live, runs: { ...live.runs, waiting: RUN } })).toEqual([AGENT]);
  expect(of({})).toEqual([]);
});

describe('deriveTaskState: one state per set of facts, first match wins', () => {
  const everything: Partial<TaskFacts> = {
    queued: true, prompt: QUESTION, lastTurn: { end: 'error', card: false }, modelWait: 'network',
    work: { source: 'known', items: [AGENT] }, runs: { source: 'known', live: [RUN], waiting: RUN },
  };
  it.each<[string, Partial<TaskFacts>, unknown]>([
    ['a turn runs, whatever else holds', { ...everything, running: true }, { kind: 'running' }],
    ['a prompt is open, and a message is queued behind it', everything, { kind: 'waits_for_you', what: QUESTION }],
    ['a message is queued and nothing holds it', { ...everything, prompt: null }, { kind: 'running' }],
    ['a run waits on the person, over what still runs, which stays named', { ...everything, prompt: null, queued: false },
      { kind: 'waits_for_you', what: RUN, also: [AGENT] }],
    ['a run waits and nothing runs here', { runs: { source: 'known', live: [RUN], waiting: RUN } }, { kind: 'waits_for_you', what: RUN }],
    ['the turn waits for the model: over what still runs and how it ended',
      { modelWait: 'network', lastTurn: { end: 'error', card: true }, work: { source: 'known', items: [AGENT] } }, { kind: 'waits_network', why: 'network' }],
    ['work goes on, over how the turn ended', { lastTurn: { end: 'error', card: false }, work: { source: 'known', items: [AGENT] } },
      { kind: 'background', items: [AGENT] }],
    ['a completed turn with a live run', { runs: { source: 'known', live: [RUN], waiting: null } }, { kind: 'background', items: [RUN] }],
    ['agents are named before runs', { work: { source: 'known', items: [AGENT] }, runs: { source: 'known', live: [RUN], waiting: null } },
      { kind: 'background', items: [AGENT, RUN] }],
    ['the turn failed', { lastTurn: { end: 'error', code: 'X', card: false } },
      { kind: 'stopped_early', why: 'error', code: 'X', offerContinue: true }],
    ['the error card is on screen: it offers what to do', { lastTurn: { end: 'error', card: true } },
      { kind: 'stopped_early', why: 'error', offerContinue: false }],
    ['the person stopped it', { lastTurn: { end: 'you', card: false } }, { kind: 'stopped_early', why: 'you', offerContinue: true }],
    ['the turn completed', {}, { kind: 'finished' }],
    ['the turn completed and lists what is left', { lastTurn: { ...DONE, left: LEFT } }, { kind: 'left', items: LEFT }],
    ['the turn completed with an empty list', { lastTurn: { ...DONE, left: [] } }, { kind: 'finished' }],
    ['no turn yet', { lastTurn: null }, { kind: 'none' }],
  ])('%s', (_name, over, want) => {
    expect(deriveTaskState(facts(over))).toEqual(want);
  });

  it.each<[string, Partial<TaskFacts>]>([
    ['running', { running: true }],
    ['running', { queued: true }],
    ['waits_for_you', { prompt: QUESTION }],
    ['waits_for_you', { runs: { source: 'known', live: [RUN], waiting: RUN } }],
    ['waits_network', { modelWait: 'network' }],
    ['background', { work: { source: 'known', items: [AGENT] } }],
    ['background', { runs: { source: 'known', live: [RUN], waiting: null } }],
    ['stopped_early', { lastTurn: { end: 'error', card: false, left: LEFT } }],
    ['stopped_early', { lastTurn: { end: 'you', card: false, left: LEFT } }],
    ['none', { work: { source: 'loading', items: [] } }],
    ['none', { runs: { source: 'failed', live: [], waiting: null } }],
  ])('a list of what is left never overrides a fact: %s', (want, over) => {
    expect(deriveTaskState(facts({ lastTurn: { ...DONE, left: LEFT }, ...over })).kind).toBe(want);
  });

  it.each([
    ['work', 'loading', 'none'], ['work', 'failed', 'none'],
    ['runs', 'loading', 'none'], ['runs', 'failed', 'none'],
  ] as const)('never finished while %s is %s', (source, s, want) => {
    const f = facts();
    expect(deriveTaskState({ ...f, [source]: { ...f[source], source: s } }).kind).toBe(want);
  });

  it('a stopped turn: not said while a source loads (its work may go on), said when one failed', () => {
    const stopped = facts({ lastTurn: { end: 'crashed', card: false } });
    expect(deriveTaskState({ ...stopped, runs: { ...stopped.runs, source: 'loading' } }).kind).toBe('none');
    expect(deriveTaskState({ ...stopped, runs: { ...stopped.runs, source: 'failed' } }).kind).toBe('stopped_early');
  });

  it('what is known to run is said while another source loads', () => {
    const f = facts({ work: { source: 'known', items: [AGENT] }, runs: { source: 'loading', live: [], waiting: null }, lastTurn: null });
    expect(deriveTaskState(f)).toEqual({ kind: 'background', items: [AGENT] });
  });
});

let n = 0;
const msg = (role: Message['role'], content: unknown[], over: Partial<Message> = {}): Message =>
  ({ id: `m${(n += 1)}`, role, content: content as ContentBlock[], timestamp: '2026-12-01T10:00:00Z', ...over });
const text = (s: string) => ({ type: 'text', text: s });
const outcome = (ended: string, over: object = {}) => ({ type: 'turn_outcome', ended, at: '2026-12-01T10:00:05Z', ...over });
const stop = (over: object = {}) => ({ type: 'turn_stop', at: '2026-12-01T10:00:04Z', calls: [], agents: [], ...over });
const ask = msg('user', [text('do it')]);

describe('readLastTurn: how the transcript says the last turn ended', () => {
  it.each<[string, Message[], LastTurn['end'] | null]>([
    ['completed', [ask, msg('assistant', [text('done'), outcome('completed')])], 'completed'],
    ['error', [ask, msg('assistant', [text('x'), outcome('error', { message: 'boom' })])], 'error'],
    ['crashed', [ask, msg('assistant', [outcome('crashed')])], 'crashed'],
    ['the turn limit', [ask, msg('assistant', [outcome('turn_limit')])], 'turn_limit'],
    ['the daemon stopped', [ask, msg('assistant', [text('x'), outcome('daemon_stopped')])], 'restarted'],
    ['no terminal event', [ask, msg('assistant', [text('x'), outcome('none')])], 'interrupted'],
    ['a Stop', [ask, msg('assistant', [text('x'), stop(), outcome('none')])], 'you'],
    ['an old Stop recorded as an error', [ask, msg('assistant', [text('x'), stop()]),
      msg('assistant', [outcome('error', { subtype: 'sdk_error', message: 'interrupted' })])], 'you'],
    ['a Stop whose outcome has not come yet', [ask, msg('assistant', [text('x'), stop()])], 'you'],
    ['the live Stop marker, before the receipt', [ask, msg('assistant', [text('x'), text('\n\n---\n*Stopped*')])], 'you'],
    ['a Stop of the background agents after the turn', [ask, msg('assistant', [text('x'), outcome('completed'), stop({ turn: false })])], 'you'],
    ['a turn the AI started by itself after a stopped one', [ask, msg('assistant', [stop(), outcome('none'), text('more'), outcome('completed')])], 'completed'],
    ['a pause on a prompt', [ask, msg('assistant', [text('x'), outcome('paused')])], null],
    ['an ending this version does not know', [ask, msg('assistant', [text('x'), outcome('constructor')])], null],
    ['a turn with no recorded end (older than the record)', [ask, msg('assistant', [text('x')])], null],
    ['a later turn with no recorded end', [ask, msg('assistant', [outcome('completed'), text('and then'), { type: 'tool_use', id: 't' }])], null],
    ['a card after the end is not a turn', [ask, msg('assistant', [text('x'), outcome('completed'), { type: 'background_finished', agents: [] }])], 'completed'],
    ['a new message not answered yet', [ask, msg('assistant', [text('x'), outcome('completed')]), msg('user', [text('and?')])], null],
    ['a message never sent below it', [ask, msg('assistant', [text('x'), outcome('completed')]), msg('user', [text('and?')], { sendState: 'failed' })], 'completed'],
    ['a queued message below it', [ask, msg('assistant', [text('x'), outcome('none')]), msg('user', [text('and?')], { isQueued: true })], 'interrupted'],
    ['an empty chat', [], null],
  ])('%s', (_name, messages, want) => {
    expect(readLastTurn(messages)?.end ?? null).toBe(want);
  });

  const L = '\n\n```left\nPush the branch: waits for you\n```';
  it.each<[string, Message[], string[] | undefined]>([
    ['at the end', [ask, msg('assistant', [text(`Ported.${L}`), outcome('completed')])], ['Push the branch: waits for you']],
    ['before the next steps', [ask, msg('assistant', [text(`Ported.${L}\n\n\`\`\`next-steps\nPush\n\`\`\``), outcome('completed')])],
      ['Push the branch: waits for you']],
    ['the record in a message of its own', [ask, msg('assistant', [text(`Ported.${L}`)]), msg('assistant', [outcome('completed')])],
      ['Push the branch: waits for you']],
    ['none', [ask, msg('assistant', [text('Ported.'), outcome('completed')])], undefined],
    ['only in an earlier turn of the reply', [ask, msg('assistant', [text(`Ported.${L}`), outcome('completed'), text('Pushed.'), outcome('completed')])], undefined],
    ['only in the reply before', [ask, msg('assistant', [text(`Ported.${L}`), outcome('completed')]), msg('user', [text('push')]),
      msg('assistant', [text('Pushed.'), outcome('completed')])], undefined],
    ['in the middle of the answer', [ask, msg('assistant', [text(`Ported.${L}\nAnd more.`), outcome('completed')])], undefined],
    ['in a turn that failed', [ask, msg('assistant', [text(`Ported.${L}`), outcome('error', { message: 'boom' })])], undefined],
  ])('what the last answer lists as left: %s', (_name, messages, want) => {
    expect(readLastTurn(messages)?.left).toEqual(want);
  });

  it('knows whether the error card is shown: live, from the record, and not for a bare outcome', () => {
    const live = readLastTurn([ask, msg('assistant', [{ ...text('boom'), _liveError: true }], { isError: true, errorCode: 'RATE_LIMIT_EXCEEDED' })]);
    expect(live).toMatchObject({ end: 'error', code: 'RATE_LIMIT_EXCEEDED', card: true });
    expect(readLastTurn([ask, msg('assistant', [text('x'), outcome('error', { message: 'boom', code: 'E' })])]))
      .toMatchObject({ end: 'error', code: 'E', card: true });
    expect(readLastTurn([ask, msg('assistant', [text('x'), outcome('error')])])).toMatchObject({ end: 'error', card: false });
    // the restart card has Continue itself
    expect(readLastTurn([ask, msg('assistant', [text('x'), outcome('daemon_stopped')])])).toMatchObject({ end: 'restarted', card: true });
  });
});
