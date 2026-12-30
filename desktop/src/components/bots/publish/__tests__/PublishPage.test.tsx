/**
 * The publishing Bot's page (docs/design/2026-12-29-publishing-bot.md).
 *
 * Invariants under test:
 *   - one card says what is to be done now; every state of the window, of a note being written and
 *     of a day without a note says so in words;
 *   - what is typed is saved when the field is left and before an upload, only what was changed;
 *     a change made elsewhere is said, sends nothing and loses nothing;
 *   - an upload with a problem cannot be pressed and names each; the page never says "published"
 *     by itself;
 *   - "no data yet" and an unknown number are never 0; numbers read from a screenshot are saved
 *     only after the person confirmed them;
 *   - putting away has a way back; comments that say the same go together; a copied reply is not
 *     an answered one; what a chat gets is never sent and names the note's command;
 *   - nothing here is counted on the Bots key; settings are sent whole and a refusal stands at
 *     its field; a Bot is set up from the "add" page, with one sign-in after it.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../../../services/api';
import { socialService, type Note, type SocialPage } from '../../../../services/social';
import { overlayQuery } from '../../../layout/overlayQueries';
import i18n from '../../../../i18n';
import { publishes } from '../../roster';
import { copyToClipboard } from '../../../../utils/clipboard';
import { openBots, row, said, serve, writeNow } from '../../__tests__/harness';
import { BODY, ago, comment, finding, full, note, page, readsOfPub1, run, topic, whole, window_ } from './fixtures';

vi.mock('../../../../utils/clipboard', () => ({ copyToClipboard: vi.fn(async () => true) }));
const byId = (id: string) => screen.getByTestId(id);
const none = (id: string) => expect(screen.queryByTestId(id)).toBeNull();
const refusal = (status: number, detail: unknown) => new ApiError({ code: 'X', message: 'why', status, data: { detail } } as never, status);

type Spies = { [K in keyof typeof socialService]: ReturnType<typeof vi.fn> };
let api: Spies;
let state: SocialPage;
let notes: Record<string, Partial<Note>>;
beforeEach(() => {
  notes = {};
  api = Object.fromEntries(Object.keys(socialService).map((k) => [k, vi.spyOn(socialService as unknown as Record<string, () => Promise<unknown>>, k).mockResolvedValue(undefined)])) as unknown as Spies;
  api.page.mockImplementation(async () => state);
  api.note.mockImplementation(async (_p: string, id: string) => ({ ...whole(state.notes.find((n) => n.id === id)!), ...notes[id] }));
  // what is saved is what the next read answers
  api.edit.mockImplementation(async (_p: string, id: string, { edited_at: _at, ...changed }: Partial<Note>) => { notes[id] = { ...notes[id], ...changed }; });
  api.saveSettings.mockImplementation(async (_p: string, settings: SocialPage['settings']) => { state = { ...state, settings }; });
});
afterEach(() => { vi.useRealTimers(); cleanup(); vi.restoreAllMocks(); });

const ROW = row('xiaohongshu', { kind: 'channel', group: 'external', name: undefined, status_params: { ready: 1, uploading: 0, comments: 2, today: 'open' } });
const open = (s: SocialPage, tab?: 'settings') => {
  state = s;
  const services = serve({ roster: [ROW] });
  return { ...services, ...openBots({ target: { bot: 'xiaohongshu', tab } }) };
};
const only = (...rows: SocialPage['notes']) => page({ notes: rows });
const type = (id: string, value: string) => fireEvent.change(byId(id), { target: { value } });
/** Typed, and the field left. */
const change = (id: string, value: string) => { type(id, value); fireEvent.blur(byId(id)); };

describe('the one card, by state', () => {
  const uploading = note('n-1', { state: 'uploading' });
  it.each<[string, SocialPage, string, string]>([
    ['a note to look at', only(note('n-1')), 'publish-note', '1 post ready to publish'],
    ['the window, up to the person', { ...only(uploading), window: window_('publish') }, 'publish-window', 'Ready in Chrome, waiting for you to publish'],
    ['the window waiting for a sign-in', { ...only(uploading), window: window_('sign_in') }, 'publish-window', 'First sign in to Xiaohongshu'],
    ['writing now', page({ run: run({ ended_at: null, result: null, step: 'review' }) }), 'publish-writing', 'being written'],
    ['just published', only(note('n-1', { state: 'published', published_at: new Date().toISOString(), published_by: 'person' })), 'publish-just-published', 'is out'],
    ['a note that did not pass', page({ run: run({ result: 'rejected', reason: { code: 'score_low', params: { score: 6, min: 8, why: 'Thin.' } } }) }), 'publish-nothing', 'Nothing was good enough, so nothing goes out today'],
    ['nothing yet', page(), 'publish-nothing', 'No post is written yet today'],
  ])('%s', async (_name, s, card, words) => {
    open(s);
    await screen.findByTestId(card);
    await waitFor(() => expect(byId('bots-work').textContent).toContain(words));
    for (const other of ['publish-note', 'publish-window', 'publish-writing', 'publish-just-published', 'publish-nothing']) if (other !== card) none(other);
  });

  it('says where the writing is', async () => {
    open(page({ run: run({ ended_at: null, result: null, step: 'review' }) }));
    await screen.findByTestId('publish-steps');
    expect(['material', 'writing', 'review', 'pages'].map((s) => byId(`publish-step-${s}`).getAttribute('data-state'))).toEqual(['done', 'done', 'now', 'todo']);
  });

  it('a control left to the person is named, with the words to copy', async () => {
    const w = window_('publish');
    open({ ...only(uploading), window: { ...w, steps: w.steps.map((s) => (s.id === 'fill' ? { ...s, state: 'person', what: '话题、笔记含AI合成内容' } : s)) } });
    expect((await screen.findByTestId('publish-step-fill')).textContent).toContain('Yours to do by hand: 话题、笔记含AI合成内容');
    expect(byId('publish-step-fill')).toHaveAttribute('data-yours');
    expect(byId('bot-title').textContent).toBe('First fill in 话题、笔记含AI合成内容 in the window, then publish');
    none('publish-copy-title');
    await waitFor(() => expect(byId('publish-copy-tags')).toBeEnabled());
    fireEvent.click(byId('publish-copy-tags'));
    expect(copyToClipboard).toHaveBeenLastCalledWith('#balcony #gardening #soil #beginners');
  });

  it('files the window could not add are asked for, and are not taken for a window that opens', async () => {
    const w = window_('upload');
    open({ ...only(uploading), window: { ...w, steps: w.steps.map((s) => (s.id === 'upload' ? { ...s, state: 'person', what: '上传图片' } : s)) } });
    expect((await screen.findByTestId('publish-step-upload')).textContent).toContain('Yours to do by hand: 上传图片');
    expect(byId('bot-title').textContent).toBe('Add the pages or the film in the window. The rest is filled in after that.');
    expect(byId('publish-front')).toHaveAttribute('data-main');
  });

  it('a file that was set aside is said by its name', async () => {
    open({ ...page(), set_aside: ['topics.json.corrupt-1'] });
    expect((await screen.findByTestId('publish-set-aside')).textContent).toContain('1 file could not be read. It was renamed and kept: topics.json.corrupt-1');
  });

  it.each([['fill', 'The window is being filled in. Leave it alone for a moment.'], [null, 'The window is opening']] as const)('while it works (%s) nothing calls for a click in the window', async (at, head) => {
    open({ ...only(uploading), window: at ? window_(at) : window_(null, { open: true, steps: [] }) });
    await screen.findByTestId('publish-window');
    expect(byId('bot-title').textContent).toBe(head);
    expect(byId('publish-front')).not.toHaveAttribute('data-main');
    expect(document.querySelector('[data-yours]')).toBeNull();
  });

  it('a sign-in is a step only when it is asked for; the person\'s turn is marked', async () => {
    open({ ...only(uploading), window: window_('choose') });
    await screen.findByTestId('publish-window');
    none('publish-step-sign_in');
    expect([...document.querySelectorAll('[data-yours]')].map((x) => x.getAttribute('data-testid'))).toEqual(['publish-step-choose']);
    expect(byId('publish-step-upload').textContent).toContain('Upload 6 pages');
    cleanup();
    open({ ...only(uploading), window: window_('sign_in') });
    expect(await screen.findByTestId('publish-step-sign_in')).toHaveAttribute('data-yours');
  });

  it('what the review sent back stands under the day without a post, once, with its score and why', async () => {
    open(full({ notes: full().notes.filter((n) => n.id !== 'n-1'), run: run({ result: 'rejected', note_ids: ['rej-1'], reason: { code: 'score_low', params: {} } }) }));
    const row = await screen.findByTestId('publish-sent-back-note');
    expect(row.textContent).toContain('6 points · One trial does not carry a "must".');
    none('bot-rest-rejected');
    fireEvent.click(within(row).getAllByRole('button')[0]);
    fireEvent.click(byId('publish-read-it'));
    await waitFor(() => expect(row.textContent).toContain('a third is enough'));
    fireEvent.click(byId('publish-still'));
    await waitFor(() => expect(api.setState).toHaveBeenCalledWith('xiaohongshu', 'rej-1', 'ready', 'rejected'));
    await waitFor(() => expect(byId('publish-make')).toBeEnabled());
    fireEvent.click(byId('publish-make'));      // "write it again" starts from its topic
    await waitFor(() => expect(api.make).toHaveBeenCalledWith('xiaohongshu', 'topic-9'));
  });

  it('"pick a topic" goes to the topics', async () => {
    open(page({ topics: [topic('t-a')] }));
    fireEvent.click(await screen.findByTestId('publish-pick-topic'));
    expect(document.activeElement).toBe(byId('publish-topics'));
  });

  it('what a note rests on and what the review changed open in place', async () => {
    open(only(note('n-1')));
    fireEvent.click(await screen.findByTestId('publish-see-review'));
    expect(byId('publish-review').textContent).toContain('The notes only cover tomatoes and peppers');
    fireEvent.click(byId('publish-see-sources'));
    expect(byId('publish-sources').textContent).toContain('Soil log 2025');
    none('publish-review');
  });

  it('the line under the title: when it was made and its score; with comments, what went out lately', async () => {
    open(only(note('n-1')));
    await waitFor(() => expect(byId('bots-work').querySelector('.bt-head p')!.textContent).toMatch(/^Made today \d\d:\d\d · independent review 8\/10$/));
    cleanup();
    open(full());
    await waitFor(() => expect(byId('bot-title').textContent).toBe('1 post ready to publish, 2 comments worth answering'));
    expect(byId('bots-work').querySelector('.bt-head p')!.textContent).toBe('5 posts in the last 30 days');
  });

  it('before its hour a day is not one without a post; after it no past hour is promised', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 5, 10, 9) });
    open(page());
    await waitFor(() => expect(byId('bot-title').textContent).toBe('Today\'s post is written at 12:00'));
    cleanup();
    vi.setSystemTime(new Date(2026, 5, 10, 15));
    open(page());
    await waitFor(() => expect(byId('publish-next-up').textContent).toContain('tomorrow at 12:00'));
    expect(byId('bot-title').textContent).toBe('No post today');
  });

  it('a page opens large, to be proofread, and Escape closes only that', async () => {
    open(only(note('n-1')));
    fireEvent.click(await screen.findByTestId('publish-next'));
    fireEvent.click(byId('publish-enlarge'));
    fireEvent.click(byId('publish-large-next'));
    expect(byId('publish-large').querySelector('img')!.getAttribute('src')).toContain('/pages/3?');
    fireEvent.keyDown(document.body, { key: 'Escape' });
    none('publish-large');
    expect(byId('publish-note')).toBeTruthy();
  });

  it('only the person says it is published, or not now', async () => {
    open({ ...only(uploading), window: window_('publish') });
    fireEvent.click(await screen.findByTestId('publish-later'));
    await waitFor(() => expect(api.setState).toHaveBeenCalledWith('xiaohongshu', 'n-1', 'ready', 'uploading'));
    await waitFor(() => expect(byId('publish-done')).toBeEnabled());
    fireEvent.click(byId('publish-done'));
    await waitFor(() => expect(api.setState).toHaveBeenLastCalledWith('xiaohongshu', 'n-1', 'published', 'uploading'));
  });

  it.each([['closed_early', 'nothing is lost'], ['no_chrome', 'Install it']])('window error %s stands over the note', async (code, words) => {
    open({ ...only(note('n-1')), window: window_(null, { error: { code } }) });
    expect((await screen.findByTestId('publish-window-error')).textContent).toContain(words);
    expect(!!screen.queryByTestId('publish-get-chrome')).toBe(code === 'no_chrome');
  });

  it('a window closed too early is no news once its note is out', async () => {
    open({ ...only(note('n-1', { state: 'published', published_at: ago(0) })), window: window_(null, { error: { code: 'closed_early' } }) });
    await screen.findByTestId('publish-published');
    none('publish-window-error');
  });

  it('that the window went away is said without a post when it held none, and not once the post is out', async () => {
    open({ ...full(), window: window_(null, { for: 'read', note_id: null, error: { code: 'closed_early' } }) });
    expect((await screen.findByTestId('publish-window-error')).textContent).toContain('before the numbers were read');
    cleanup();
    open({ ...only(note('n-1', { state: 'published', published_at: ago(0) })), window: window_(null, { error: { code: 'crashed' } }) });
    await screen.findByTestId('publish-published');
    none('publish-window-error');
  });

  it('while the numbers are read the page says so', async () => {
    open(full({ window: window_('sign_in', { for: 'read', note_id: null, busy: true, steps: [{ id: 'sign_in', state: 'done' }] }) }));
    expect((await screen.findByTestId('publish-window-busy')).textContent).toContain('Reading your numbers page');
  });

  it('the post being read stays when another one is finished', async () => {
    const { qc } = open(only(note('n-1')));
    expect(await screen.findByTestId('publish-note')).toHaveAttribute('data-item-id', 'n-1');
    state = { ...state, notes: [note('n-2', { made_at: new Date(Date.now() + 1000).toISOString() }), ...state.notes] };
    await act(async () => { await qc.invalidateQueries({ queryKey: overlayQuery.socialPage('xiaohongshu').queryKey }); });
    expect(await screen.findByTestId('bot-rest-ready')).toBeTruthy();
    expect(byId('publish-note')).toHaveAttribute('data-item-id', 'n-1');
  });

  it('a page of numbers nobody can read offers the screenshot', async () => {
    open(full({ window: window_(null, { for: 'read', error: { code: 'page_changed' } }) }));
    expect((await screen.findByTestId('publish-unread')).textContent).toContain('no number was saved');
    fireEvent.click(screen.getAllByTestId('publish-row')[0]);
    expect(await screen.findByTestId('publish-screenshot')).toBeTruthy();
  });

  it('where the service does not run, all of it is there to read and nothing can be changed', async () => {
    open({ ...full(), here: false });
    expect(await screen.findByTestId('publish-not-here')).toBeTruthy();
    expect(await screen.findByTestId('publish-title')).toHaveAttribute('readonly');
    for (const id of ['publish-upload', 'publish-drop', 'publish-done', 'publish-chat', 'publish-own-topic', 'publish-update', 'publish-comment-ignore', 'publish-comment-topic']) expect(byId(id), id).toBeDisabled();
    for (const id of ['publish-topic-next', 'publish-topic-now', 'publish-topic-drop', 'publish-withdraw', 'publish-finding-yes']) screen.getAllByTestId(id).forEach((x) => expect(x, id).toBeDisabled());
    expect(screen.queryByText('Working')).toBeNull();
    cleanup();
    open({ ...page(), here: false }, 'settings');
    expect((await screen.findByTestId('publish-settings')).querySelectorAll('[data-testid^="publish-change-"], [data-testid="publish-add-line"]')).toHaveLength(0);
    expect(byId('publish-not-here')).toBeTruthy();
  });

  it('a page\'s words that stop the upload are said with their page, and by how much one is too long', async () => {
    open(only(note('n-1', { problems: [{ code: 'banned', params: { word: 'miracle', where: 'card', card: 3 } },
      { code: 'card_too_long', params: { card: 2, n: 27, max: 26 } }, { code: 'card_too_long', params: { card: 4 } }] })));
    expect([...(await screen.findByTestId('publish-problems')).querySelectorAll('li')].map((x) => said(x))).toEqual([
      'A word you do not allow is in page 3: miracle', 'A text on page 2 is 27 long; 26 fit. A letter, a digit or a space counts as half', 'Page 4 has too many words to fit']);
  });

  it('a post that was asked for and did not come is said, also while another one is ready', async () => {
    const asked = (over: object) => open({ ...only(note('n-1')), run: run({ by: 'person', result: 'nothing', reason: { code: 'no_material', params: {} }, ...over }) });
    asked({});
    expect((await screen.findByTestId('publish-run-failed')).textContent).toContain('No material to write from');
    cleanup();
    for (const over of [{ by: 'timer', reason: { code: 'three_waiting' } }, { result: 'failed', reason: { code: 'interrupted' }, started_at: ago(1), ended_at: ago(1) }]) {
      asked(over);
      await screen.findByTestId('publish-note');
      none('publish-run-failed');
      cleanup();
    }
    // tried again, it is the same topic; without the AI nothing "has started"
    asked({ result: 'failed', topic_id: 'topic-7', reason: { code: 'interrupted' } });
    api.make.mockResolvedValue({ ...run({ result: 'waiting' }) });
    fireEvent.click(await screen.findByTestId('publish-run-failed-action'));
    await waitFor(() => expect(api.make).toHaveBeenCalledWith('xiaohongshu', 'topic-7'));
    expect((await screen.findByTestId('bots-toast')).textContent).toContain('Waiting for the AI service');
    cleanup();
    open(page({ run: run({ by: 'person', result: 'failed', topic_id: 'topic-7', reason: { code: 'interrupted' } }) }));
    fireEvent.click(await screen.findByTestId('publish-make'));
    await waitFor(() => expect(api.make).toHaveBeenCalledTimes(2));
    expect(api.make.mock.calls[1][1]).toBe('topic-7');
  });

  it('the first run says that it installs what draws the pages', async () => {
    open(page({ run: run({ step: 'material', ended_at: null, result: null, installing: true }) }));
    expect((await screen.findByTestId('publish-installing')).textContent).toContain('some minutes, once');
  });

  it('a picture is asked for with the key of its note', async () => {
    open(only(note('n-1')));
    expect((await screen.findByTestId('publish-page')).getAttribute('src')).toMatch(/\/notes\/n-1\/pages\/1\?k=key-of-n-1&v=/);
  });

  it('a film plays in place of the pages', async () => {
    open(only(note('n-1', { kind: 'film', pages: null, film_s: 74 })));
    expect((await screen.findByTestId('publish-film')).getAttribute('src')).toContain('/social/xiaohongshu/notes/n-1/film');
  });
});

describe('changing a note in place', () => {
  it('saves what was changed, when the field is left', async () => {
    open(only(note('n-1', { edited_at: 'v1' })));
    await screen.findByTestId('publish-title');
    type('publish-title', 'Change a third of the soil');
    expect(api.edit).not.toHaveBeenCalled();
    fireEvent.blur(byId('publish-title'));
    await waitFor(() => expect(api.edit).toHaveBeenCalledTimes(1));
    expect(api.edit).toHaveBeenCalledWith('xiaohongshu', 'n-1', { title: 'Change a third of the soil', edited_at: 'v1' });
    fireEvent.blur(byId('publish-body'));
    await act(async () => undefined);
    expect(api.edit).toHaveBeenCalledTimes(1);
  });

  it('topics are kept once each, without #', async () => {
    open(only(note('n-1')));
    await screen.findByTestId('publish-tags');
    change('publish-tags', '#soil soil，pots #balcony ');
    await waitFor(() => expect(api.edit).toHaveBeenCalledWith('xiaohongshu', 'n-1', { tags: ['soil', 'pots', 'balcony'], edited_at: null }));
  });

  it('is saved before an upload, and the upload waits for it', async () => {
    const order: string[] = [];
    open(only(note('n-1')));
    api.edit.mockImplementation(async () => { order.push('edit'); });
    api.upload.mockImplementation(async () => { order.push('upload'); });
    await screen.findByTestId('publish-title');
    type('publish-title', 'Another title here');
    fireEvent.click(byId('publish-upload'));
    await waitFor(() => expect(order).toEqual(['edit', 'upload']));
  });

  it('a text too long to be sent says so', async () => {
    open(only(note('n-1')));
    api.edit.mockRejectedValue(new ApiError({ code: 'VALIDATION_FAILED', message: 'Invalid input data' } as never, 400));
    await screen.findByTestId('publish-title');
    change('publish-title', 'x'.repeat(300));
    expect((await screen.findByTestId('publish-unsaved')).textContent).toContain('It is too long to be saved. Shorten it.');
  });

  it('what could not be saved is not uploaded, and stays', async () => {
    open(only(note('n-1')));
    api.edit.mockRejectedValue(refusal(500, null));
    await screen.findByTestId('publish-title');
    type('publish-title', 'Another title here');
    fireEvent.click(byId('publish-upload'));
    expect(await screen.findByTestId('publish-unsaved')).toBeTruthy();
    expect(byId('publish-title')).toHaveValue('Another title here');
    expect(api.upload).not.toHaveBeenCalled();
  });

  it('what is typed while it is being saved is saved too, before anything is uploaded', async () => {
    open(only(note('n-1')));
    let end = () => undefined as void;
    api.edit.mockImplementationOnce(() => new Promise<void>((done) => { end = () => { notes['n-1'] = { title: 'Another title here' }; done(); }; }));
    await screen.findByTestId('publish-title');
    type('publish-title', 'Another title here');
    fireEvent.click(byId('publish-upload'));
    await waitFor(() => expect(api.edit).toHaveBeenCalledTimes(1));
    expect(byId('publish-body')).toHaveAttribute('readonly');
    type('publish-title', 'Another title here, longer');   // it was on its way before the box was held
    await act(async () => { end(); });
    await waitFor(() => expect(api.upload).toHaveBeenCalledTimes(1));
    expect(api.edit).toHaveBeenLastCalledWith('xiaohongshu', 'n-1', expect.objectContaining({ title: 'Another title here, longer' }));
  });

  it('"I published it" waits for the words too', async () => {
    open(only(note('n-1')));
    api.edit.mockRejectedValue(refusal(500, null));
    await screen.findByTestId('publish-title');
    type('publish-title', 'Another title here');
    fireEvent.click(byId('publish-done'));
    await screen.findByTestId('publish-unsaved');
    expect(api.setState).not.toHaveBeenCalled();
  });

  it('says that the pages keep their words when the text is changed', async () => {
    open(only(note('n-1')));
    await screen.findByTestId('publish-title');
    type('publish-tags', '#soil');
    none('publish-pages-old');
    type('publish-body', `${BODY.en} More.`);
    expect(byId('publish-pages-old')).toBeTruthy();
  });

  /** A chat changes the note while the person types; the first save is refused for it. */
  const changedElsewhere = async (theirs: Partial<Note>) => {
    open(only(note('n-1', { edited_at: 'v1' })));
    await screen.findByTestId('publish-title');
    type('publish-title', 'My own new title');
    notes['n-1'] = { edited_at: 'v2', ...theirs };
    api.edit.mockRejectedValueOnce(refusal(409, { code: 'changed' }));
    fireEvent.blur(byId('publish-title'));
  };

  it('the same field changed elsewhere: both are shown, nothing typed is lost, the person picks', async () => {
    await changedElsewhere({ title: 'The title of the chat' });
    const both = await screen.findByTestId('publish-conflict');
    expect(both.textContent).toContain('The title of the chat');
    expect(byId('publish-title')).toHaveValue('My own new title');
    expect(byId('publish-upload')).toBeDisabled();
    fireEvent.blur(byId('publish-title'));
    await act(async () => undefined);
    expect(api.edit).toHaveBeenCalledTimes(1);
    fireEvent.click(byId('publish-keep-mine'));
    await waitFor(() => expect(api.edit).toHaveBeenLastCalledWith('xiaohongshu', 'n-1', { title: 'My own new title', edited_at: 'v2' }));
  });

  it('taking the stored one ends it without a write', async () => {
    await changedElsewhere({ title: 'The title of the chat' });
    fireEvent.click(await screen.findByTestId('publish-take-theirs'));
    expect(byId('publish-title')).toHaveValue('The title of the chat');
    none('publish-conflict');
    expect(api.edit).toHaveBeenCalledTimes(1);
  });

  it('another field changed elsewhere is no conflict: sent again on what is stored now', async () => {
    await changedElsewhere({ body: `${BODY.en} More.` });
    await waitFor(() => expect(api.edit).toHaveBeenLastCalledWith('xiaohongshu', 'n-1', { title: 'My own new title', edited_at: 'v2' }));
    none('publish-conflict');
  });

  it('what a chat changed shows while the page stays open', async () => {
    const { qc } = open(only(note('n-1')));
    await screen.findByTestId('publish-title');
    notes['n-1'] = { title: 'Changed in a chat', edited_at: 'v2' };
    state = only(note('n-1', { title: 'Changed in a chat', edited_at: 'v2' }));
    await act(async () => { await qc.refetchQueries({ queryKey: overlayQuery.socialPage('xiaohongshu').queryKey }); });
    await waitFor(() => expect(byId('publish-title')).toHaveValue('Changed in a chat'));
  });

  it('words not saved survive a look at another Bot', async () => {
    open(only(note('n-1')));
    api.edit.mockRejectedValue(refusal(500, null));
    await screen.findByTestId('publish-title');
    type('publish-title', 'Half a title');
    fireEvent.click(byId('bots-item-home'));
    fireEvent.click(byId('bots-item-xiaohongshu'));
    expect(await screen.findByTestId('publish-title')).toHaveValue('Half a title');
  });

  it('a save that ends after the page was closed leaves no old words behind', async () => {
    const { unmount } = open(only(note('n-1')));
    await screen.findByTestId('publish-title');
    type('publish-title', 'Saved while leaving');
    unmount();
    await waitFor(() => expect(api.edit).toHaveBeenCalledTimes(1));
    await act(async () => undefined);
    notes['n-1'] = { title: 'Changed later in a chat', edited_at: 'v3' };
    openBots({ target: { bot: 'xiaohongshu' } });
    await waitFor(() => expect(byId('publish-title')).toHaveValue('Changed later in a chat'));
    none('publish-conflict');
  });

  it('what stops an upload is named and the button cannot be pressed; a length is said while typing', async () => {
    open(only(note('n-1', { problems: [{ code: 'banned', params: { word: 'miracle', where: 'body' } }] })));
    const button = await screen.findByTestId('publish-upload');
    expect(button).toBeDisabled();
    expect(said(button)).toBe('Fix 1 thing to upload');
    expect(byId('publish-problems').textContent).toContain('is in the text: miracle');
    type('publish-title', 'Abc');
    expect(said(button)).toBe('Fix 2 things to upload');
    expect(byId('publish-problems').textContent).toContain('The title has 3 characters; it needs 6 to 60');
  });

  it('a problem found by the save stops the upload too', async () => {
    open(only(note('n-1')));
    api.edit.mockImplementation(async () => { notes['n-1'] = { title: 'A miracle for soil', problems: [{ code: 'banned', params: { word: 'miracle', where: 'title' } }] }; });
    await screen.findByTestId('publish-title');
    type('publish-title', 'A miracle for soil');
    fireEvent.click(byId('publish-upload'));
    await screen.findByTestId('publish-problems');
    expect(api.upload).not.toHaveBeenCalled();
  });

  it('put away for good, it stands at the end of the page and can be brought back', async () => {
    open({ ...only(note('n-1')), run: run({ result: 'ready', note_ids: ['n-1'] }) });
    api.setState.mockImplementation(async (_p: string, id: string, to: 'dropped') => { state = { ...state, notes: state.notes.map((n) => (n.id === id ? { ...n, state: to } : n)) }; });
    fireEvent.click(await screen.findByTestId('publish-drop'));
    await writeNow();
    fireEvent.click(await screen.findByTestId('bot-rest-dropped'));
    fireEvent.click(byId('bot-rest-list-dropped').querySelector('button')!);
    expect(await screen.findByTestId('publish-bring-back')).toBeTruthy();
    expect(byId('publish-nothing').textContent).toContain('You said no to today\'s post');
  });

  it('put away can be taken back, and is written only when that is over', async () => {
    open(only(note('n-1')));
    fireEvent.click(await screen.findByTestId('publish-drop'));
    none('publish-note');
    fireEvent.click(byId('bots-undo'));
    expect(byId('publish-note')).toBeTruthy();
    await writeNow();
    expect(api.setState).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByTestId('publish-drop'));
    await writeNow();
    expect(api.setState).toHaveBeenCalledWith('xiaohongshu', 'n-1', 'dropped', 'ready');
  });
});

describe('two posts are ready', () => {
  it('the one that was put away comes back to the card, not under it', async () => {
    open(only(note('n-1'), note('n-2', { made_at: new Date(Date.now() - 3600_000).toISOString() })));
    expect(await screen.findByTestId('publish-note')).toHaveAttribute('data-item-id', 'n-1');
    fireEvent.click(await screen.findByTestId('publish-drop'));
    await waitFor(() => expect(byId('publish-note')).toHaveAttribute('data-item-id', 'n-2'));
    fireEvent.click(byId('bots-undo'));
    await waitFor(() => expect(byId('publish-note')).toHaveAttribute('data-item-id', 'n-1'));
  });
});

describe('what a chat gets', () => {
  it.each([['publish-chat', 'What I want to change: ', undefined], ['publish-talk', 'What I want to talk about: ', 'pub-1']])('%s names the note and its command and is not sent', async (button, ending, published) => {
    const { onDispatch } = open(full());
    if (published) fireEvent.click((await screen.findAllByTestId('publish-row')).find((x) => x.getAttribute('data-item-id') === published)!);
    fireEvent.click(await screen.findByTestId(button));
    const [prompt, how] = onDispatch.mock.calls[0];
    expect(how).toEqual({ autoSend: false });
    expect(prompt).toContain(`py -m scripts.social note show ${published ?? 'n-1'}`);
    expect(prompt).toContain(state.notes.find((n) => n.id === (published ?? 'n-1'))!.title);
    expect(prompt.endsWith(ending)).toBe(true);
  });

  it('"my own topic" names the command that adds one', async () => {
    const { onDispatch } = open(full());
    fireEvent.click(await screen.findByTestId('publish-own-topic'));
    expect(onDispatch.mock.calls[0][0]).toContain('py -m scripts.social topic add');
    expect(onDispatch.mock.calls[0][1]).toEqual({ autoSend: false });
  });
});

describe('topics', () => {
  const shown = () => screen.getAllByTestId('publish-topic').map((x) => x.getAttribute('data-item-id'));
  const rowOf = (id: string) => within(screen.getAllByTestId('publish-topic').find((x) => x.getAttribute('data-item-id') === id)!);
  const next = () => screen.getAllByTestId('publish-topic').filter((x) => x.hasAttribute('data-next')).map((x) => x.getAttribute('data-item-id'));
  const three = () => page({ topics: [topic('t-a'), topic('t-b', { line: 'soil' }), topic('t-c'), topic('t-n', { state: 'next' }), topic('t-w', { state: 'written' })] });

  it('the next one first, then in order; filtered by subject; moved up among those shown', async () => {
    open(three());
    await screen.findAllByTestId('publish-topic');
    expect(shown()).toEqual(['t-n', 't-a', 't-b', 't-c']);
    expect(rowOf('t-n').getByTestId('publish-topic-up')).toBeDisabled();
    fireEvent.click(byId('publish-line-veg'));
    expect(shown()).toEqual(['t-n', 't-a', 't-c']);
    fireEvent.click(rowOf('t-c').getByTestId('publish-topic-up'));
    await waitFor(() => expect(api.topic).toHaveBeenCalledWith('xiaohongshu', 't-c', { before: 't-a' }));
  });

  it('nothing is folded: each says its claim, and one the day it is written', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 5, 10, 9) });
    open(three());
    await screen.findAllByTestId('publish-topic');
    expect(next()).toEqual(['t-n']);
    expect(rowOf('t-n').getByTestId('publish-topic-is-next').textContent).toContain('Written today at 12:00');
    expect(rowOf('t-n').queryByTestId('publish-topic-next')).toBeNull();
    expect(rowOf('t-a').getByText('Claim of t-a')).toBeTruthy();
    expect(rowOf('t-a').getByTestId('publish-topic-from').textContent).toContain('t-a.md');
    fireEvent.click(rowOf('t-a').getByTestId('publish-topic-next'));
    await waitFor(() => expect(api.topic).toHaveBeenCalledWith('xiaohongshu', 't-a', { state: 'next' }));
  });

  it('one made from comments says what the reader asked', async () => {
    open(page({ topics: [topic('t-q', { from: 'comments', claim: 'Answer it (comment 7f).', question: 'How many holes?' })] }));
    expect((await screen.findByTestId('publish-topic')).textContent).toContain('How many holes?');
    expect(byId('publish-topic').textContent).not.toContain('7f');
  });

  it('with none marked the first is the next one', async () => {
    open(page({ topics: [topic('t-w', { state: 'writing' }), topic('t-a'), topic('t-b')] }));
    await screen.findAllByTestId('publish-topic');
    expect(next()).toEqual(['t-a']);
    fireEvent.click(rowOf('t-b').getByTestId('publish-topic-up'));
    await waitFor(() => expect(api.topic).toHaveBeenCalledWith('xiaohongshu', 't-b', { before: 't-a' }));
  });

  it('the keyboard stays on the button that was pressed', async () => {
    open(three());
    await screen.findAllByTestId('publish-topic');
    const up = rowOf('t-c').getByTestId('publish-topic-up');
    let end = () => undefined as void;
    api.topic.mockImplementationOnce(() => new Promise<void>((done) => { end = done; }));
    up.focus();
    fireEvent.click(up);
    // a browser takes the focus off a button that is off; here by way of another box
    const other = document.body.appendChild(document.createElement('input'));
    act(() => { other.focus(); other.remove(); });
    expect(document.activeElement).toBe(document.body);
    await act(async () => { end(); });
    await waitFor(() => expect(document.activeElement).toBe(up));
  });

  it('up over the marked one is to be marked; written now', async () => {
    open(three());
    await screen.findAllByTestId('publish-topic');
    fireEvent.click(rowOf('t-a').getByTestId('publish-topic-up'));
    await waitFor(() => expect(api.topic).toHaveBeenCalledWith('xiaohongshu', 't-a', { state: 'next' }));
    await waitFor(() => expect(rowOf('t-a').getByTestId('publish-topic-now')).toBeEnabled());
    fireEvent.click(rowOf('t-a').getByTestId('publish-topic-now'));
    await waitFor(() => expect(api.make).toHaveBeenCalledWith('xiaohongshu', 't-a'));
  });

  it('one a run put away says why', async () => {
    open(page({ topics: [topic('t-1', { state: 'dropped', reason: { code: 'sources_dont_carry', params: { why: 'Only one trial.' } } })] }));
    fireEvent.click(await screen.findByTestId('bot-rest-topics'));
    fireEvent.click(screen.getByText('Topic t-1'));
    expect((await screen.findByTestId('publish-topic-why')).textContent).toBe('The sources do not carry the point. Only one trial.');
  });

  it('put away with a way back', async () => {
    open(three());
    await screen.findAllByTestId('publish-topic');
    fireEvent.click(rowOf('t-a').getByTestId('publish-topic-drop'));
    expect(shown()).not.toContain('t-a');
    fireEvent.click(byId('bots-undo'));
    expect(shown()).toContain('t-a');
    fireEvent.click(rowOf('t-a').getByTestId('publish-topic-drop'));
    await writeNow();
    expect(api.topic).toHaveBeenCalledWith('xiaohongshu', 't-a', { state: 'dropped' });
  });
});

describe('comments and what was learned', () => {
  it('those that say the same are one and go together; the first stands open; a copy alone answers nobody', async () => {
    open(page({ notes: full().notes, comments: [comment('c-1'), comment('c-2', { same_as: 'c-1' }), comment('c-3', { kind: 'disagrees', draft: '' })] }));
    const [first, last] = await screen.findAllByTestId('publish-comment');
    expect(screen.getAllByTestId('publish-comment')).toHaveLength(2);
    expect(first.textContent).toContain('1 more like it');
    expect(within(last).queryByTestId('publish-comment-copy')).toBeNull();
    none('publish-comment-answered');
    await act(async () => { fireEvent.click(byId('publish-comment-copy')); });
    expect(copyToClipboard).toHaveBeenLastCalledWith('Reply to c-1');
    await writeNow();
    expect(api.comment).not.toHaveBeenCalled();
    fireEvent.click(byId('publish-comment-answered'));
    await writeNow();
    expect(api.comment.mock.calls.map((c) => c.slice(1))).toEqual([['c-1', { state: 'answered' }], ['c-2', { state: 'answered' }]]);
  });

  it('a changed draft is what is copied, is saved when the box is left, and stays when that fails', async () => {
    open(page({ comments: [comment('c-1')] }));
    api.comment.mockRejectedValueOnce(refusal(500, null));
    await screen.findByTestId('publish-comment-draft');
    change('publish-comment-draft', 'My own words');
    await waitFor(() => expect(api.comment).toHaveBeenCalledWith('xiaohongshu', 'c-1', { draft: 'My own words' }));
    await waitFor(() => expect(byId('bots-toast').textContent).toContain('That did not work'));
    expect(byId('publish-comment-draft')).toHaveValue('My own words');
    await act(async () => { fireEvent.click(byId('publish-comment-copy')); });
    expect(copyToClipboard).toHaveBeenLastCalledWith('My own words');
  });

  it('becomes a topic; while that runs it cannot be put away as well', async () => {
    open(page({ comments: [comment('c-1')] }));
    let end = () => undefined as void;
    api.commentTopic.mockImplementationOnce(() => new Promise((done) => { end = () => done(topic('t-made')); }));
    fireEvent.click(await screen.findByTestId('publish-comment-topic'));
    expect(api.commentTopic).toHaveBeenCalledWith('xiaohongshu', 'c-1');
    expect(byId('publish-comment-ignore')).toBeDisabled();
    await act(async () => { end(); });
  });

  it('"make it the next post": the topic it became is marked as the next', async () => {
    open(page({ comments: [comment('c-1')] }));
    api.commentTopic.mockResolvedValue(topic('t-made', { from: 'comments', comment_ids: ['c-1'] }));
    fireEvent.click(await screen.findByTestId('publish-comment-topic'));
    await waitFor(() => expect(api.topic).toHaveBeenCalledWith('xiaohongshu', 't-made', { state: 'next' }));
    await waitFor(() => expect(byId('bots-toast').textContent).toContain('It is the next one'));
  });

  it('once the open comment is gone the first one stands open again', async () => {
    open(page({ comments: [comment('c-1'), comment('c-2')] }));
    const rows = await screen.findAllByTestId('publish-comment');
    fireEvent.click(within(rows[1]).getAllByRole('button')[0]);
    expect(byId('publish-comment-draft')).toHaveValue('Reply to c-2');
    fireEvent.click(byId('publish-comment-ignore'));
    expect(byId('publish-comment-draft')).toHaveValue('Reply to c-1');
    fireEvent.click(within(byId('publish-comment')).getAllByRole('button')[0]);
    none('publish-comment-draft');
  });

  it('needs no answer', async () => {
    open(page({ comments: [comment('c-1')] }));
    fireEvent.click(await screen.findByTestId('publish-comment-ignore'));
    none('publish-comments');
    await writeNow();
    expect(api.comment).toHaveBeenCalledWith('xiaohongshu', 'c-1', { state: 'ignored' });
  });

  it('a finding says its rate, rests on notes that open, and can be withdrawn', async () => {
    open(page({ notes: full().notes, findings: [finding('f-1'), finding('f-w', { state: 'withdrawn' })] }));
    const [row1, ...rest] = await screen.findAllByTestId('publish-finding');
    expect(rest).toEqual([]);
    expect(row1.textContent).toContain('Posts on "Soil and feed": higher save rate');
    expect(row1.textContent).toContain('11 saves per 100 views, the others 6. 5 posts against 7.');
    fireEvent.click(byId('publish-see-evidence'));
    const [first] = screen.getAllByTestId('publish-evidence');
    expect(first.textContent).toContain('12 saves per 100 views');
    fireEvent.click(byId('publish-withdraw'));
    none('publish-finding');
    fireEvent.click(byId('bots-undo'));
    fireEvent.click(screen.getAllByTestId('publish-evidence')[0]);
    expect(byId('publish-note-page').getAttribute('data-item-id')).toBe('pub-1');
  });

  it('one that cannot be told yet says how much is missing', async () => {
    open(page({ findings: [finding('f-4', { about: 'cover', code: 'not_enough', params: { group: 'number', have: 1, need: 4 }, evidence: [], state: 'waiting' })] }));
    const card = await screen.findByTestId('publish-finding');
    expect(card.textContent).toContain('Too early to say');
    expect(card.textContent).toContain('1 with numbers, 4 are needed to compare: 3 more.');
    expect(within(card).queryAllByRole('button')).toEqual([]);
  });

  it('one that is proposed is used only when the person says so', async () => {
    open(page({ findings: [finding('f-3', { about: 'note', code: 'next_note', text: 'Name the mistake.', state: 'suggested', evidence: [] }), finding('f-2', { about: 'asked', code: 'asked', comment_ids: ['c-9'], params: { question: 'how many', n: 3 }, state: 'suggested', evidence: [] })] }));
    fireEvent.click(await screen.findByTestId('publish-finding-yes'));
    await waitFor(() => expect(api.finding).toHaveBeenCalledWith('xiaohongshu', 'f-3', 'applied'));
    await waitFor(() => expect(byId('publish-finding-topic')).toBeEnabled());
    fireEvent.click(byId('publish-finding-topic'));
    await waitFor(() => expect(api.commentTopic).toHaveBeenCalledWith('xiaohongshu', 'c-9'));
  });
});

describe('numbers', () => {
  const rowOf = async (id: string) => (await screen.findAllByTestId('publish-row')).find((x) => x.getAttribute('data-item-id') === id)!;

  it('no data yet is said, an unknown number is a dash, a real 0 is 0; each with its day', async () => {
    open(full());
    expect(said(await rowOf('pub-0'))).toContain('Film, 74 seconds');
    expect(said(await rowOf('pub-0'))).toContain('No numbers read yet');
    expect([...(await rowOf('pub-0')).querySelectorAll('[data-col]')].every((x) => x.textContent!.endsWith('–'))).toBe(true);
    expect((await rowOf('pub-3')).querySelector('[data-col="follows"]')!.textContent).toBe('New followers –');
    expect((await rowOf('pub-4')).querySelector('[data-col="comments"]')!.textContent).toBe('Comments 0');
    expect((await rowOf('pub-4')).textContent).toContain('Day 10');
    expect(byId('publish-published').textContent).toContain('Numbers as of yesterday');
    expect((await rowOf('pub-4')).textContent).not.toContain('numbers from');   // the same day is said once
  });

  it('the last 30 days in five numbers', async () => {
    const s = full();
    open({ ...s, totals: { ...s.totals, follows: null } });
    expect([...(await screen.findByTestId('publish-totals')).querySelectorAll('dl > div')].map((x) => x.textContent)).toEqual(['Views4,940', 'Likes212', 'Saves467', 'Comments31', 'New followers–']);
  });

  it('numbers of another day than the newest say so', async () => {
    const s = full({ window: null });
    open({ ...s, notes: s.notes.map((n) => (n.id === 'pub-4' ? { ...n, last_read: { ...n.last_read!, at: '2026-01-05T12:00:00Z' } } : n)) });
    expect((await rowOf('pub-4')).textContent).toContain('numbers from Jan 5');
    expect(byId('publish-published').textContent).toContain('Numbers as of yesterday');
  });

  it('numbers that come in while its page is open are shown there', async () => {
    const { qc } = open(full());
    fireEvent.click(await rowOf('pub-0'));
    expect(await screen.findByTestId('publish-take-back')).toBeTruthy();
    const read = { ...readsOfPub1[2], day: 1 };
    state = { ...state, notes: state.notes.map((n) => (n.id === 'pub-0' ? { ...n, last_read: read } : n)) };
    await act(async () => { await qc.invalidateQueries({ queryKey: overlayQuery.socialPage('xiaohongshu').queryKey }); });
    await waitFor(() => expect(byId('publish-numbers').textContent).toContain('2,140'));
    none('publish-take-back');
  });

  it('a comment read while its page is open gets its kind and draft', async () => {
    const { qc } = open(full({ learning: true }));
    notes['pub-1'] = { comments: [comment('c-9', { kind: null, draft: '' })] };
    fireEvent.click(await rowOf('pub-1'));
    await waitFor(() => expect(said(screen.getByTestId('publish-comment'))).toBe('Comment c-9Not answered'));
    notes['pub-1'] = { comments: [comment('c-9')] };
    state = { ...state, learning: false };
    await act(async () => { await qc.invalidateQueries({ queryKey: overlayQuery.socialPage('xiaohongshu').queryKey }); });
    await waitFor(() => expect(said(screen.getByTestId('publish-comment'))).toBe('Comment c-9QuestionNot answered'));
  });

  it('numbers read from a picture are still there after Escape', async () => {
    open(full());
    fireEvent.click(await rowOf('pub-0'));
    fireEvent.click(byId('publish-type-in'));
    type('publish-n-views', '77');
    fireEvent.keyDown(byId('publish-n-views'), { key: 'Escape' });
    fireEvent.click(await rowOf('pub-0'));
    expect(byId('publish-n-views')).toHaveValue('77');
  });

  it('what the numbers page does not give is said, with the way to it', async () => {
    const s = full();
    open({ ...s, notes: s.notes.map((n) => (n.id === 'pub-1' ? { ...n, last_read: { ...n.last_read!, how: 'page', shown: null, cover_rate: null, follows: null } } : n)) });
    fireEvent.click(await rowOf('pub-1'));
    expect((await screen.findByTestId('publish-unsaid')).textContent).toContain('does not give Impressions, Cover click rate, New followers. A screenshot does');
    cleanup();
    open(full());
    fireEvent.click(await rowOf('pub-1'));
    await screen.findByTestId('publish-by-day');
    none('publish-unsaid');
  });

  it('a second ask within minutes opens nothing, and says so', async () => {
    open(full());
    const read = (over: object) => ({ ...window_('sign_in', { for: 'read', last_read_at: ago(0, 3), steps: [{ id: 'sign_in', state: 'todo' }] }), ...over });
    api.window.mockResolvedValueOnce(read({}));
    await act(async () => { fireEvent.click(await screen.findByTestId('publish-update')); });
    expect(screen.queryByText(/only minutes ago/)).toBeNull();
    for (const over of [{ open: false, steps: [] }, { steps: [{ id: 'sign_in', state: 'done' }] }]) {
      api.window.mockResolvedValueOnce(read(over));
      await act(async () => { fireEvent.click(byId('publish-update')); });
      expect(await screen.findByText(/only minutes ago/)).toBeTruthy();
    }
  });

  it('totals nobody read are not shown', async () => {
    open(page({ notes: [note('p', { state: 'published', published_at: ago(1) })], totals: { days: 30, notes: 1, views: null, likes: null, collects: null, comments: null, follows: null } }));
    await screen.findByTestId('publish-published');
    none('publish-totals');
  });

  it('one note: a row a day, the oldest first, and how it was last read; Escape goes back', async () => {
    open(full());
    notes['pub-1'] = { reads: readsOfPub1 };
    fireEvent.click(await rowOf('pub-1'));
    const table = await screen.findByTestId('publish-by-day');
    await waitFor(() => expect([...table.querySelectorAll('tbody tr')].map((r) => r.querySelector('th')!.textContent)).toEqual(['Day 1', 'Day 2', 'Day 3']));
    expect(byId('publish-last-read').textContent).toContain(', from a screenshot12 saves per 100 views');
    none('publish-take-back');
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(await screen.findByTestId('publish-published')).toBeTruthy();
  });

  it('"as you uploaded" is said only of a read made then', async () => {
    const read = { ...readsOfPub1[2], how: 'page' as const };
    const s = full();
    const at = (over: object) => ({ ...s, notes: s.notes.map((n) => (n.id === 'pub-1' ? { ...n, last_read: read } : n)), window: window_(null, { last_read_at: before(2_000), ...over }) });
    const before = (ms: number) => new Date(Date.parse(read.at) - ms).toISOString();    // it is stored a moment after it was handed over
    open(at({ for: 'upload' }));
    fireEvent.click(await rowOf('pub-1'));
    expect((await screen.findByTestId('publish-last-read')).textContent).toContain('as you uploaded');
    cleanup();
    for (const other of [{ for: 'read' }, { for: 'upload', last_read_at: before(3_600_000) }] as const) {
      open(at(other));
      fireEvent.click(await rowOf('pub-1'));
      expect((await screen.findByTestId('publish-last-read')).textContent).toContain('from your numbers page');
      cleanup();
    }
  });

  it('one note: every comment on it, answered or not; the change it proposes', async () => {
    open(full());
    notes['pub-1'] = { comments: [comment('c-1'), comment('c-9', { state: 'answered', kind: 'agrees' }), comment('c-new', { kind: null })] };
    fireEvent.click(await rowOf('pub-1'));
    await waitFor(() => expect(screen.getAllByTestId('publish-comment').map((x) => said(x))).toEqual(['Comment c-1QuestionNot answered', 'Comment c-newNot answered', 'Comment c-9AgreesAnswered']));
    fireEvent.click(within(screen.getAllByTestId('publish-comment')[2]).getAllByRole('button')[0]);
    expect(byId('publish-comment-draft')).toHaveAttribute('readonly');
    none('publish-comment-copy');
    expect(byId('publish-next-change').textContent).toContain('Put the common mistake on the cover');
    fireEvent.click(byId('publish-finding-yes'));
    await waitFor(() => expect(api.finding).toHaveBeenCalledWith('xiaohongshu', 'f-3', 'applied'));
  });

  it('a screenshot is read, then saved only as the person confirmed it; an empty box is unknown', async () => {
    open(full());
    api.readPictures.mockResolvedValue({ found: { views: 2690, cover_rate: 0.1264, likes: 118 }, comments: ['Nice', 'Spam'] });
    fireEvent.click(await rowOf('pub-0'));
    await act(async () => { fireEvent.change(byId('publish-pictures'), { target: { files: [new File(['x'], 'a.png', { type: 'image/png' })] } }); });
    expect(byId('publish-n-views')).toHaveValue('2690');
    expect(byId('publish-n-cover_rate')).toHaveValue('12.64');
    expect(byId('publish-n-follows')).toHaveValue('');
    expect(api.saveRead).not.toHaveBeenCalled();
    type('publish-n-likes', 'many');
    expect(byId('publish-save-read')).toBeDisabled();
    type('publish-n-likes', '1,180');
    fireEvent.click(screen.getAllByRole('button', { name: 'Leave it out' })[1]);
    fireEvent.click(byId('publish-save-read'));
    await waitFor(() => expect(api.saveRead).toHaveBeenCalledWith('xiaohongshu', 'pub-0', { how: 'screenshot', comments: ['Nice'],
      found: { shown: null, cover_rate: 0.1264, views: 2690, likes: 1180, collects: null, comments: null, shares: null, follows: null } }));
  });

  it('nothing filled in cannot be saved; five pictures are too many', async () => {
    open(full());
    fireEvent.click(await rowOf('pub-0'));
    fireEvent.change(byId('publish-pictures'), { target: { files: Array.from({ length: 5 }, () => new File(['x'], 'a.png')) } });
    expect(byId('publish-read-problem').textContent).toContain('At most 4');
    expect(api.readPictures).not.toHaveBeenCalled();
    fireEvent.click(byId('publish-type-in'));
    expect(byId('publish-save-read')).toBeDisabled();
  });
});

describe('what is not for now', () => {
  it('a rejected note says why and can still be published or written again', async () => {
    open(full({ run: null }));
    fireEvent.click(await screen.findByTestId('bot-rest-rejected'));
    fireEvent.click(screen.getByText('Coffee grounds must be composted first'));
    expect(byId('bot-rest-list-rejected').textContent).toContain('One trial does not carry a "must".');
    fireEvent.click(byId('publish-again'));
    await waitFor(() => expect(api.make).toHaveBeenCalledWith('xiaohongshu', 'topic-9'));
    await waitFor(() => expect(byId('publish-still')).toBeEnabled());
    fireEvent.click(byId('publish-still'));
    await waitFor(() => expect(api.setState).toHaveBeenCalledWith('xiaohongshu', 'rej-1', 'ready', 'rejected'));
  });

  it('another finished note waits there and comes up when asked for', async () => {
    open(only(note('n-1'), note('n-2', { made_at: ago(1), title: 'Yesterday\'s post' })));
    expect((await screen.findByTestId('publish-note')).getAttribute('data-item-id')).toBe('n-1');
    fireEvent.click(byId('bot-rest-ready'));
    fireEvent.click(screen.getByText('Yesterday\'s post'));
    fireEvent.click(byId('publish-look'));
    await waitFor(() => expect(byId('publish-note').getAttribute('data-item-id')).toBe('n-2'));
  });
});

describe('in the list of Bots', () => {
  it('says in words what it has and adds nothing to the number on the key', async () => {
    const { qc } = open(full());
    qc.setQueryData(overlayQuery.botsAttention().queryKey, [{ id: 'inbox', attention_count: 3 }]);
    expect((await screen.findByTestId('bots-item-xiaohongshu')).textContent).toContain('1 post ready · 2 comments to answer');
    fireEvent.click(byId('bots-item-home'));
    expect(byId('bots-news-xiaohongshu').querySelector('b')!.textContent).toBe('How often to change the soil in a pot');
    expect(byId('bots-news-xiaohongshu').querySelector('small')!.textContent).toBe('1 post ready to publish');
    expect(byId('bot-title').textContent).toBe('Nothing waits for you');
    fireEvent.click(byId('bots-item-xiaohongshu'));
    fireEvent.click(await screen.findByTestId('publish-drop'));
    await writeNow();
    none('bots-count-xiaohongshu');
    none('bots-total');
    expect(qc.getQueryData(overlayQuery.botsAttention().queryKey)).toEqual([{ id: 'inbox', attention_count: 3 }]);
  });

  it.each([[{ uploading: 1, comments: 2 }, 'Waiting for you to publish'], [{ today: 'writing', comments: 2 }, 'Writing'], [{ today: 'done', comments: 2 }, 'Today\'s is out'], [{ today: 'none' }, 'No post today'],
    [{ today: 'open', comments: 1 }, '1 comment to answer'], [{ today: 'open' }, '']])('its line for %o', (params, line) => {
    expect(publishes({ ...ROW, status_params: params }, i18n.t.bind(i18n))).toBe(line);
  });
});

describe('settings', () => {
  /** "Change" in a row, by its name. */
  const edit = async (...rows: string[]) => { for (const x of rows) fireEvent.click(await screen.findByTestId(`publish-change-${x}`)); };
  it('each change is sent whole; a line keeps its id under a new name', async () => {
    open(page(), 'settings');
    await edit('line-soil');
    change('publish-line-name', 'Earth');
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalledTimes(1));
    const was = page().settings!;
    expect(api.saveSettings.mock.calls[0][1]).toEqual({ ...was, lines: was.lines.map((l) => (l.id === 'soil' ? { ...l, name: 'Earth' } : l)) });
  });

  it('a row says what it is now; its field is there once "change" is pressed', async () => {
    open(page(), 'settings');
    const row = (await screen.findByTestId('publish-change-at')).closest('.pb-set')!;
    expect(row.textContent).toContain('Every day at 12:00, and you are told in Slack when it is ready');
    none('publish-set-at');
    await edit('at');
    fireEvent.click(byId('publish-set-notify'));
    await waitFor(() => expect(row.querySelector('.pb-now')!.textContent).toBe('Every day at 12:00'));
    fireEvent.click(byId('publish-set-enabled'));
    await waitFor(() => expect(row.querySelector('.pb-now')!.textContent).toBe('Not by itself, only when you ask for it'));
  });

  it('a removed subject can be taken back, and is written only when that is over', async () => {
    open(page(), 'settings');
    fireEvent.click(await screen.findByTestId('publish-change-line-soil'));
    fireEvent.click(byId('publish-remove-line'));
    none('publish-change-line-soil');
    fireEvent.click(byId('bots-undo'));
    fireEvent.click(await screen.findByTestId('publish-change-line-soil'));
    expect(api.saveSettings).not.toHaveBeenCalled();
    fireEvent.click(byId('publish-remove-line'));
    await writeNow();
    await waitFor(() => expect(api.saveSettings.mock.calls[0][1].lines.map((l: { id: string }) => l.id)).toEqual(['veg', 'year']));
  });

  it('a subject removed before these settings were left undoes no change made after', async () => {
    open(page(), 'settings');
    fireEvent.click(await screen.findByTestId('publish-change-line-soil'));
    fireEvent.click(byId('publish-remove-line'));
    fireEvent.click(byId('bots-gear'));
    fireEvent.click(byId('bots-gear'));
    fireEvent.click(await screen.findByTestId('publish-change-line-veg'));
    change('publish-line-name', 'Greens');
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalledTimes(1));
    await writeNow();
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalledTimes(2));
    expect(api.saveSettings.mock.calls[1][1].lines.map((l: { id: string; name: string }) => l.id === 'veg' ? l.name : l.id)).toEqual(['Greens', 'year']);
  });

  it('a new line is stored once it has a name, with what was said of it before', async () => {
    open(page(), 'settings');
    fireEvent.click(await screen.findByTestId('publish-add-line'));
    change('publish-line-about', 'What grows in winter');
    expect(api.saveSettings).not.toHaveBeenCalled();
    change('publish-line-name', 'Winter');
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalledTimes(1));
    expect(api.saveSettings.mock.calls[0][1].lines.at(-1)).toMatchObject({ name: 'Winter', about: 'What grows in winter' });
    expect(api.saveSettings.mock.calls[0][1].lines).toHaveLength(4);
  });

  it('new lines without a name are kept, also through a look elsewhere, and say what they miss', async () => {
    open(page(), 'settings');
    fireEvent.click(await screen.findByTestId('publish-add-line'));
    change('publish-line-about', 'What grows in winter');
    fireEvent.click(byId('publish-add-line'));
    expect(screen.getAllByTestId('publish-needs-name')).toHaveLength(2);
    fireEvent.click(byId('bots-gear'));
    fireEvent.click(byId('bots-gear'));
    expect((await screen.findAllByTestId('publish-line-about'))[0]).toHaveValue('What grows in winter');
    expect(api.saveSettings).not.toHaveBeenCalled();
  });

  it('the hour is stored when its box is left, not while it is typed', async () => {
    open(page(), 'settings');
    await edit('at');
    type('publish-set-at', '01:00');
    type('publish-set-at', '19:00');
    expect(api.saveSettings).not.toHaveBeenCalled();
    fireEvent.blur(byId('publish-set-at'));
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalledTimes(1));
    expect(api.saveSettings.mock.calls[0][1]).toMatchObject({ at: '19:00' });
  });

  it('"change" goes to what is typed or chosen, never to a button that takes something away', async () => {
    open(page(), 'settings');
    await edit('banned');
    expect(document.activeElement).toBe(byId('publish-add-word'));
    await edit('sources');
    expect(document.activeElement).toBe(byId('publish-pattern-0'));
  });

  it('two changes in a row: the second has the first in it', async () => {
    open(page(), 'settings');
    await edit('at', 'bar');
    fireEvent.click(byId('publish-set-notify'));
    fireEvent.click(byId('publish-set-bar-9'));
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalledTimes(2));
    expect(api.saveSettings.mock.calls[1][1]).toMatchObject({ notify: false, min_score: 9 });
  });

  it('text that could not be saved stays in its box and can be sent again; other changes go without it', async () => {
    open(page(), 'settings');
    api.saveSettings.mockRejectedValueOnce(refusal(500, null));
    await edit('reader', 'voice', 'bar', 'banned', 'sources');
    change('publish-set-voice', 'A long text of mine');
    const why = await screen.findByTestId('publish-refused');
    expect(why.closest('.pb-set')!.textContent).toContain('How it is said');
    expect(byId('publish-set-voice')).toHaveValue('A long text of mine');
    fireEvent.click(byId('publish-set-bar-9'));
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalledTimes(2));
    expect(api.saveSettings.mock.calls[1][1]).toMatchObject({ voice: page().settings!.voice, min_score: 9 });
    fireEvent.click(byId('publish-retry'));
    await waitFor(() => expect(api.saveSettings.mock.calls[2]?.[1]).toMatchObject({ voice: 'A long text of mine', min_score: 9 }));
    await waitFor(() => none('publish-refused'));
  });

  it('a switch that could not be saved goes back', async () => {
    open(page(), 'settings');
    api.saveSettings.mockRejectedValueOnce(refusal(500, null));
    await edit('at', 'bar');
    fireEvent.click(byId('publish-set-notify'));
    const why = await screen.findByTestId('publish-refused');
    expect(why.closest('.pb-set')).toBe(byId('publish-set-notify').closest('.pb-set'));
    expect(byId('publish-set-notify')).toHaveAttribute('aria-checked', 'true');
  });

  it('text refused after the page was left is said, and is there again', async () => {
    open(page(), 'settings');
    api.saveSettings.mockRejectedValue(refusal(500, null));
    await edit('reader', 'voice', 'bar', 'banned', 'sources');
    type('publish-set-voice', 'Typed, then Escape');
    fireEvent.keyDown(byId('publish-set-voice'), { key: 'Escape' });
    await waitFor(() => expect(byId('bots-toast').textContent).toContain('That did not work'));
    fireEvent.click(byId('bots-gear'));
    expect((await screen.findByTestId('publish-refused')).closest('.pb-set')!.textContent).toContain('How it is said');
    await edit('voice');
    expect(byId('publish-set-voice')).toHaveValue('Typed, then Escape');
    expect(byId('publish-retry')).toBeTruthy();
  });

  it('an older save that fails leaves the newer text to its own', async () => {
    open(page(), 'settings');
    let fail = () => undefined as void;
    api.saveSettings.mockImplementationOnce(() => new Promise<void>((_ok, no) => { fail = () => no(refusal(500, null)); }));
    await edit('reader', 'voice', 'bar', 'banned', 'sources');
    change('publish-set-reader', 'X');
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalledTimes(1));
    change('publish-set-reader', 'XY');
    await act(async () => { fail(); });
    await waitFor(() => expect(api.saveSettings.mock.calls[1]?.[1]).toMatchObject({ reader: 'XY' }));
    await waitFor(() => none('publish-refused'));
  });

  it('two fields refused: each says so until it is stored', async () => {
    open(page(), 'settings');
    api.saveSettings.mockRejectedValueOnce(refusal(500, null)).mockRejectedValueOnce(refusal(500, null));
    await edit('reader', 'voice', 'bar', 'banned', 'sources');
    change('publish-set-reader', 'My reader');
    change('publish-set-voice', 'My voice');
    await waitFor(() => expect(screen.getAllByTestId('publish-refused')).toHaveLength(2));
    change('publish-set-voice', 'My voice again');
    await waitFor(() => expect(screen.getAllByTestId('publish-refused')).toHaveLength(1));
    expect(byId('publish-refused').closest('.pb-set')!.textContent).toContain('Who reads it');
  });

  it('a word typed and left is added; a folder only when it is added', async () => {
    open(page(), 'settings');
    await edit('reader', 'voice', 'bar', 'banned', 'sources');
    change('publish-type-folder', '/home');
    change('publish-add-word', 'cure');
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalledTimes(1));
    expect(api.saveSettings.mock.calls[0][1]).toMatchObject({ banned: ['miracle', 'cure'], sources: [{ path: '/home/me/garden-notes' }] });
  });

  it('Escape leaves with what was typed saved', async () => {
    open(page(), 'settings');
    await edit('reader', 'voice', 'bar', 'banned', 'sources');
    type('publish-set-voice', 'Typed, then Escape');
    fireEvent.keyDown(byId('publish-set-voice'), { key: 'Escape' });
    await waitFor(() => expect(api.saveSettings.mock.calls[0]?.[1]).toMatchObject({ voice: 'Typed, then Escape' }));
  });

  it('a saved change is in the next one also when it could not be read again', async () => {
    open(page(), 'settings');
    await edit('at', 'bar');
    fireEvent.click(byId('publish-set-notify'));
    api.page.mockRejectedValue(new Error('gone'));
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalledTimes(1));
    await act(async () => undefined);
    fireEvent.click(byId('publish-set-bar-9'));
    await waitFor(() => expect(api.saveSettings.mock.calls[1]?.[1]).toMatchObject({ notify: false, min_score: 9 }));
  });

  it('a line whose name was emptied keeps its stored one and holds no other change back', async () => {
    open(page(), 'settings');
    await edit('line-veg');
    change('publish-line-name', '');
    await edit('line-veg', 'line-soil');
    change('publish-line-name', 'Earth');
    await waitFor(() => expect(api.saveSettings.mock.calls.at(-1)?.[1].lines.map((l: { name: string }) => l.name)).toEqual(['Balcony vegetables', 'Earth', 'The year']));
  });

  it('a refused folder is said at its field', async () => {
    open(page(), 'settings');
    api.saveSettings.mockRejectedValue(refusal(422, { code: 'invalid', field: 'sources[0].path', message: 'there is no such folder', params: {} }));
    await edit('reader', 'voice', 'bar', 'banned', 'sources');
    type('publish-type-folder', '/no/such');
    fireEvent.click(byId('publish-type-folder-go'));
    const why = await screen.findByTestId('publish-refused');
    expect(why.closest('.pb-set')!.textContent).toContain('Where the material comes from');
    expect(why.textContent).toContain('A folder cannot be used');
  });

  it('says that no message can come while Slack is not connected', async () => {
    open({ ...page(), can_notify: false }, 'settings');
    expect((await screen.findByTestId('publish-settings')).textContent).toContain('Slack is not connected');
  });
});

describe('setting it up', () => {
  it('needs a subject and a folder, then one sign-in opens the window and the Bot', async () => {
    state = page({ set_up: false, settings: null });
    serve({ roster: [ROW] });
    openBots({ target: { bot: ':add' } });
    fireEvent.click(await screen.findByTestId('publish-set-up'));
    expect(byId('publish-set-up-save')).toBeDisabled();
    type('publish-line-name-0', 'Gone again');
    type('publish-line-name-0', '');
    type('publish-type-folder', '/home/me/notes');
    fireEvent.click(byId('publish-type-folder-go'));
    expect(byId('publish-missing').textContent).toBe('at least one subject is needed');
    type('publish-line-name-0', 'Balcony');
    none('publish-missing');
    // nor does closing it, or a look elsewhere
    fireEvent.click(byId('publish-set-up-close'));
    none('publish-set-up-form');
    fireEvent.click(byId('publish-set-up'));
    fireEvent.click(byId('bots-item-home'));
    fireEvent.click(byId('bots-item-add'));
    expect(await screen.findByTestId('publish-line-name-0')).toHaveValue('Balcony');
    await act(async () => { fireEvent.click(byId('publish-set-up-save')); });
    expect(api.setUp).toHaveBeenCalledTimes(1);
    expect(api.setUp.mock.calls[0][1]).toMatchObject({ lines: [{ name: 'Balcony', about: '' }], sources: [{ path: '/home/me/notes', pattern: '*.md' }], at: '12:00', min_score: 8, banned: [], voice: '' });
    expect(api.window).not.toHaveBeenCalled();
    fireEvent.click(byId('publish-sign-in-open'));
    await waitFor(() => expect(api.window).toHaveBeenCalledWith('xiaohongshu', 'open'));
    await waitFor(() => expect(byId('bots-work').getAttribute('data-bot')).toBe('xiaohongshu'));
  });

  it('a refused form keeps what was filled in', async () => {
    state = page({ set_up: false, settings: null });
    serve();
    openBots({ target: { bot: ':add' } });
    api.setUp.mockRejectedValue(refusal(422, { code: 'invalid', field: 'lines[0].name', message: 'x', params: {} }));
    fireEvent.click(await screen.findByTestId('publish-set-up'));
    type('publish-line-name-0', 'Balcony');
    type('publish-type-folder', '/home/me/notes');
    fireEvent.click(byId('publish-type-folder-go'));
    await act(async () => { fireEvent.click(byId('publish-set-up-save')); });
    expect(byId('publish-refused')).toBeTruthy();
    expect(byId('publish-line-name-0')).toHaveValue('Balcony');
  });
});
