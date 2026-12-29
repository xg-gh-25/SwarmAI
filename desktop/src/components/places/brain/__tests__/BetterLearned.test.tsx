/**
 * What was learned (../betterLearned, under "is it getting better"): how much against the time
 * before and where from, what got into every reply and into each Brain, every unit with its trace
 * and a way to say it is not right, how the store is doing.
 */
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest';

vi.mock('../../../../services/api', async (orig) => ({ ...(await orig<object>()), default: { get: vi.fn(), post: vi.fn() } }));
import api, { ApiError } from '../../../../services/api';
import { BetterLearned } from '../betterLearned';
import { CLASS_ENTRY, CORRECTION, UNIT, page, served, type Served } from './viewFixtures';
import { asked, beside, click, mount, said, serve, serveInstead } from './viewHarness';

const { get, post } = api as unknown as Record<'get' | 'post', Mock>;
let data: Served;
let done: () => void = () => {};
const start = () => { ({ done } = mount(<BetterLearned />)); };
const open = () => { serve(get, data); start(); };
const text = (id: string) => said(screen.getByTestId(id));
const lastUnits = () => (get.mock.calls.filter((c) => String(c[0]) === '/ingestion/units').at(-1)![1] as { params: Record<string, unknown> }).params;
const units = () => screen.findAllByTestId('better-unit');
const head = (row: HTMLElement) => within(row).getAllByRole('button')[0];

beforeEach(() => { data = served(); post.mockReset().mockResolvedValue({ data: { revision: 'r2' } }); });
afterEach(() => done());

describe('how much, and where from', () => {
  it('one number against the time before, a sentence, the small counts, a bar a day by source', async () => {
    open();
    await screen.findByTestId('better-learned-summary');
    expect(text('better-learned-count')).toBe('10');
    expect(text('better-learned-was')).toBe('▲ 100% · 7 days before 5');
    expect(text('better-learned-sentence')).toBe('100% of it came today (10), and code changes wrote the most: 6 entries from 3 commits.');
    expect(text('better-learned-facts')).toBe('reinforced 3already known 5not kept 2moved to a Brain 3');
    const bars = screen.getAllByTestId('better-learned-bar');
    expect(bars).toHaveLength(7);
    expect([...bars[6].querySelectorAll('i')].map((i) => i.dataset.source)).toEqual(['S4', 'S7']);
    expect(text('better-learned-legend')).toBe('Code changes 6Session reviews 4');
  });

  it('names only the source when no day holds most of it; claims no change with nothing before', async () => {
    data.landed.series.forEach((p) => Object.assign(p, { learned: 2, learned_by_source: { S1: 0, S3: 0, S4: 1, S6: 0, S7: 1, other: 0 } }));
    Object.assign(data.landed, { totals: { ...data.landed.totals, new: 6, adds: 8 }, learned_sources: { ...data.landed.learned_sources, S4: 7, S7: 7 }, previous: null });
    open();
    await screen.findByTestId('better-learned-summary');
    expect(text('better-learned-sentence')).toBe('code changes wrote the most: 7 entries from 3 commits.');
    expect(text('better-learned-was')).toBe('no earlier window to compare');
  });

  it('24 hours and 30 days are read when asked for; a failed read says so', async () => {
    open();
    await screen.findByTestId('better-learned-summary');
    serveInstead(get, /landed/, () => Promise.reject(new Error('down')));
    click('better-learned-30d');
    expect(await screen.findByTestId('better-learned-error')).toBeInTheDocument();
    await waitFor(() => expect(lastUnits().window).toBe('30d'));
  });
});

describe('where it went', () => {
  it('into every reply, with what was moved out; into the Brains, most first, the idle ones in one line', async () => {
    open();
    await screen.findByTestId('better-learned-summary');
    expect(text('better-every-EVOLUTION')).toBe('Correctionscorrections of how I work1');
    expect(text('better-every-MEMORY')).toMatch(/0$/);
    expect(screen.queryByTestId('better-every-STEERING')).toBeNull();
    expect(text('better-moved')).toContain('3 items meant for every reply');
    const rows = screen.getAllByTestId(/^better-brain-(p-|general)/);
    expect(rows.map((r) => r.dataset.testid)).toEqual(['better-brain-p-SwarmAI', 'better-brain-general', 'better-brain-p-GitHub_Community']);
    expect(said(rows[0])).toBe('SwarmAITECH 6 · IMPROVEMENT 39');
    expect(said(rows[1])).toBe('General Brain1 subject · Taskei 22');
    expect(text('better-brains-idle')).toBe('2 Brains learned nothing in this time: AIDLC · gbrain');
  });

  it('choosing one lists its units whatever their age, and says so with a way back', async () => {
    open();
    await screen.findByTestId('better-learned-summary');
    click('better-brain-p-SwarmAI');
    await waitFor(() => expect(lastUnits()).toMatchObject({ window: 'all', path_prefix: 'Projects/SwarmAI/' }));
    // the answer is further down: the person is taken there
    expect(document.activeElement?.textContent).toBe('Every entry');
    expect(text('better-focus')).toContain('SwarmAI');
    expect((await screen.findByTestId('better-units-count')).textContent).toBe('2 entries in SwarmAI · newest first');
    click('better-brain-general');
    await waitFor(() => expect(lastUnits()).toMatchObject({ window: 'all', place: 'general' }));
    click('better-every-EVOLUTION');
    await waitFor(() => expect(lastUnits()).toMatchObject({ window: 'all', path: '.context/EVOLUTION.md' }));
    act(() => screen.getByTestId('better-focus-clear').focus());
    click('better-focus-clear');
    await waitFor(() => expect(lastUnits().window).toBe('7d'));
    expect(screen.queryByTestId('better-focus')).toBeNull();
    expect(document.activeElement?.textContent).toBe('Every entry');
  });
});

describe('every unit', () => {
  it('says where it was put and what was decided, and opens on its trace, its file beside the page', async () => {
    open();
    const [first, dropped] = await units();
    expect(within(first).getByTestId('better-unit-meta').textContent).toContain('Process · → SwarmAI › IMPROVEMENT › What Worked · moved here from Corrections · Look back after a chat');
    expect(within(first).getByTestId('better-unit-mark').title).toBe('added to “R22 quota defers units”');
    expect(within(dropped).getByTestId('better-unit-mark').title).toContain('Not kept');
    expect(asked(get, '/ingestion/items/')).toBe(0);
    act(() => head(first).click());
    const trace = await within(first).findByTestId('better-trace');
    expect(trace.textContent).toContain('takes only your words or a measurement');
    expect(trace.textContent).toContain('it adds to “R22 quota defers units”');
    await act(async () => { (await within(trace).findByTestId('better-trace-file')).click(); });
    expect(beside()).toBe('Projects/SwarmAI/2-understanding/IMPROVEMENT.md');
    act(() => head(dropped).click());
    // it was not written: nothing to take back
    expect(within(dropped).queryByTestId('better-unit-withdraw')).toBeNull();
    expect(within(dropped).getByTestId('better-trace').textContent).toContain('not written');
  });

  it('shows an entry’s number and what a class holds; a search finds the number', async () => {
    data.units = page([CORRECTION, CLASS_ENTRY, UNIT]) as never;
    open();
    const rows = await units();
    expect(rows.map((r) => within(r).queryByTestId('better-unit-id')?.textContent)).toEqual(['C225', 'C081', undefined]);
    expect(rows[1].textContent).toContain('holds C079 · C081 · C115');
    fireEvent.change(screen.getByTestId('better-units-search'), { target: { value: 'C225' } });
    await waitFor(() => expect(lastUnits().keyword).toBe('C225'));
  });

  it('what a correction is noticed by is said once its row is open', async () => {
    data.units = page([{ ...CORRECTION, title: 'Say what exists first; signal: a bare “none”' }]) as never;
    open();
    const [row] = await units();
    expect(within(row).getByTestId('better-unit-title').textContent).toBe('C225Say what exists first');
    act(() => head(row).click());
    expect(within(row).getByTestId('better-unit-title').textContent).toContain('signal: a bare “none”');
  });

  it('is withdrawn with its reason, and marked so', async () => {
    data.units = page([CORRECTION]) as never;
    open();
    const [row] = await units();
    act(() => head(row).click());
    act(() => within(row).getByTestId('better-unit-withdraw').click());
    fireEvent.change(within(row).getByTestId('withdraw-reason'), { target: { value: 'covered elsewhere' } });
    await act(async () => { within(row).getByTestId('withdraw-yes').click(); });
    expect(post).toHaveBeenCalledWith('/ingestion/redact', { anchor: CORRECTION.redaction_anchor, reason: 'covered elsewhere' });
    expect(within(row).getByTestId('better-unit-title').dataset.gone).toBe('true');
    expect(document.activeElement).toBe(head(row));
    expect(within(row).getByTestId('better-unit-mark').textContent).toContain('withdrawn');
    expect(within(row).queryByTestId('better-unit-withdraw')).toBeNull();
  });

  it('with no reason a default one is sent; a failure stays with the question', async () => {
    data.units = page([CORRECTION]) as never;
    post.mockRejectedValueOnce(new Error('boom')).mockRejectedValueOnce(new ApiError({ code: 'CONFLICT', message: 'changed' } as never, 409));
    open();
    const [row] = await units();
    act(() => head(row).click());
    act(() => within(row).getByTestId('better-unit-withdraw').click());
    for (const says of [/boom/, /changed/]) {
      await act(async () => { within(row).getByTestId('withdraw-yes').click(); });
      await waitFor(() => expect(within(row).getByTestId('withdraw-error').textContent).toMatch(says));
    }
    expect((post.mock.calls[0][1] as { reason: string }).reason.length).toBeGreaterThan(0);
    expect(within(row).getByTestId('better-unit-title').dataset.gone).toBeUndefined();
  });

  it('a long record comes in parts, each added to the ones before; a failed one says so in the open', async () => {
    const part = data.detail as Record<string, unknown>;
    serve(get, data);
    serveInstead(get, /ingestion\/items/, () => Promise.reject(new Error('x')));
    start();
    const [row] = await units();
    act(() => head(row).click());
    const err = await within(row).findByTestId('better-trace-error');
    expect(err.closest('details')).toBeNull();
    serve(get, data);
    // as the backend answers: every part is the whole record, with the next piece of a long text
    const long = (text: string, offset: number, next: number | null) => ({ ...part, envelope: { claim: 'kept', body: { text, offset, next_offset: next, total_bytes: 9, path: 'candidate.envelope.body' } },
      relations: [{ rel: 'supports' }], has_more: next !== null, next_offset: next });
    const before = get.getMockImplementation()!;
    get.mockImplementation((url: string, cfg?: { params?: { offset?: number } }) => (/ingestion\/items/.test(url)
      ? Promise.resolve({ data: cfg?.params?.offset ? long('end', 16384, null) : long('start-', 0, 16384) }) : before(url, cfg)));
    act(() => within(err).getByRole('button').click());
    const more = await within(row).findByTestId('better-trace-more');
    await act(async () => { more.click(); });
    await waitFor(() => expect(row.querySelector('pre')?.textContent).toContain('"body": "start-end"'));
    expect(row.querySelector('pre')?.textContent?.match(/supports/g)).toHaveLength(1);
    expect(within(row).getByTestId('better-trace-file')).toBeInTheDocument();
  });

  it('"Load more" is offered only while the record shown has more, not for texts it does not show', async () => {
    const part = data.detail as { units: Array<Record<string, unknown>> } & Record<string, unknown>;
    const piece = (text: string, next: number | null) => ({ text, offset: 0, next_offset: next, total_bytes: 40000, path: 'x' });
    // another unit of the same candidate, and the candidate's own payload, are longer than this one
    const answer = (offset: number) => ({ ...part, has_more: offset < 32768, next_offset: offset < 32768 ? offset + 16384 : null,
      candidate: { payload: { body: piece('hidden', offset < 32768 ? offset + 16384 : null) } },
      units: [{ ...part.units[0], unit_id: 'u-1', reason: offset ? piece('end', null) : piece('start-', 16384) },
        { ...part.units[0], unit_id: 'other', reason: piece('other', offset < 32768 ? offset + 16384 : null) }] });
    data.units = page([{ ...UNIT, unit_id: 'u-1' }]) as never;
    serve(get, data);
    const before = get.getMockImplementation()!;
    get.mockImplementation((url: string, cfg?: { params?: { offset?: number } }) => (/ingestion\/items/.test(url)
      ? Promise.resolve({ data: answer(cfg?.params?.offset ?? 0) }) : before(url, cfg)));
    start();
    const [row] = await units();
    act(() => head(row).click());
    const more = await within(row).findByTestId('better-trace-more');
    await act(async () => { more.click(); });
    await waitFor(() => expect(row.querySelector('pre')?.textContent).toContain('"reason": "start-end"'));
    expect(within(row).queryByTestId('better-trace-more')).toBeNull();
  });

  it('one taken out already says so and offers nothing', async () => {
    data.units = page([{ ...CORRECTION, can_redact: false, redaction_anchor: null, withdrawn_as: 'overridden' }]) as never;
    open();
    const [row] = await units();
    act(() => head(row).click());
    expect(within(row).getByTestId('better-unit-mark').textContent).toContain('replaced');
    expect(within(row).queryByTestId('better-unit-withdraw')).toBeNull();
  });

  it('by what was decided: one stop for Tab, the arrows move the choice', async () => {
    open();
    await units();
    expect(screen.queryByTestId('better-units-count')).toBeNull();
    const radios = within(screen.getByTestId('better-outcomes')).getAllByRole('radio');
    expect(radios).toHaveLength(6);
    act(() => screen.getByTestId('better-outcome-not_kept').click());
    await waitFor(() => expect(lastUnits().outcome).toBe('not_kept'));
    expect(radios.filter((r) => r.tabIndex === 0)).toEqual([screen.getByTestId('better-outcome-not_kept')]);
    fireEvent.keyDown(screen.getByTestId('better-outcome-not_kept'), { key: 'ArrowRight' });
    expect(document.activeElement).toBe(screen.getByTestId('better-outcome-waiting'));
    fireEvent.keyDown(screen.getByTestId('better-outcome-waiting'), { key: 'ArrowRight' });
    await waitFor(() => expect(lastUnits().outcome).toBe('all'));
  });

  it('25 at a time; none, and a failed read, are said', async () => {
    data.units = page([UNIT], { total: 30, has_next: true }) as never;
    open();
    await units();
    click('better-units-more');
    await waitFor(() => expect(lastUnits().page).toBe(2));
    done();
    data.units = page([]) as never;
    open();
    expect(await screen.findByTestId('better-units-empty')).toBeInTheDocument();
    done();
    serve(get, data);
    serveInstead(get, /units/, () => Promise.reject(new Error('x')));
    start();
    expect(await screen.findByTestId('better-units-error')).toBeInTheDocument();
    expect(screen.queryByTestId('better-units-empty')).toBeNull();
  });
});

it('a size that was not read is a dash, never 0', async () => {
  serve(get, data);
  serveInstead(get, /landed|ingestion\/health/, () => Promise.reject(new Error('x')));
  start();
  await screen.findByTestId('better-audit-error');
  expect(text('better-audit')).toContain('store —');
});

it('the store: its age and size at once, the rest and its reads only once opened', async () => {
  open();
  await waitFor(() => expect(text('better-audit')).toContain('Oldest item 2026-09-01store 522 MBModel calls today 12tokens 1.2MJudgments 88 KBCorrections 54 KB'));
  expect(asked(get, 'ingestion/flow') + asked(get, 'ingestion/stats')).toBe(0);
  click('better-audit-toggle');
  await waitFor(() => expect(text('better-audit-details')).toContain('1 of 9 attempts produced nothing · 2 invalid'));
  expect(text('better-audit-details')).toContain('conversation only');
  expect(text('better-audit-details')).toContain('session 2 · oldest 2h');
  await waitFor(() => expect(text('better-audit-details')).toContain('Kept per week'));
});
