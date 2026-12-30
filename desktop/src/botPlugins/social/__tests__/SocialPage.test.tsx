/**
 * The Social Bot's page (docs/design/2026-12-31-social-bot.md, "The page"), against made-up answers of
 * its routes.
 *
 * Invariants under test:
 *   - one topic is one card with a row a platform, and one main button: the next thing to do, through
 *     every step of the way out; "it is out" is only ever the person's;
 *   - a post stands as its readers see it, is changed in place, and what is typed is stored before
 *     anything is opened; a thread goes on under the link that was pasted, else by copying;
 *   - questions are answered where they stand; a platform left out says why and can be written anyway;
 *   - an unknown number is a dash; nothing offers to copy a reply;
 *   - nobody set it up, brought over, not brought over, on another machine, a day with nothing: each
 *     has its view; a link opens the platform it names;
 *   - no word of the inside stands in any view, in English or Chinese.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import i18n from '../../../i18n';
import { openBots, row, said, serve, writeNow } from '../../../components/bots/__tests__/harness';
import { ApiError } from '../../../services/api';
import { copyToClipboard } from '../../../utils/clipboard';
import { openExternal } from '../../../utils/openExternal';
import { dateOf } from '../model';
import { social, type Post, type SocialBot } from '../routes';
import { line } from '../row';
import { asking, blocks, bot, channelPage, earlier, own, pictures, post, published, onePlatform, run, soil, texts, thread, THREAD, topic, twenty, whole, window_, type Lang } from './fixtures';

vi.mock('../../../utils/clipboard', () => ({ copyToClipboard: vi.fn(async () => true) }));
vi.mock('../../../utils/openExternal', () => ({ openExternal: vi.fn(async () => undefined) }));

const byId = (id: string) => screen.getByTestId(id);
const none = (id: string) => expect(screen.queryByTestId(id)).toBeNull();
const refusal = (status: number, detail: unknown) => new ApiError({ code: 'X', message: 'why', status, data: { detail } } as never, status);
type Spies<S> = { [K in keyof S]: ReturnType<typeof vi.fn> };
const spy = <S extends object>(s: S) => Object.fromEntries(Object.keys(s).map((k) => [k, vi.spyOn(s as Record<string, () => Promise<unknown>>, k).mockResolvedValue(undefined)])) as unknown as Spies<S>;

let state: SocialBot;
let changed: Record<string, Partial<Post>>;
let api: Spies<typeof social>;
beforeEach(() => {
  changed = {};
  localStorage.clear();
  vi.mocked(copyToClipboard).mockClear();
  vi.mocked(openExternal).mockClear();
  api = spy(social);
  api.page.mockImplementation(async () => state);
  api.channel.mockImplementation(async (id: string) => (id === 'xiaohongshu' ? onePlatform() : channelPage()));
  api.note.mockImplementation(async (_c: string, id: string) => ({ ...whole([...state.posts, ...onePlatform().notes].find((p) => p.id === id)!), ...changed[id] }));
  api.edit.mockImplementation(async (_c: string, id: string, { edited_at: _at, ...to }: Partial<Post>) => { changed[id] = { ...changed[id], ...to }; });
});
afterEach(async () => { cleanup(); vi.restoreAllMocks(); await i18n.changeLanguage('en'); });

const ROW = row('social', { kind: 'channel', group: 'external', name: undefined, plugin: 'social' });
const open = (s: SocialBot, target: object = {}) => {
  state = s;
  const services = serve({ roster: [ROW] });
  return { ...services, ...openBots({ target: { bot: 'social', ...target } }) };
};
const ready = (over: Partial<SocialBot> = {}) => bot({ topics: [soil()], posts: [post('n-1'), thread('t-1')], ...over });
const click = async (id: string) => { await waitFor(() => expect(byId(id)).toBeEnabled()); await act(async () => { fireEvent.click(byId(id)); }); };
/** The main buttons of the card, by what they are. */
const mains = () => [...byId('social-card').querySelectorAll('[data-main]')].map((x) => x.getAttribute('data-testid'));
const type = (id: string, value: string) => fireEvent.change(byId(id), { target: { value } });

describe('a topic\'s card', () => {
  it('has a row for each platform, one main button, and the post of the row that is picked', async () => {
    open(ready());
    expect(await screen.findAllByTestId('social-card')).toHaveLength(1);
    expect(byId('bot-title').textContent).toBe('2 posts ready to publish');
    expect([said(byId('social-row-xiaohongshu')), said(byId('social-row-x'))]).toEqual(['Xiaohongshu6 pagesPublish', 'XA thread of 3Open X']);
    expect(mains()).toEqual(['social-go-xiaohongshu']);
    await waitFor(() => expect(byId('social-post').dataset.kind).toBe('pages'));
    fireEvent.click(byId('social-pick-x'));
    await waitFor(() => expect(byId('social-post').dataset.kind).toBe('posts'));
    expect(mains()).toEqual(['social-go-xiaohongshu']);
  });

  it('goes out by hand in clear steps, with one main button at each', async () => {
    open(ready());
    await screen.findByTestId('social-post');
    await click('social-go-xiaohongshu');
    expect(api.upload).not.toHaveBeenCalled();
    expect(byId('social-tick').textContent).toContain('笔记含AI合成内容');
    const way: string[] = [];
    for (const step of ['social-folder', 'social-copy-title', 'social-open', 'social-copy-body', 'social-copy-tags']) { way.push(mains().join()); await click(step); await waitFor(() => expect(mains()).not.toEqual([step])); }
    expect(way).toEqual(['social-folder', 'social-copy-title', 'social-open', 'social-copy-body', 'social-copy-tags']);
    expect(mains()).toEqual(['social-out']);
    expect(api.reveal).toHaveBeenCalledWith('xiaohongshu', 'n-1');
    expect(vi.mocked(copyToClipboard).mock.calls.map(([x]) => x)).toEqual(['A third is enough', expect.stringContaining('Not all of it'), '#balcony #gardening #soil #beginners']);
    expect(openExternal).toHaveBeenCalledExactlyOnceWith('https://platform.example/publish');
    expect(api.sent).not.toHaveBeenCalled();
    await click('social-out');
    expect(api.sent).toHaveBeenCalledExactlyOnceWith('xiaohongshu', 'n-1', 0, undefined);
  });

  it('opens the platform\'s own window by one press; a text is out only once the person says so', async () => {
    open(ready());
    await screen.findByTestId('social-post');
    await click('social-go-x');
    await waitFor(() => expect(openExternal).toHaveBeenCalledExactlyOnceWith('https://platform.example/window?text=1'));
    expect(api.sent).not.toHaveBeenCalled();
    type('social-link', ' https://x.com/me/status/12 ');
    await click('social-out');
    expect(api.sent).toHaveBeenCalledWith('x', 't-1', 0, 'https://x.com/me/status/12');
  });

  const half = (url: string | null) => ready({ posts: [thread('t-1', { sent: [{ n: 0, url, at: earlier() }]})] });
  it('a thread half out goes on under its last text, and can no longer be taken back', async () => {
    open(half('https://x.com/me/status/12'));
    await screen.findByTestId('social-thread');
    expect(said(byId('social-row-x'))).toContain('1 of 3 out');
    expect(mains()).toEqual(['social-go-x']);
    none('social-not-today');
    none('social-not-for');
    none('social-another');
    expect(byId('social-post-0')).toHaveAttribute('readonly');
    expect(byId('social-post-1')).not.toHaveAttribute('readonly');
    await click('social-go-x');
    expect(openExternal).not.toHaveBeenCalled();
    expect(mains()).toEqual(['social-open']);
    await click('social-open');
    expect(openExternal).toHaveBeenCalledWith('https://platform.example/window?text=2');
    await click('social-out');
    expect(api.sent).toHaveBeenCalledWith('x', 't-1', 1, undefined);
  });
  it('without a link the next text is copied, nothing is opened', async () => {
    open(half(null));
    await screen.findByTestId('social-thread');
    await click('social-go-x');
    expect(mains()).toEqual(['social-copy-post-1']);
    none('social-open');
    await click('social-copy-post-1');
    expect(copyToClipboard).toHaveBeenLastCalledWith(THREAD.en[1]);
    expect(mains()).toEqual(['social-out']);
  });

  it('with no address the texts can still be copied', async () => {
    open(ready({ posts: [thread('t-1', { addresses: { publish: '', home: '', intent: [null, null, null] } })] }));
    await screen.findByTestId('social-thread');
    await click('social-go-x');
    expect((await screen.findByTestId('social-open-failed')).textContent).toContain('X did not open');
    expect(mains()).toEqual(['social-copy-post-0']);
  });

  it('a window the computer did not open is not counted as opened', async () => {
    open(ready({ posts: [thread('t-1')] }));
    await screen.findByTestId('social-thread');
    vi.mocked(openExternal).mockRejectedValueOnce(new Error('no browser'));
    await click('social-go-x');
    await screen.findByTestId('social-open-failed');
    expect(byId('social-step-copy')).not.toHaveAttribute('data-done');
    expect(mains()).toEqual(['social-copy-post-0']);
  });

  it('the row\'s own button opens what is typed, stored first; what could not be stored opens nothing', async () => {
    open(ready({ posts: [thread('t-1')] }));
    await screen.findByTestId('social-thread');
    let stored: () => void = () => undefined;
    api.edit.mockImplementationOnce((_c: string, id: string, to: Partial<Post>) => new Promise<void>((ok) => { stored = () => { changed[id] = { posts: to.posts }; ok(); }; }));
    type('social-post-0', 'Another beginning');
    fireEvent.blur(byId('social-post-0'));
    await click('social-go-x');
    expect(openExternal).not.toHaveBeenCalled();
    await act(async () => { stored(); });
    await waitFor(() => expect(openExternal).toHaveBeenCalledTimes(1));
    expect(changed['t-1'].posts?.[0]).toBe('Another beginning');
    cleanup();
    vi.mocked(openExternal).mockClear();
    open(ready({ posts: [thread('t-1')] }));
    await screen.findByTestId('social-thread');
    api.edit.mockRejectedValue(refusal(422, { code: 'invalid' }));
    type('social-post-0', 'Refused');
    await click('social-go-x');
    await screen.findByTestId('social-unsaved');
    expect(openExternal).not.toHaveBeenCalled();
    expect(byId('social-post-0')).toHaveValue('Refused');
  });

  it('the main button follows what is on the page: the steps that are open, else the next row', async () => {
    open(ready());
    await screen.findByTestId('social-post');
    await click('social-go-x');
    await waitFor(() => expect(mains()).toEqual(['social-out']));
    await click('social-pick-xiaohongshu');
    await waitFor(() => expect(mains()).toEqual(['social-go-xiaohongshu']));
    await click('social-go-xiaohongshu');
    await waitFor(() => expect(mains()).toEqual(['social-folder']));
    await click('social-pick-x');
    await waitFor(() => expect(mains()).toEqual(['social-out']));
    await click('social-go-close');
    await waitFor(() => expect(mains()).toEqual(['social-go-xiaohongshu']));
  });

  it('"it is out" pressed by mistake is taken back from the line that says so', async () => {
    open(ready({ posts: [post('n-1')] }));
    await screen.findByTestId('social-post');
    await click('social-go-xiaohongshu');
    await click('social-out');
    await act(async () => { fireEvent.click(byId('bots-undo')); });
    expect(api.setState).toHaveBeenCalledWith('xiaohongshu', 'n-1', 'ready', 'published');
  });

  it('a later text that is changed does not ask to open the earlier one once more', async () => {
    open(ready({ posts: [thread('t-1')] }));
    await screen.findByTestId('social-thread');
    await click('social-go-x');
    await waitFor(() => expect(mains()).toEqual(['social-out']));
    type('social-post-1', 'A better second text');
    expect(mains()).toEqual(['social-out']);
    type('social-post-0', 'A better first text');
    expect(mains()).toEqual(['social-open']);
  });
  it('a press whose post could not be read opens nothing later', async () => {
    open(ready());
    await screen.findByTestId('social-post');
    api.note.mockRejectedValue(refusal(500, {}));
    await click('social-go-x');
    expect(await screen.findByText('This post could not be read.')).toBeTruthy();
    api.note.mockImplementation(async (_c: string, id: string) => whole(state.posts.find((p) => p.id === id)!));
    await click('social-pick-xiaohongshu');
    await click('social-pick-x');
    await screen.findByTestId('social-thread');
    expect(openExternal).not.toHaveBeenCalled();
  });

  it('a copied text that is changed has to be copied again', async () => {
    open(ready({ posts: [post('n-1')] }));
    await screen.findByTestId('social-post');
    await click('social-go-xiaohongshu');
    await click('social-folder');
    await click('social-copy-title');
    await click('social-open');
    expect(mains()).toEqual(['social-copy-body']);
    type('social-title', 'A third will do');
    expect(mains()).toEqual(['social-copy-title']);
  });

  it('a window is used only where it is on, and says when it ended before its work', async () => {
    open(ready({ channels: [pictures({ way: 'window', settings: own({ window: true }) }), texts()] }));
    await screen.findByTestId('social-post');
    await click('social-go-xiaohongshu');
    await waitFor(() => expect(api.upload).toHaveBeenCalledWith('xiaohongshu', 'n-1'));
    none('social-go');
    cleanup();
    open(ready({ channels: [pictures({ way: 'window', settings: own({ window: true }), window_state: window_(null, { error: { code: 'no_chrome' } }) }), texts()] }));
    expect((await screen.findByTestId('social-window-error')).textContent).toContain('Xiaohongshu: Google Chrome is not on this computer');
  });

  it('a platform left out says why in its row and can be written all the same', async () => {
    open(ready({ posts: [post('n-1')], topics: [soil('en', { at: { x: { state: 'skipped', why: { code: 'left_out', params: { why: 'It needs its pictures.' } }, note_id: null } } })] }));
    expect(said(await screen.findByTestId('social-row-x'))).toContain('Left out: It needs its pictures.');
    await click('social-anyway-x');
    expect(api.make).toHaveBeenCalledWith({ topic_id: 'soil', channels: ['x'] });
  });
  it('a reason nobody knows is never shown as its code', async () => {
    open(ready({ posts: [post('n-1')], topics: [soil('en', { at: { x: { state: 'skipped', why: { code: 'some_new_code' }, note_id: null } } })] }));
    expect(said(await screen.findByTestId('social-row-x'))).not.toContain('some_new_code');
  });

  it('is written another way with the person\'s words, for that platform alone', async () => {
    open(ready());
    await screen.findByTestId('social-post');
    await click('social-another');
    expect(byId('social-another-go')).toBeDisabled();
    type('social-remark', ' start with the failure ');
    await click('social-another-go');
    expect(api.make).toHaveBeenCalledWith({ topic_id: 'soil', channels: ['xiaohongshu'], remark: 'start with the failure' });
    // the words stay until the new post is there, so that a failure can be tried again
    expect(byId('social-remark')).toHaveValue(' start with the failure ');
  });

  it('not today puts the topic off to tomorrow, not on this platform puts its post away; both have a way back', async () => {
    open(ready());
    await screen.findByTestId('social-post');
    await click('social-not-today');
    none('social-card');
    await act(async () => { fireEvent.click(byId('bots-undo')); });
    expect(api.topic).not.toHaveBeenCalled();
    await click('social-not-for');
    none('social-row-xiaohongshu');
    expect(byId('social-row-x')).toBeTruthy();
    await writeNow();
    expect(api.setState).toHaveBeenCalledWith('xiaohongshu', 'n-1', 'dropped', 'ready');
    await click('social-not-today');
    await writeNow();
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    expect(api.topic).toHaveBeenCalledWith('soil', { not_before: dateOf(tomorrow) });
  });

  it('says that its evidence changed, that it is too close to another, and what it rests on', async () => {
    open(ready({ posts: [post('n-1'), thread('t-1', { stale: true, alike: 'xiaohongshu' })] }), { channel: 'x' });
    expect((await screen.findByTestId('social-stale')).textContent).toContain('evidence was changed');
    expect(byId('social-alike').textContent).toContain('close to the one for Xiaohongshu');
    fireEvent.click(byId('social-see-blocks'));
    expect(byId('social-blocks').textContent).toContain('By August the three pots had 14, 13 and 9 tomatoes');
  });
});

describe('a post, as its readers see it', () => {
  it('keeps its line breaks, counts each text, and stores the whole thread when one is changed', async () => {
    open(ready({ posts: [thread('t-1')] }));
    await screen.findByTestId('social-thread');
    expect(byId('social-post-2')).toHaveValue(THREAD.en[2]);
    expect(byId('social-thread')).toHaveAttribute('data-thread');
    expect(said(byId('social-count-post-0'))).toBe('137/280');
    type('social-post-0', 'New soil:\n\n14 tomatoes');
    expect(said(byId('social-count-post-0'))).toBe('22/280');
    await act(async () => { fireEvent.blur(byId('social-post-0')); });
    expect(api.edit).toHaveBeenCalledWith('x', 't-1', { posts: ['New soil:\n\n14 tomatoes', THREAD.en[1], THREAD.en[2]], edited_at: null });
  });
  it('one that is too long is said while it is typed, and nothing of it is opened', async () => {
    open(ready({ posts: [thread('t-1')] }));
    await screen.findByTestId('social-thread');
    await click('social-go-x');
    vi.mocked(openExternal).mockClear();
    type('social-post-0', 'a'.repeat(281));
    expect(byId('social-problems').textContent).toContain('Text 1 is 281 long; at most 280 fit');
    expect(byId('social-open')).toBeDisabled();
    expect(byId('social-out')).toBeDisabled();
  });
  it('what is typed is stored before the window is opened', async () => {
    open(ready({ posts: [thread('t-1')] }));
    await screen.findByTestId('social-thread');
    await click('social-go-x');
    vi.mocked(openExternal).mockClear();
    type('social-post-0', 'Another beginning');
    await click('social-open');
    expect(api.edit.mock.invocationCallOrder[0]).toBeLessThan(vi.mocked(openExternal).mock.invocationCallOrder[0]);
    expect(changed['t-1'].posts?.[0]).toBe('Another beginning');
  });
  it('a post with something to fix leads there, not out', async () => {
    open(ready({ posts: [post('n-1', { problems: [{ code: 'banned', params: { word: 'miracle', where: 'body' } }] })] }));
    await screen.findByTestId('social-problems');
    expect(mains()).toEqual(['social-fix-xiaohongshu']);
    await click('social-fix-xiaohongshu');
    expect(document.activeElement?.textContent).toBe('Fix this before it goes out');
  });
  it('a change made elsewhere meanwhile sends nothing and loses nothing', async () => {
    const { qc } = open(ready({ posts: [thread('t-1')] }));
    await screen.findByTestId('social-thread');
    type('social-post-0', 'Mine');
    changed['t-1'] = { posts: ['Theirs', THREAD.en[1], THREAD.en[2]], edited_at: earlier() };
    await act(async () => { await qc.invalidateQueries(); });
    expect((await screen.findByTestId('social-conflict')).textContent).toContain('Theirs');
    expect(byId('social-post-0')).toHaveValue('Mine');
    await act(async () => { fireEvent.blur(byId('social-post-0')); });
    expect(api.edit).not.toHaveBeenCalled();
    await click('social-keep-mine');
    await waitFor(() => expect(api.edit).toHaveBeenCalled());
  });
});

describe('questions', () => {
  it('are answered where they stand: one is saved, all of them start the writing', async () => {
    open(ready({ topics: [soil(), asking()] }));
    const card = await screen.findByTestId('social-asks');
    expect(byId('bot-title').textContent).toBe('2 posts ready to publish, 1 topic waits for your answer');
    expect(card.compareDocumentPosition(byId('social-card')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(card).getAllByTestId('social-question')).toHaveLength(2);
    // both platforms have their post today: an answer is kept, and nothing is said to be written now
    type('social-answer-q1', 'Basil.');
    type('social-answer-q2', '7 weeks');
    expect(said(byId('social-answer-save'))).toBe('Save the answer');
    expect(card.textContent).toContain("Today's posts are made");
    cleanup();
    open(bot({ topics: [asking()] }));
    await screen.findByTestId('social-asks');
    type('social-answer-q1', '');
    type('social-answer-q2', '');
    expect(byId('social-answer-save')).toBeDisabled();
    type('social-answer-q1', 'Basil. It was gone by July.');
    expect(said(byId('social-answer-save'))).toBe('Save the answer');
    await click('social-answer-write');
    expect(api.answers).toHaveBeenLastCalledWith('mint', { q1: 'Basil. It was gone by July.' }, true);
    type('social-answer-q1', 'Basil.');
    type('social-answer-q2', '7 weeks');
    expect(said(byId('social-answer-save'))).toBe('Save and write it');
    await click('social-answer-save');
    expect(api.answers).toHaveBeenLastCalledWith('mint', { q1: 'Basil.', q2: '7 weeks' }, undefined);
    await waitFor(() => expect(byId('social-answer-q1')).toHaveValue(''));
  });
  it('an answer that was refused stays in its box', async () => {
    api.answers.mockRejectedValue(refusal(409, { code: 'state' }));
    open(bot({ topics: [asking()] }));
    await screen.findByTestId('social-asks');
    type('social-answer-q1', 'Basil.');
    await click('social-answer-save');
    expect((await screen.findByTestId('social-answer-problem')).textContent).toContain('It changed a moment ago');
    expect(byId('social-answer-q1')).toHaveValue('Basil.');
  });
});

describe('the states of the day', () => {
  it('a run says which platform is at which step', async () => {
    const going = run({ ended_at: null, result: null, step: 'channels', channels: { xiaohongshu: { step: 'pages', result: null, reason: null, note_id: null }, x: { step: 'done', result: 'failed', reason: { code: 'session_failed', params: { step: 'review', detail: '' } }, note_id: null } } });
    open(bot({ topics: [soil('en', { at: {} })], run: going }));
    expect(said(await screen.findByTestId('social-run-xiaohongshu'))).toBe('Xiaohongshupictures are being drawn');
    expect(said(byId('social-run-x'))).toContain('not written');
    expect(byId('publish-step-channels')).toHaveAttribute('data-state', 'now');
    cleanup();
    // one is ready while the other is still written: it is one card
    open(bot({ topics: [soil('en', { at: {} })], posts: [thread('t-1')], run: going }));
    await screen.findByTestId('social-card');
    none('social-run');
    expect(said(byId('social-row-xiaohongshu'))).toContain('pictures are being drawn');
    expect(mains()).toEqual(['social-go-x']);
  });
  it('a day with nothing says why, and what is written next can be written now', async () => {
    open(bot({ topics: [topic('t')], run: run({ topic_id: null, result: 'nothing', reason: { code: 'no_material' } }) }));
    expect((await screen.findByTestId('social-nothing')).textContent).toContain('No material to write from');
    expect(byId('social-next-up').textContent).toContain('Topic t');
    await click('social-make');
    expect(api.make).toHaveBeenCalledWith({ topic_id: 't', channels: ['xiaohongshu', 'x'] });
  });
  it('a run that failed is tried again as it was: its platforms and the person\'s words', async () => {
    const failed = run({ by: 'person', result: 'failed', reason: { code: 'interrupted' }, channels: { x: { step: 'writing', result: null, reason: null, note_id: null } } });
    open(ready({ posts: [thread('t-1')], run: failed }));
    await screen.findByTestId('social-thread');
    await click('social-another');
    type('social-remark', 'start with the failure');
    await click('social-trouble-action');
    expect(api.make).toHaveBeenCalledWith({ topic_id: 'soil', channels: ['x'], remark: 'start with the failure' });
  });
  it('what the plan left out is not written when the rest is tried again', async () => {
    const row = (result: 'failed' | 'skipped') => ({ step: 'done' as const, result, reason: { code: result === 'failed' ? 'interrupted' : 'left_out', params: { why: 'No case.' } }, note_id: null });
    open(ready({ posts: [], topics: [soil('en', { at: {} })], run: run({ result: 'failed', reason: { code: 'interrupted' }, channels: { xiaohongshu: row('failed'), x: row('skipped') } }) }));
    await click((await screen.findAllByRole('button', { name: /try again/i }))[0].dataset.testid!);
    expect(api.make).toHaveBeenCalledWith({ topic_id: 'soil', channels: ['xiaohongshu'] });
  });
  const sentBack = (...ids: string[]) => ({ result: 'nothing' as const, reason: { code: 'score_low', params: { score: 6, min: 7, why: 'Thin.' } }, channels: Object.fromEntries(ids.map((id) => [id, {
    step: 'done' as const, result: 'rejected' as const, reason: { code: 'score_low', params: { score: 6, min: 7, why: 'Thin.' } }, note_id: `rej-${id}` }])) });
  const low = (id: string) => (id === 'x' ? thread : post)(`rej-${id}`, { state: 'rejected', score: 6 });
  it('a post below the bar stands on Today with its score and why; it is read there and can be taken all the same', async () => {
    open(bot({ topics: [soil('en', { at: {} })], posts: [low('x'), low('xiaohongshu')], run: run(sentBack('xiaohongshu', 'x')) }));
    expect((await screen.findByTestId('social-nothing')).textContent).toContain('The review sent back what was written today');
    expect([said(byId('social-row-xiaohongshu')), said(byId('social-row-x'))]).toEqual([expect.stringContaining('gave it 6 of 10; your bar is 7'), expect.stringContaining('gave it 6 of 10; your bar is 7')]);
    expect(byId('social-sent-back').textContent).toContain('Thin.');
    fireEvent.click(byId('social-pick-x'));
    expect(await within(byId('social-sent-back')).findByTestId('social-post-0')).toHaveAttribute('readonly');
    await click('social-again-x');
    expect(api.make).toHaveBeenCalledWith({ topic_id: 'soil', channels: ['x'] });
    await click('social-take-anyway');
    expect(api.setState).toHaveBeenCalledExactlyOnceWith('x', 'rej-x', 'ready', 'rejected');
  });
  it('it counts as something to decide, also the day after', async () => {
    const day = new Date(Date.now() - 86_400_000).toISOString();
    open(bot({ topics: [soil('en', { at: {} })], posts: [low('x')], run: run({ ...sentBack('x'), started_at: day, ended_at: day }) }));
    await screen.findByTestId('social-sent-back');
    expect(byId('bot-title').textContent).toBe('1 post below your bar waits for your decision');
  });
  it('a rewrite that failed before its platform had a turn is tried again as it was asked for', async () => {
    open(bot({ topics: [soil()], posts: [thread('t-1')], run: run({ by: 'person', result: 'failed', reason: { code: 'interrupted' }, channels: {}, asked: { channels: ['x'], remark: 'shorter' } }) }));
    await click((await screen.findByTestId('social-trouble-action')).dataset.testid!);
    expect(api.make).toHaveBeenCalledWith({ topic_id: 'soil', channels: ['x'], remark: 'shorter' });
  });
  it('it stands beside other cards, and beside the one of its topic that is ready', async () => {
    open(bot({ topics: [soil('en', { at: {} }), topic('other')], posts: [post('n-2', { topic_id: 'other' }), low('x')], run: run(sentBack('x')) }));
    await waitFor(() => expect(screen.getAllByTestId('social-card')).toHaveLength(2));
    none('social-nothing');
    cleanup();
    open(bot({ topics: [soil('en', { at: {} })], posts: [post('n-1'), low('x')], run: run({ ...sentBack('x'), result: 'made', reason: null }) }));
    await screen.findByTestId('social-post');
    expect(screen.getAllByTestId('social-card')).toHaveLength(1);
    fireEvent.click(byId('social-look-x'));
    expect(byId('social-sent-back').textContent).toContain('Thin.');
  });
  it.each([undefined, 'x'])('the card being read stays open when another topic becomes ready (link: %s)', async (channel) => {
    const { qc } = open(ready({ topics: [soil(), topic('new')], posts: [thread('t-1')] }), { channel });
    await screen.findByTestId('social-thread');
    state = { ...state, posts: [...state.posts, thread('n-9', { topic_id: 'new', made_at: new Date().toISOString() })] };
    await act(async () => { await qc.invalidateQueries(); });
    expect((await screen.findByTestId('social-card-shut')).dataset.itemId).toBe('new');
    expect(byId('social-card').dataset.itemId).toBe('soil');
  });
  it('nobody set it up: two steps, and nothing goes before a subject and a folder are named', async () => {
    open(bot({ set_up: false, settings: null, channels: [pictures({ set_up: false, settings: null }), texts({ set_up: false, settings: null })] }));
    await screen.findByTestId('social-set-up-form');
    expect(byId('social-set-up-next')).toBeDisabled();
    type('publish-line-name-0', 'Balcony');
    type('publish-type-folder', '/home/me/notes');
    fireEvent.click(byId('publish-type-folder-go'));
    await click('social-set-up-next');
    fireEvent.click(byId('social-first-x'));
    fireEvent.click(byId('social-day-6'));
    await click('social-set-up-save');
    const [shared, channels] = api.setUp.mock.calls[0];
    expect(shared).toMatchObject({ lines: [{ name: 'Balcony' }], sources: [{ path: '/home/me/notes', pattern: '*.md' }], links: [], stance: '' });
    expect(channels).toEqual({ x: { on: true, days: [0, 1, 2, 3, 4, 5], reader: '', voice: '', language: 'en', account: '', window: false } });
  });
  it('a set-up that is refused says so at its field', async () => {
    api.setUp.mockRejectedValue(refusal(422, { code: 'invalid', field: 'sources[0].path' }));
    open(bot({ set_up: false, settings: null }));
    await screen.findByTestId('social-set-up-form');
    type('publish-line-name-0', 'Balcony');
    type('publish-type-folder', '/');
    fireEvent.click(byId('publish-type-folder-go'));
    await click('social-set-up-next');
    expect(byId('social-set-up-save')).toBeDisabled();      // no platform is chosen for the person
    await click('social-first-x');
    await click('social-set-up-save');
    expect((await screen.findByTestId('social-refused')).textContent).toContain('A folder cannot be used');
    expect(byId('social-set-up-form').dataset.step).toBe('1');
  });
  it('what an older Bot kept is brought over first, and a failure can be tried again', async () => {
    open(bot({ set_up: false, moved: 'moving' }));
    await screen.findByTestId('social-moving');
    none('social-set-up');
    cleanup();
    open(bot({ set_up: false, moved: 'failed' }));
    await click((await screen.findByTestId('social-move')).dataset.testid!);
    expect(api.move).toHaveBeenCalled();
  });
  it('one that was brought over says once that it goes out by hand now', async () => {
    open(ready({ posts: [post('n-1', { core_version: null, blocks: undefined })] }));
    expect((await screen.findByTestId('social-by-hand-now')).textContent).toContain('Xiaohongshu posts now go out by hand');
    await click('social-by-hand-read');
    none('social-by-hand-now');
    cleanup();
    openBots({ target: { bot: 'social' } });
    await screen.findByTestId('social-card');
    none('social-by-hand-now');
  });
  it('where it does not run nothing can be pressed', async () => {
    open(ready({ here: false, topics: [soil(), asking()] }));
    expect((await screen.findByTestId('social-not-here')).textContent).toContain('on your own computer');
    for (const id of ['social-go-xiaohongshu', 'social-go-x', 'social-not-today', 'social-ask-later']) expect(byId(id)).toBeDisabled();
  });
});

describe('topics', () => {
  const topics = async (s: SocialBot) => { open(s); await click((await screen.findByTestId('social-view-topics')).dataset.testid!); };
  const openTopic = (id: string) => fireEvent.click(document.querySelector(`[data-testid="social-topic"][data-item-id="${id}"] button`)!);
  it('twenty stand in their order: the next one, the one that waits, the others', async () => {
    await topics(bot({ topics: twenty() }));
    expect(byId('bot-title').textContent).toBe('20 topics to write');
    expect(within(byId('social-topics-next')).getAllByTestId('social-topic')).toHaveLength(1);
    expect(within(byId('social-topics-waits')).getAllByTestId('social-topic')).toHaveLength(1);
    expect(within(byId('social-topics-open')).getAllByTestId('social-topic')).toHaveLength(18);
    fireEvent.click(byId('social-line-soil'));
    expect(within(byId('social-topics-open')).getAllByTestId('social-topic').length).toBeLessThan(8);
  });
  it('a topic is written for the platforms that are ticked', async () => {
    await topics(bot({ topics: [topic('a'), topic('b')] }));
    openTopic('b');
    fireEvent.click(byId('social-for-x'));
    await waitFor(() => expect(api.topic).toHaveBeenCalledWith('b', { channels: ['xiaohongshu'] }));
    await click('social-topic-next');
    expect(api.topic).toHaveBeenLastCalledWith('b', { next: true });
    await click('social-topic-now');
    expect(api.make).toHaveBeenCalledWith({ topic_id: 'b', channels: ['xiaohongshu', 'x'] });
  });
  it('the last platform cannot be unticked, and ticking all again is every platform', async () => {
    await topics(bot({ topics: [topic('a', { channels: ['x'] })] }));
    openTopic('a');
    expect(byId('social-for-x')).toBeDisabled();
    fireEvent.click(byId('social-for-xiaohongshu'));
    await waitFor(() => expect(api.topic).toHaveBeenCalledWith('a', { channels: null }));
  });
  it('one that came to nothing on a platform can be written there again', async () => {
    await topics(bot({ topics: [topic('a', { at: { x: { state: 'dropped', why: { code: 'sources_dont_carry', params: { why: 'Too thin.' } }, note_id: null }, xiaohongshu: { state: 'written', why: null, note_id: null } } })] }));
    fireEvent.click(byId('bot-rest-written'));
    openTopic('a');
    await click('social-topic-anyway-x');
    expect(api.make).toHaveBeenCalledWith({ topic_id: 'a', channels: ['x'] });
  });
  it('each piece keeps its own words while another is changed, added or taken out', async () => {
    await topics(bot({ topics: [topic('a', { core: { version: 1, made_at: earlier(), blocks: blocks() } })] }));
    openTopic('a');
    fireEvent.click(screen.getAllByTestId('social-piece-edit')[0]);
    fireEvent.change(screen.getByTestId('social-evidence-text'), { target: { value: 'First, changed' } });
    fireEvent.click(byId('social-evidence-add'));
    fireEvent.change(screen.getAllByTestId('social-evidence-text')[1], { target: { value: 'A new piece' } });
    await act(async () => { fireEvent.click(screen.getAllByTestId('social-piece-out')[0]); });
    expect(screen.getAllByTestId('social-evidence-text').map((x) => (x as HTMLTextAreaElement).value)).toEqual(['First, changed', 'A new piece']);
  });
  it('evidence is changed under its version; one changed elsewhere is said and nothing is lost', async () => {
    const core = { version: 3, made_at: earlier(), blocks: blocks() };
    await topics(bot({ topics: [topic('a', { core })] }));
    openTopic('a');
    expect(said(screen.getAllByTestId('social-piece')[0])).toContain('only yours');
    api.core.mockRejectedValueOnce(refusal(409, { code: 'edited' }));
    fireEvent.click(screen.getAllByTestId('social-piece-edit')[0]);
    type('social-evidence-text', 'By August 15, 13 and 9');
    await click('social-evidence-save');
    expect((await screen.findByTestId('social-evidence-problem')).textContent).toContain('changed elsewhere');
    expect(byId('social-evidence-text')).toHaveValue('By August 15, 13 and 9');
    await click('social-evidence-save');
    expect(api.core).toHaveBeenLastCalledWith('a', 3, [{ ...core.blocks[0], text: 'By August 15, 13 and 9', from: 'person' }, ...core.blocks.slice(1)]);
    await waitFor(() => none('social-evidence-form'));
    await click('social-evidence-add');
    type('social-evidence-text', 'A fourth pot');
    await click('social-evidence-save');
    expect(api.core.mock.calls.at(-1)?.[2].at(-1)).toEqual({ kind: 'number', text: 'A fourth pot', holds_when: '', from: 'person' });
  });
});

describe('published', () => {
  const show = async () => { open(bot({ topics: twenty(), posts: published() })); await click((await screen.findByTestId('social-view-published')).dataset.testid!); await screen.findByTestId('social-comments'); };
  it('a topic has its posts under it, and what nobody knows is a dash, never 0, and what the platform has no number for is empty', async () => {
    await show();
    const first = screen.getAllByTestId('social-published-topic')[0];
    expect(within(first).getAllByTestId('social-published-post')).toHaveLength(2);
    const cells = [...within(first).getAllByTestId('social-published-post')[1].querySelectorAll('[data-col]')].map((x) => [x.getAttribute('data-col'), x.lastChild?.textContent]);
    expect(cells).toEqual([['shown', '5,320'], ['views', undefined], ['likes', '48'], ['collects', '–'], ['comments', '7'], ['follows', undefined]]);
  });
  it('a comment has points with their sources, and nothing copies a reply', async () => {
    await show();
    expect(byId('social-points').textContent).toContain('About five for a 20 cm potsoil/tests.md');
    expect(byId('bots-work').textContent).not.toMatch(/copy/i);
    expect(byId('bots-work').querySelector('textarea')).toBeNull();
    await click('social-comment-answered');
    await writeNow();
    expect(api.comment.mock.calls.map((c) => c.slice(0, 3))).toEqual([['xiaohongshu', 'c-1', { state: 'answered' }], ['xiaohongshu', 'c-2', { state: 'answered' }]]);
  });
  it('what the review sent back can still go out, on Today', async () => {
    await show();
    fireEvent.click(byId('bot-rest-rejected'));
    fireEvent.click(within(byId('bot-line-rej-1')).getAllByRole('button')[0]);
    expect(byId('social-why-back').textContent).toContain('One trial');
    await click('social-still');
    expect(api.setState).toHaveBeenCalledWith('xiaohongshu', 'rej-1', 'ready', 'rejected');
    await waitFor(() => expect(byId('social-view-today')).toHaveAttribute('aria-selected', 'true'));
  });
  it('a post opens with its numbers and as it went out, and nothing in it can be typed into', async () => {
    await show();
    fireEvent.click(screen.getAllByTestId('social-published-post')[1]);
    await screen.findByTestId('social-post-page');
    await screen.findByTestId('social-thread');
    expect(byId('social-post-0')).toHaveAttribute('readonly');
    expect(byId('publish-screenshot')).toBeEnabled();
    fireEvent.keyDown(window, { key: 'Escape' });
    await screen.findByTestId('social-published');
  });
  it('a post that is out for longer than the list goes back is opened from its platform', async () => {
    const [old, ...rest] = published();
    open(bot({ topics: twenty(), posts: rest.filter((p) => p.topic_id !== old.topic_id) }));
    await click((await screen.findByTestId('social-view-published')).dataset.testid!);
    fireEvent.click(await screen.findByTestId('bot-rest-older'));
    fireEvent.click(document.querySelector(`[data-testid="social-published-post"][data-item-id="${old.id}"]`)!);
    expect((await screen.findByTestId('social-post-page')).textContent).toContain('2,140');
  });
});

describe('settings', () => {
  it('a new platform is turned on there; a window only by its own switch, which says why it is off', async () => {
    api.saveChannel.mockImplementation(async (id: string, s: never) => { state = { ...state, channels: state.channels.map((c) => (c.id === id ? { ...c, set_up: true, settings: s } : c)) }; });
    open(ready({ channels: [pictures(), texts({ set_up: false, settings: null })] }), { tab: 'settings' });
    fireEvent.click(await screen.findByTestId('social-on-x'));
    await waitFor(() => expect(api.saveChannel).toHaveBeenCalledWith('x', { on: true, days: [0, 1, 2, 3, 4, 5, 6], reader: '', voice: '', language: 'en', account: '', window: false }));
    fireEvent.click(byId('social-channel-open-xiaohongshu'));
    expect(byId('social-channel-xiaohongshu').textContent).toContain('hidden as "AI hosting" though they pressed publish themselves');
    none('social-rules-xiaohongshu');
    fireEvent.click(byId('social-rules-open-xiaohongshu'));
    expect(byId('social-rules-xiaohongshu').textContent).toContain('No links and no contact details in the text.checked 2026-12-29');
    fireEvent.click(byId('social-set-window-xiaohongshu'));
    await waitFor(() => expect(api.saveChannel).toHaveBeenLastCalledWith('xiaohongshu', { ...own({ language: 'zh', reader: 'People who grow vegetables on a balcony for the first time' }), window: true }));
    fireEvent.click(byId('social-channel-open-x'));
    none('social-set-window-x');
  });
  it('what is shared is saved whole; a refusal stands at its field with what was typed', async () => {
    api.saveShared.mockRejectedValue(refusal(422, { code: 'invalid', field: 'links[0]' }));
    open(ready(), { tab: 'settings' });
    fireEvent.click(await screen.findByTestId('publish-change-links'));
    type('social-add-link', 'ftp://x');
    fireEvent.blur(byId('social-add-link'));
    expect((await screen.findByTestId('social-refused')).textContent).toContain('A link has to begin with https://');
    expect(api.saveShared.mock.calls[0][0]).toMatchObject({ links: ['https://garden.example/log', 'ftp://x'], at: '12:00' });
  });
});

describe('from elsewhere', () => {
  it('a link opens the row of its platform, each time it is pressed', async () => {
    const { rerender } = open(ready(), { channel: 'x' });
    await waitFor(() => expect(byId('social-pick-x')).toHaveAttribute('aria-pressed', 'true'));
    fireEvent.click(byId('social-pick-xiaohongshu'));
    expect(byId('social-pick-xiaohongshu')).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(byId('social-view-topics'));
    rerender({ target: { bot: 'social', channel: 'x' } });
    await waitFor(() => expect(byId('social-pick-x')).toHaveAttribute('aria-pressed', 'true'));
  });
  it('a Bot that is a channel of this one now opens it there', async () => {
    state = ready();
    const { bots } = serve({ roster: [ROW] });
    bots.roster.mockImplementation(async () => ({ bots: [ROW], channels_readable: true, former: { x: 'social' } }));
    openBots({ target: { bot: 'x' } });
    await waitFor(() => expect(byId('social-pick-x')).toHaveAttribute('aria-pressed', 'true'));
  });
  it('its row in the list says what waits', () => {
    const says = (status_params: object) => line({ ...ROW, status_params } as never, i18n.t);
    expect([says({ ready: 2, questions: 1 }), says({ today: 'writing' }), says({ moved: 'failed' }), says({}), says({ today: 'new' })]).toEqual(['2 posts ready · 1 question for you', 'Writing', 'Not brought over yet', '', '']);
  });
});

describe.each<Lang>(['en', 'zh'])('the words (%s)', (lang) => {
  const NEVER = lang === 'en' ? /\b(channel|note|core|block)s?\b/i : /渠道|频道|笔记(?!含AI)|核心|区块|积木/;
  it('no word of the inside, and no key, stands in any view', async () => {
    await i18n.changeLanguage(lang);
    api.channel.mockImplementation(async () => onePlatform(lang));
    const all = bot({ channels: [pictures(), texts({ settings: null, set_up: false })], topics: [soil(lang, { at: { x: { state: 'dropped', why: null, note_id: null } } }), ...twenty(lang)], posts: [post('n-1', { core_version: null }, lang), ...published(lang)] }, lang);
    const heard: string[] = [];
    const listen = () => { const w = byId('bots-work'); heard.push(said(w), ...[...w.querySelectorAll('[title], [aria-label], [placeholder]')].flatMap((e) => ['title', 'aria-label', 'placeholder'].map((a) => e.getAttribute(a) ?? ''))); };
    open(all);
    await screen.findByTestId('social-post');
    await click('social-go-xiaohongshu');
    listen();
    await click('social-view-topics');
    for (const id of ['mint', 't-0']) { fireEvent.click(document.querySelector(`[data-testid="social-topic"][data-item-id="${id}"] button`)!); listen(); }
    await click('social-view-published');
    await screen.findByTestId('social-comments');
    listen();
    fireEvent.click(screen.getAllByTestId('social-published-post')[0]);
    await screen.findByTestId('publish-numbers');
    listen();
    fireEvent.click(byId('bots-gear'));
    fireEvent.click(await screen.findByTestId('social-channel-open-xiaohongshu'));
    listen();
    cleanup();
    open(bot({ set_up: false, settings: null }, lang));
    await screen.findByTestId('social-set-up-form');
    listen();
    cleanup();
    open(bot({ topics: twenty(lang) }, lang));
    await screen.findByTestId('social-nothing');
    listen();
    expect(heard.length).toBeGreaterThan(100);
    expect(heard.filter((x) => /\bui\.\w+\./.test(x))).toEqual([]);
    expect(heard.map((x) => x.replace(/\S*\/\S*/g, '').replace('I kept notes for a year', '')).flatMap((x) => { const at = x.search(NEVER); return at < 0 ? [] : [x.slice(Math.max(0, at - 30), at + 30)]; })).toEqual([]);
  });
});
