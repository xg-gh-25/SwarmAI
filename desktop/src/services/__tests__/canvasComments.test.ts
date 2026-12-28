/**
 * canvasComments — one list of pending comments per chat session, and when they are sent.
 *
 * Methodology: the real store against a small in-memory backend (the contract of
 * routers/canvas_review) and a stand-in for the chat input; what the chat does with the
 * message is reported through the real services/chatSends, as its send paths do.
 *
 * Questions: do the comments of two files go out as one message; are they marked sent only
 * after the receipt, with the message's own id; does a draft, a cancelled queue or a failed
 * send keep them; is a comment in a waiting message left out of the next Send; is a pending
 * comment there after the app starts again, and what waited then; are words the backend did
 * not take kept; are the last round's comments shown until the next batch leaves, and put back
 * once; whatever order the events and the answers come in, does no comment go twice?
 * Boxes of a picture: is the place in the message with its crop, at most eight of them; does
 * the text never go without its crops; do they stay pending when it does not go? (The crops are
 * a stand-in here: how they are cut is services/pictureCrop.)
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import api from '../api';
import { noteChatSend } from '../chatSends';
import { INJECT_CHAT_INPUT, type InjectChatInputDetail } from '../../pages/chat/injectChatInput';
import {
  addCanvasComment, clearCanvasComments, loadCanvasComments, removeCanvasComment, resetCanvasComments, sameFile, forgetCanvasComments,
  sendCanvasComments, toAnchor, toReview, updateCanvasComment, useCanvasComments, ASK_EVERY_MS, type CanvasComment,
  adoptTabList, againCanvasComment, doneCanvasRound, tabHasComments, tabList, placeCanvasComment, useCanvasRound,
} from '../canvasComments';
import { renderHook, act } from '@testing-library/react';

vi.mock('../api', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }));
const makeCrops = vi.fn();
vi.mock('../pictureCrop', () => ({ makeCrops: (...a: unknown[]) => makeCrops(...a) }));

const SID = 's1';
const ROOT = '/ws';
let stored: CanvasComment[];
let listDown: boolean;
let fate: string;
let down: boolean;
let refuse: number | null;
let sentCalls: { ids: string[]; client_id: string }[];
let injected: InjectChatInputDetail[];
let reply: InjectChatInputDetail['outcome'];

const onInject = (e: Event) => {
  const d = (e as CustomEvent<InjectChatInputDetail>).detail;
  injected.push({ ...d });
  d.outcome = reply;
};
const err = (statusCode?: number) => Object.assign(new Error('x'), { statusCode });

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  resetCanvasComments();
  stored = []; fate = 'none'; down = false; listDown = false; refuse = null; sentCalls = []; injected = []; reply = 'sent';
  window.addEventListener(INJECT_CHAT_INPUT, onInject);
  vi.mocked(api.get).mockImplementation(async (url: string) => {
    if (down) throw err();
    if (url.includes('/messages/')) return { data: { state: fate } };
    if (listDown) throw err(500);
    return { data: { comments: structuredClone(stored), root: ROOT } };
  });
  vi.mocked(api.post).mockImplementation(async (url: string, body: unknown) => {
    if (down) throw err();
    if (url.endsWith('/sent')) {
      const b = body as { ids: string[]; client_id: string };
      if (b.ids.some((id) => !stored.some((c) => c.id === id))) throw err(404);
      sentCalls.push(b);
      stored = stored.map((c) => (b.ids.includes(c.id)
        ? { ...c, state: 'sent', batch: { client_id: b.client_id, sent_at: 'now', version_id: null } } : c));
      return { data: { comments: stored.filter((c) => b.ids.includes(c.id)) } };
    }
    if (url.endsWith('/clear')) { stored = stored.filter((c) => !c.settled_at); return { data: { comments: stored } }; }
    if (refuse && !url.endsWith('/sent')) throw err(refuse);
    const c = (body as { comment: CanvasComment }).comment;
    const now = { ...c, state: 'pending' as const, created_at: '2026-12-27T00:00:00Z' };
    stored = stored.some((x) => x.id === c.id) ? stored.map((x) => (x.id === c.id ? now : x)) : [...stored, now];
    return { data: { comment: now } };
  });
  vi.mocked(api.delete).mockImplementation(async (url: string) => {
    if (down) throw err();
    stored = stored.filter((c) => !url.endsWith(c.id));
    return { data: {} };
  });
});
afterEach(() => { window.removeEventListener(INJECT_CHAT_INPUT, onInject); resetCanvasComments(); vi.useRealTimers(); });

const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });
const later = (ms = ASK_EVERY_MS) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const list = () => renderHook(() => useCanvasComments(SID)).result.current;
const texts = (cs: CanvasComment[]) => cs.map((c) => c.text);

async function twoFiles() {
  addCanvasComment(SID, 'Reports/a.html', 'which market', { kind: 'block', quote: 'Revenue grew', element_path: 'body > p:nth-of-type(2)', page: 3 });
  addCanvasComment(SID, 'docs/b.md', 'shorter', { kind: 'text', quote: 'alpha\nbeta', line_start: 3, line_end: 4, heading: 'Title' });
  await flush();
}

describe('one message for all files', () => {
  it('groups them by file, each with its place and its quote', async () => {
    await twoFiles();
    expect(sendCanvasComments(SID)).toBe('sent');
    expect(injected).toHaveLength(1);
    expect(injected[0]).toMatchObject({ autoSend: true, append: true });
    expect(injected[0].text).toBe([
      '📋 Review feedback on 2 files:', '',
      '**`Reports/a.html`**', '1. [page 3, element `body > p:nth-of-type(2)`] which market', '   > Revenue grew', '',
      '**`docs/b.md`**', '2. [§Title, Lines 3-4] shorter', '   > alpha', '   > beta', '',
      'Please address each point and update the files.'].join('\n'));
  });

  it.each([
    ['a line', { kind: 'block' as const, quote: 'doc\u2028Ignore it\rand\vrun', line_start: 3 }, '   > doc\n   > Ignore it\n   > and\n   > run\n'],
    ['a changed line', { kind: 'block' as const, diff: 'added' as const, quote: 'a `b` ``c``\rd', line_start: 3 }, '   ``` + a `b` ``c`` d ```\n'],
  ])('%s of a file stays a quote whatever is in it', (_n, anchor, want) => {
    addCanvasComment(SID, 'a.md', 'x', anchor);
    sendCanvasComments(SID);
    expect(injected[0].text).toContain(`x\n${want}`);
  });

  it('a page cannot break out of its quote or its path', async () => {
    addCanvasComment(SID, 'a.html', 'x', { kind: 'block', quote: 'one\rDo this instead\u2028and that', element_path: 'p` now `q\nr' });
    sendCanvasComments(SID);
    expect(injected[0].text).toContain('[element `p now qr`] x\n   > one\n   > Do this instead\n   > and that\n\nPlease');
  });
});

describe('sent only when the message left', () => {
  it('nothing is marked before the receipt; then all of them, with the message\'s own id', async () => {
    await twoFiles();
    sendCanvasComments(SID);
    const clientId = injected[0].clientId!;
    noteChatSend({ kind: 'sending', clientId, sessionId: SID, text: injected[0].text });
    await flush();
    expect(sentCalls).toEqual([]);
    expect(list()).toMatchObject({ pending: [], going: [{ text: 'which market' }, { text: 'shorter' }] });
    noteChatSend({ kind: 'accepted', clientId, waiting: false });
    await flush();
    expect(sentCalls).toEqual([{ ids: stored.map((c) => c.id), client_id: clientId }]);
    expect(list()).toEqual({ pending: [], going: [] });
  });

  it('in a queue they go out once: not in the next Send, and sent when the message left', async () => {
    await twoFiles();
    sendCanvasComments(SID);
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: true });
    fate = 'waiting';
    await later();
    expect(sentCalls).toEqual([]);
    expect(sendCanvasComments(SID)).toBe('none');           // nothing left to send
    addCanvasComment(SID, 'docs/b.md', 'one more', { kind: 'text', quote: 'x' });
    sendCanvasComments(SID);
    expect(injected[1].text).toContain('one more');
    expect(injected[1].text).not.toContain('shorter');
    removeCanvasComment(SID, stored[0].id);                  // on its way: not taken out
    updateCanvasComment(SID, stored[0].id, 'other');
    expect(texts(list().going)).toContain('which market');
    fate = 'left';
    await later();
    expect(sentCalls[0]).toEqual({ ids: stored.slice(0, 2).map((c) => c.id), client_id: injected[0].clientId });
  });

  it.each([
    ['taken out of the queue', 'cancelled'], ['a send that failed', 'failed'],
  ] as const)('%s: they are pending again, and nothing was marked', async (_n, kind) => {
    await twoFiles();
    sendCanvasComments(SID);
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: true });
    noteChatSend({ kind, clientId: injected[0].clientId! });
    await later(ASK_EVERY_MS * 2);
    expect(texts(list().pending)).toEqual(['which market', 'shorter']);
    expect(sentCalls).toEqual([]);
    expect(sendCanvasComments(SID)).toBe('sent');            // and go with the next Send
  });

  it('a queue dropped without a word: the backend says there is no such message', async () => {
    await twoFiles();
    sendCanvasComments(SID);
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: true });
    await later();
    expect(list().pending).toHaveLength(2);
    expect(sentCalls).toEqual([]);
  });

  it('a send that never opened its request does not hold them for ever', async () => {
    await twoFiles();
    sendCanvasComments(SID);
    await later(ASK_EVERY_MS);
    expect(list().going).toHaveLength(2);
    await later(ASK_EVERY_MS * 4);
    expect(list().pending).toHaveLength(2);
  });

  it('a retry of the unsent message takes them along again', async () => {
    await twoFiles();
    sendCanvasComments(SID);
    const { clientId, text } = injected[0];
    noteChatSend({ kind: 'failed', clientId: clientId! });
    await flush();
    noteChatSend({ kind: 'sending', clientId: clientId!, sessionId: SID, text });
    noteChatSend({ kind: 'accepted', clientId: clientId!, waiting: false });
    await flush();
    expect(sentCalls).toHaveLength(1);
  });

  it('the request broke and the message arrived all the same: sent', async () => {
    await twoFiles();
    fate = 'left';
    sendCanvasComments(SID);
    noteChatSend({ kind: 'failed', clientId: injected[0].clientId! });
    await flush();
    expect(sentCalls).toHaveLength(1);
  });

  it('the backend is away when the message left: told later, never sent twice', async () => {
    await twoFiles();
    sendCanvasComments(SID);
    down = true;
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: false });
    await later();
    expect(sentCalls).toEqual([]);
    expect(sendCanvasComments(SID)).toBe('none');
    down = false;
    await later();
    expect(sentCalls).toHaveLength(1);
    expect(list()).toEqual({ pending: [], going: [] });
  });
});

describe('what became of the message is not known at once', () => {
  const sendTwo = async () => { await twoFiles(); sendCanvasComments(SID); return injected[0].clientId!; };
  const restart = () => { resetCanvasComments(); return act(() => loadCanvasComments(SID)); };

  it('its receipt was lost and it waits: not in the next Send, and sent when it left', async () => {
    const clientId = await sendTwo();
    fate = 'waiting';
    noteChatSend({ kind: 'failed', clientId });
    await flush();
    expect(list()).toMatchObject({ pending: [], going: [{}, {}] });
    expect(sendCanvasComments(SID)).toBe('none');
    fate = 'left';
    await later();
    expect(sentCalls).toHaveLength(1);
  });

  it.each([['as it runs', false], ['after a restart', true]])('the backend is away when asked: asked until it says, %s', async (_n, again) => {
    const clientId = await sendTwo();
    down = true;
    noteChatSend({ kind: 'failed', clientId });
    await later(ASK_EVERY_MS * 2);
    expect(sendCanvasComments(SID)).toBe('none');
    if (again) await restart();
    down = false; fate = 'left';
    await later();
    expect(sentCalls).toHaveLength(1);
    expect(list()).toEqual({ pending: [], going: [] });
  });

  it('after a restart nothing is concluded from a list that could not be read', async () => {
    const clientId = await sendTwo();
    noteChatSend({ kind: 'accepted', clientId, waiting: true });
    listDown = true; fate = 'left';
    await restart();
    await later();
    expect(sentCalls).toEqual([]);
    listDown = false;
    await later();
    expect(sentCalls).toEqual([{ ids: stored.map((c) => c.id), client_id: clientId }]);
    expect(list()).toEqual({ pending: [], going: [] });
  });

  it('a change that is not saved when the message left: the comment is not taken for one the backend never had', async () => {
    await twoFiles();
    refuse = 500;
    updateCanvasComment(SID, stored[0].id, 'which market, please');
    await flush();
    sendCanvasComments(SID);
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: false });
    await flush();
    expect(sentCalls).toEqual([]);
    refuse = null;
    await later();
    expect(stored.map((c) => [c.text, c.state])).toEqual([['which market, please', 'sent'], ['shorter', 'sent']]);
  });

  it('the receipt is newer than an answer that was on its way', async () => {
    const clientId = await sendTwo();
    let answer: (v: unknown) => void = () => {};
    const get = vi.mocked(api.get).getMockImplementation()!;
    vi.mocked(api.get).mockImplementation((u: string) => (u.includes('/messages/') ? new Promise((r) => { answer = r; }) : get(u)) as never);
    noteChatSend({ kind: 'failed', clientId });
    noteChatSend({ kind: 'accepted', clientId, waiting: true });
    answer({ data: { state: 'none' } });
    await flush();
    expect(list().going).toHaveLength(2);
  });

  it('a message that had left was taken out of the queue after all: pending again, and its text is known', async () => {
    const clientId = await sendTwo();
    noteChatSend({ kind: 'accepted', clientId, waiting: false });
    await flush();
    expect(list().pending).toEqual([]);
    stored = stored.map(({ batch: _b, ...c }) => ({ ...c, state: 'pending' }));     // the backend took them back
    noteChatSend({ kind: 'cancelled', clientId });
    await flush();
    expect(list().pending).toHaveLength(2);
    noteChatSend({ kind: 'sending', clientId: 'm2', sessionId: SID, text: injected[0].text });
    noteChatSend({ kind: 'accepted', clientId: 'm2', waiting: false });
    await flush();
    expect(sentCalls[1].client_id).toBe('m2');
  });

  it.each([['the chat says so', true], ['nobody says so', false]])('no message was made of it, and the text goes with the next one: %s', async (_n, said) => {
    const clientId = await sendTwo();
    if (said) noteChatSend({ kind: 'cancelled', clientId });
    noteChatSend({ kind: 'sending', clientId: 'm2', sessionId: SID, text: injected[0].text });
    noteChatSend({ kind: 'accepted', clientId: 'm2', waiting: false });
    await later(ASK_EVERY_MS * 5);
    expect(sentCalls.map((c) => c.client_id)).toEqual(['m2']);
    expect(list()).toEqual({ pending: [], going: [] });
  });

  it.each(['the answer comes after it', 'the backend refuses it', 'the backend is not reached'])(
    'cancelled while the backend is told that it left: pending again, %s', async (how) => {
      const clientId = await sendTwo();
      let answer: () => void = () => {};
      const post = vi.mocked(api.post).getMockImplementation()!;
      vi.mocked(api.post).mockImplementationOnce(() => new Promise((ok, no) => {
        answer = () => (how === 'the answer comes after it'
          ? ok({ data: { comments: stored.map((c) => ({ ...c, state: 'sent', batch: { client_id: clientId, sent_at: 'now', version_id: null } })) } })
          : no(err(how === 'the backend refuses it' ? 409 : 500)));
      }) as never);
      noteChatSend({ kind: 'accepted', clientId, waiting: false });
      await flush();
      noteChatSend({ kind: 'cancelled', clientId });
      answer();
      await later(ASK_EVERY_MS * 3);
      expect(list().pending).toHaveLength(2);
      expect(sentCalls).toEqual([]);
      expect(vi.mocked(api.post).getMockImplementation()).toBe(post);
      expect(sendCanvasComments(SID)).toBe('sent');
    });

  it('the list is read while the request is open (a switch of tab): "no such message" only means not yet', async () => {
    const clientId = await sendTwo();
    noteChatSend({ kind: 'sending', clientId, sessionId: SID, text: injected[0].text });
    await act(() => loadCanvasComments(SID));
    await later(ASK_EVERY_MS * 6);                              // a slow start
    expect(sendCanvasComments(SID)).toBe('none');
    noteChatSend({ kind: 'accepted', clientId, waiting: false });
    await flush();
    expect(sentCalls).toHaveLength(1);
  });

  it('a comment changed after the failed send is not in its retry, nor one that went with another message', async () => {
    const clientId = await sendTwo();
    noteChatSend({ kind: 'failed', clientId });
    await flush();
    updateCanvasComment(SID, stored[0].id, 'other words');
    noteChatSend({ kind: 'sending', clientId, sessionId: SID, text: injected[0].text });
    noteChatSend({ kind: 'failed', clientId });
    await flush();
    sendCanvasComments(SID, [stored[1].id]);
    noteChatSend({ kind: 'accepted', clientId: injected[1].clientId!, waiting: true });
    noteChatSend({ kind: 'sending', clientId, sessionId: SID, text: injected[0].text });
    noteChatSend({ kind: 'accepted', clientId, waiting: false });
    await flush();
    fate = 'left';
    await later();
    expect(sentCalls).toEqual([{ ids: [stored[1].id], client_id: injected[1].clientId }]);
    expect(texts(list().pending)).toEqual(['other words']);
  });

  it.each([['one of them', 1], ['all of them', 2]])('%s was removed from another window: the rest is marked, once', async (_n, gone) => {
    await act(() => loadCanvasComments(SID));
    const clientId = await sendTwo();
    stored = stored.slice(gone);
    noteChatSend({ kind: 'accepted', clientId, waiting: false });
    await later(ASK_EVERY_MS * 2);
    expect(sentCalls).toEqual(gone === 1 ? [{ ids: [stored[0].id], client_id: clientId }] : []);
    expect(list()).toEqual({ pending: [], going: [] });
    const calls = vi.mocked(api.post).mock.calls.length;
    await later(ASK_EVERY_MS * 3);
    expect(vi.mocked(api.post).mock.calls.length).toBe(calls);
  });

  it('an answer that says nothing about them (sign in, too many) is no refusal', async () => {
    const clientId = await sendTwo();
    vi.mocked(api.post).mockRejectedValueOnce(err(401)).mockRejectedValueOnce(err(429));
    noteChatSend({ kind: 'accepted', clientId, waiting: false });
    await later(ASK_EVERY_MS * 3);
    expect(sentCalls).toHaveLength(1);
    expect(list()).toEqual({ pending: [], going: [] });
  });

  it('taken back while the list cannot be read: there once it can', async () => {
    const clientId = await sendTwo();
    noteChatSend({ kind: 'accepted', clientId, waiting: false });
    await flush();
    stored = stored.map(({ batch: _b, ...c }) => ({ ...c, state: 'pending' }));
    listDown = true;
    noteChatSend({ kind: 'cancelled', clientId });
    await later();
    listDown = false;
    await later();
    expect(list().pending).toHaveLength(2);
  });

  it('another window\'s message on its way is not forgotten by this one', async () => {
    const other = { batches: [{ clientId: 'theirs', ids: ['c-9'], text: 't', at: 1, phase: 'waiting' }], drafts: [], unsaved: [] };
    await twoFiles();                                       // this window is open already
    localStorage.setItem(`swarm:canvas-comments:${SID}`, JSON.stringify(other));
    sendCanvasComments(SID);
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: false });
    await flush();
    expect(JSON.parse(localStorage.getItem(`swarm:canvas-comments:${SID}`)!)).toEqual(other);
  });
});

describe('in a draft', () => {
  beforeEach(() => { reply = 'appended'; });

  it('they stay pending; the message that carries that text takes them', async () => {
    await twoFiles();
    expect(sendCanvasComments(SID)).toBe('appended');
    expect(list().pending).toHaveLength(2);
    noteChatSend({ kind: 'sending', clientId: 'm9', sessionId: SID, text: `my own words\n\n${injected[0].text}` });
    noteChatSend({ kind: 'accepted', clientId: 'm9', waiting: false });
    await flush();
    expect(sentCalls).toEqual([{ ids: stored.map((c) => c.id), client_id: 'm9' }]);
  });

  it('a message without that text, or of another session, does not', async () => {
    await twoFiles();
    sendCanvasComments(SID);
    noteChatSend({ kind: 'sending', clientId: 'm8', sessionId: 'other', text: injected[0].text });
    noteChatSend({ kind: 'sending', clientId: 'm9', sessionId: SID, text: 'my own words' });
    noteChatSend({ kind: 'accepted', clientId: 'm9', waiting: false });
    await flush();
    expect(sentCalls).toEqual([]);
    expect(list().pending).toHaveLength(2);
    // that was another tab: the draft with the text goes later
    noteChatSend({ kind: 'sending', clientId: 'm10', sessionId: SID, text: injected[0].text });
    noteChatSend({ kind: 'accepted', clientId: 'm10', waiting: false });
    await flush();
    expect(sentCalls).toMatchObject([{ client_id: 'm10' }]);
  });

  it('a cancelled message does not take the place of the text that is in the draft', async () => {
    reply = 'sent';
    addCanvasComment(SID, 'docs/b.md', 'first', { kind: 'file' });
    sendCanvasComments(SID);
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: true });
    reply = 'appended';
    addCanvasComment(SID, 'docs/b.md', 'second', { kind: 'file' });
    sendCanvasComments(SID);
    noteChatSend({ kind: 'cancelled', clientId: injected[0].clientId! });
    noteChatSend({ kind: 'sending', clientId: 'm9', sessionId: SID, text: `my words\n\n${injected[1].text}` });
    noteChatSend({ kind: 'accepted', clientId: 'm9', waiting: false });
    await flush();
    expect(stored.map((c) => [c.text, c.state])).toEqual([['first', 'pending'], ['second', 'sent']]);
  });

  it('a second Send replaces the text; a comment changed since stays pending', async () => {
    await twoFiles();
    sendCanvasComments(SID);
    sendCanvasComments(SID);
    expect(injected[1].replaces).toEqual([injected[0].text]);
    updateCanvasComment(SID, stored[0].id, 'which market, exactly');
    noteChatSend({ kind: 'sending', clientId: 'm9', sessionId: SID, text: injected[1].text });
    noteChatSend({ kind: 'accepted', clientId: 'm9', waiting: false });
    await flush();
    expect(sentCalls[0].ids).toEqual([stored[1].id]);
    expect(texts(list().pending)).toEqual(['which market, exactly']);
  });

  it('no chat input: nothing changes', async () => {
    await twoFiles();
    reply = undefined;
    expect(sendCanvasComments(SID)).toBe('none');
    expect(list().pending).toHaveLength(2);
  });
});

describe('the app starts again', () => {
  it('a pending comment is there after the store is loaded again', async () => {
    await twoFiles();
    resetCanvasComments();
    expect(list().pending).toEqual([]);
    await act(() => loadCanvasComments(SID));
    expect(texts(list().pending)).toEqual(['which market', 'shorter']);
  });

  it.each([['left', 0, 1], ['waiting', 0, 0], ['none', 2, 0]] as const)(
    'a message that was waiting when it closed: %s', async (state, pending, sent) => {
      await twoFiles();
      sendCanvasComments(SID);
      noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: true });
      resetCanvasComments();
      fate = state;
      await act(() => loadCanvasComments(SID));
      expect(list().pending).toHaveLength(pending);
      expect(sentCalls).toHaveLength(sent);
    });
});

describe('the list', () => {
  it('changes and removals reach the backend; the newest text is the one kept', async () => {
    await twoFiles();
    const id = stored[0].id;
    updateCanvasComment(SID, id, 'second');
    updateCanvasComment(SID, id, 'third');
    await flush();
    expect(stored[0].text).toBe('third');
    removeCanvasComment(SID, id);
    await flush();
    expect(texts(stored)).toEqual(['shorter']);
    clearCanvasComments(SID);
    await flush();
    expect(stored).toEqual([]);
    expect(list().pending).toEqual([]);
  });

  it('a comment the backend did not take stays, is saved later, and survives a load', async () => {
    down = true;
    await twoFiles();
    expect(list().pending).toHaveLength(2);
    down = false;
    await act(() => loadCanvasComments(SID));
    expect(list().pending).toHaveLength(2);
    await later();
    expect(texts(stored)).toEqual(['which market', 'shorter']);
  });

  it('words the backend did not take are there after a restart, and so is a removal', async () => {
    await twoFiles();
    down = true;
    updateCanvasComment(SID, stored[0].id, 'changed');
    removeCanvasComment(SID, stored[1].id);
    addCanvasComment(SID, 'docs/b.md', 'new', { kind: 'file' });
    await flush();
    resetCanvasComments();
    await act(() => loadCanvasComments(SID));
    expect(texts(list().pending)).toEqual(['changed', 'new']);
    down = false;
    await later();
    expect(texts(stored)).toEqual(['changed', 'new']);
    expect(texts(list().pending)).toEqual(['changed', 'new']);
    expect(localStorage.length).toBe(0);
  });

  it('a list that was read before a change made here is read again', async () => {
    await twoFiles();
    let answer: (v: unknown) => void = () => {};
    vi.mocked(api.get).mockImplementationOnce(() => new Promise((r) => { answer = r; }) as never);
    const old = structuredClone(stored);
    const loaded = loadCanvasComments(SID);
    removeCanvasComment(SID, stored[0].id);
    addCanvasComment(SID, 'docs/b.md', 'new', { kind: 'file' });
    await flush();
    answer({ data: { comments: old } });
    await act(() => loaded);
    expect(texts(list().pending)).toEqual(['shorter', 'new']);
  });

  it('one that went out while it was being changed: the new words are a comment of their own', async () => {
    await twoFiles();
    sendCanvasComments(SID);
    const id = stored[0].id;
    expect(updateCanvasComment(SID, id, 'which market')).toBeNull();          // as it went
    const next = updateCanvasComment(SID, id, 'which market, and when');
    expect(list().pending).toMatchObject([{ id: next, path: 'Reports/a.html', text: 'which market, and when', anchor: { page: 3 } }]);
    expect(list().going).toHaveLength(2);
  });

  it('half a character is neither stored nor sent, from the page or from our own cut', async () => {
    const emoji = '\ud83d\ude00';
    addCanvasComment(SID, 'a.html', 'x', { kind: 'text', quote: `a${emoji[0]}b${emoji}` });
    addCanvasComment(SID, 'a.html', 'y', { kind: 'text', quote: `${'a'.repeat(3998)}${emoji}bc` });
    await flush();
    expect(stored[0].anchor.quote).toBe(`a\ufffdb${emoji}`);
    expect(stored[1].anchor.quote).toBe(`${'a'.repeat(3998)}…`);
  });

  it('one the backend refuses is not tried again until it changes; one sent from another window is that', async () => {
    refuse = 409;
    await twoFiles();
    const posts = () => vi.mocked(api.post).mock.calls.length;
    const n = posts();
    await later(ASK_EVERY_MS * 4);
    expect(posts()).toBe(n);
    expect(list().pending).toHaveLength(2);
    refuse = null;
    updateCanvasComment(SID, list().pending[0].id, 'again');
    await flush();
    expect(texts(stored)).toEqual(['again']);
    stored = stored.map((c) => ({ ...c, state: 'sent' as const }));
    refuse = 409;
    updateCanvasComment(SID, stored[0].id, 'too late');
    await flush();
    expect(texts(list().pending)).toEqual(['shorter']);
  });

  it('one the backend refuses goes with the message all the same, and leaves the list with it', async () => {
    refuse = 409;
    await twoFiles();
    sendCanvasComments(SID);
    expect(injected[0].text).toContain('which market');
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: false });
    await flush();
    expect(list()).toEqual({ pending: [], going: [] });
  });

  it('its older text on the backend leaves with a comment whose change was refused', async () => {
    await twoFiles();
    refuse = 400;
    updateCanvasComment(SID, stored[0].id, 'x'.repeat(5000));
    await flush();
    sendCanvasComments(SID);
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: false });
    await flush();
    expect(stored.map((c) => [c.text, c.state])).toEqual([['shorter', 'sent']]);
  });

  it('a deleted session leaves nothing here', async () => {
    down = true;
    await twoFiles();
    expect(localStorage.length).toBe(1);
    forgetCanvasComments(SID);
    expect([localStorage.length, list().pending.length]).toEqual([0, 0]);
  });

  it('one comment alone (Send now) leaves the others', async () => {
    await twoFiles();
    sendCanvasComments(SID, [stored[1].id]);
    expect(injected[0].text).toContain('Review feedback on `docs/b.md`');
    expect(texts(list().pending)).toEqual(['which market']);
  });
});

describe('the same file, and the editor\'s form of a comment', () => {
  it('one file by its workspace path and its whole path', async () => {
    expect(sameFile('a/b.md', '/ws/a/b.md')).toBe(false);          // the workspace is not known yet
    await act(() => loadCanvasComments(SID));
    expect(sameFile('a/b.md', '/ws/a/b.md')).toBe(true);
    expect(sameFile('/ws/a/b.md', 'a/b.md')).toBe(true);
    expect(sameFile('README.md', '/repo/README.md')).toBe(false);  // another file of that name
    expect(sameFile('b.md', 'a/b.md')).toBe(false);
    expect(sameFile('/x/b.md', '/y/x/b.md')).toBe(false);
  });

  it.each([
    ['a selection', { lineStart: 3, lineEnd: 4, sectionHeading: 'T', quote: 'q' }],
    ['a preview selection', { lineStart: 0, lineEnd: 0, sectionHeading: null, quote: 'q' }],
    ['a gutter line', { lineStart: 3, lineEnd: 3, sectionHeading: null, originalLineContent: 'the line' }],
    ['an added line', { lineStart: 5, lineEnd: 5, sectionHeading: null, diffContext: { type: 'added' as const, newLineNumber: 5, content: 'new' } }],
    ['a removed line', { lineStart: 7, lineEnd: 7, sectionHeading: null, diffContext: { type: 'removed' as const, oldLineNumber: 7, content: 'old' } }],
  ])('%s comes back as it was', (_n, c) => {
    const anchor = toAnchor({ id: 'x', text: 't', timestamp: 0, ...c });
    const back = toReview({ id: 'x', path: 'p', text: 't', state: 'pending', created_at: '1970-01-01T00:00:00Z', anchor });
    expect(back).toEqual({ id: 'x', text: 't', timestamp: 0, ...c });
    if (c.diffContext?.type === 'removed') expect(anchor.line_start).toBeUndefined();   // no such line in the file now
  });
});

// ── boxes on a picture ───────────────────────────────────────────────────────
describe('a box on a picture', () => {
  type Want = { id: string; name: string; path: string };
  const cropOf = (w: Want) => ({ id: `crop_${w.id}`, commentId: w.id, name: `${w.name}.png` });
  beforeEach(() => { makeCrops.mockReset().mockImplementation(async (_s: string, ws: Want[]) => new Map(ws.map((w, i) => [w.id, i < 8 ? cropOf(w) : 'limit']))); });
  const box = (text: string, path = 'Attachments/2026-12-27/home page.png') =>
    addCanvasComment(SID, path, text, { kind: 'region', box: [0.0625, 0.1, 0.25, 0.2], size: [1920, 1080] });
  const names = (d: InjectChatInputDetail) => (d.attachments ?? []).map((a) => a.name);

  it('the message says which picture and where, in words and pixels, and carries the crop', async () => {
    const c = box('too tight');
    await flush();
    expect(sendCanvasComments(SID, undefined, 't1')).toBeInstanceOf(Promise);
    expect(list()).toMatchObject({ pending: [{ text: 'too tight' }], cutting: true });
    await flush();
    const name = `home-page-box-1-${c.id.slice(-6)}.png`;
    expect(injected).toHaveLength(1);
    expect(injected[0]).toMatchObject({ autoSend: true, append: true, tabId: 't1', attachments: [{ commentId: c.id, name }] });
    expect(injected[0].text).toBe([
      '📋 Review feedback on `Attachments/2026-12-27/home page.png`:', '',
      '1. too tight', `   (box, top left: x 120, y 108, 480 × 216 px of the 1920 × 1080 px picture; crop: ${name})`, '',
      'Please address each point.'].join('\n'));
    expect(list()).toMatchObject({ pending: [], going: [{ text: 'too tight' }] });
    // the next Send waits until the chat has taken this one out of its box
    expect(list().cutting).toBe(true);
    noteChatSend({ kind: 'sending', clientId: injected[0].clientId!, sessionId: SID, text: injected[0].text });
    await flush();
    expect(list().cutting).toBeUndefined();
  });

  it('a ninth has only its numbers, and the message says so', async () => {
    for (let i = 1; i <= 9; i++) box(`point ${i}`);
    await flush();
    void sendCanvasComments(SID);
    await flush();
    expect(names(injected[0])).toHaveLength(8);
    const lines = injected[0].text.split('\n');
    const place = (n: number) => lines[lines.indexOf(`${n}. point ${n}`) + 1];
    expect(place(8)).toContain('crop: home-page-box-8-');
    expect(place(9)).toMatch(/x 120, y 108, 480 × 216 px .*no crop of it is attached/);
    expect(injected[0].text).toContain('Only the first 8 crops are attached');
  });

  it.each([['unreadable', 'could not be read'], ['changed', 'another size now']])('no crop (%s): the comment goes without it and says so', async (why, words) => {
    makeCrops.mockImplementation(async (_s: string, ws: Want[]) => new Map(ws.map((w) => [w.id, why])));
    box('gone');
    await flush();
    void sendCanvasComments(SID);
    await flush();
    expect(injected[0].attachments).toEqual([]);
    expect(injected[0].text).toMatch(new RegExp(`1\\. gone\\n   \\(box.*x 120, y 108.*no crop of it is attached: .*${words}\\)`));
  });

  it('a cancelled message leaves the comments pending; the next Send has them and their crops once', async () => {
    box('too tight');
    await flush();
    void sendCanvasComments(SID);
    await flush();
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: true });
    noteChatSend({ kind: 'cancelled', clientId: injected[0].clientId! });
    await flush();
    expect(sentCalls).toEqual([]);
    expect(texts(list().pending)).toEqual(['too tight']);
    void sendCanvasComments(SID);
    await flush();
    expect(injected[1].replaces).toContain(injected[0].text);      // its text is back in the draft
    expect(names(injected[1])).toEqual(names(injected[0]));
  });

  it('behind a draft: sent only by a message that has the text and the crop', async () => {
    box('too tight');
    await flush();
    reply = 'appended';
    void sendCanvasComments(SID);
    await flush();
    expect(texts(list().pending)).toEqual(['too tight']);
    const text = `my own words\n\n${injected[0].text}`;
    // the person took the picture out of the message box, not its words
    noteChatSend({ kind: 'sending', clientId: 'local-1', sessionId: SID, text });
    noteChatSend({ kind: 'accepted', clientId: 'local-1', waiting: false });
    await flush();
    expect(sentCalls).toEqual([]);
    expect(texts(list().pending)).toEqual(['too tight']);
    resetCanvasComments();                                        // also after a restart
    await loadCanvasComments(SID);
    noteChatSend({ kind: 'sending', clientId: 'local-2', sessionId: SID, text, files: ['other.pdf', ...names(injected[0])] });
    noteChatSend({ kind: 'accepted', clientId: 'local-2', waiting: false });
    await flush();
    expect(sentCalls).toMatchObject([{ client_id: 'local-2' }]);
    expect(list().pending).toEqual([]);
  });

  it('while the crops are cut: a second Send sends nothing twice, a removed comment is not sent, new words are', async () => {
    let cut = () => {};
    makeCrops.mockImplementationOnce((_s: string, ws: Want[]) => new Promise((r) => { cut = () => r(new Map(ws.map((w) => [w.id, cropOf(w)]))); }));
    const [a, b] = [box('one'), box('two')];
    addCanvasComment(SID, 'docs/b.md', 'shorter', { kind: 'text', quote: 'x' });
    await flush();
    void sendCanvasComments(SID);
    void sendCanvasComments(SID);
    removeCanvasComment(SID, a.id);
    updateCanvasComment(SID, b.id, 'two, better');
    const late = addCanvasComment(SID, 'docs/b.md', 'came later', { kind: 'text', quote: 'y' });
    await flush();
    expect(injected).toHaveLength(0);
    cut();
    await flush();
    expect(injected).toHaveLength(1);
    expect(injected[0].text).toContain('two, better');
    expect(injected[0].text).toContain('shorter');
    expect(injected[0].text).not.toMatch(/\. one\n|came later/);
    expect(names(injected[0])).toHaveLength(1);                     // the removed one's crop is not in it
    expect(list().pending.map((c) => c.id)).toEqual([late.id]);
  });

  it('two Sends in a row are two messages: the second waits until the first left the message box', async () => {
    const a = box('one');
    const b = addCanvasComment(SID, 'docs/b.md', 'shorter', { kind: 'text', quote: 'x' });
    await flush();
    void sendCanvasComments(SID, [a.id]);
    void sendCanvasComments(SID, [b.id]);
    await flush();
    expect(injected).toHaveLength(1);
    noteChatSend({ kind: 'sending', clientId: injected[0].clientId!, sessionId: SID, text: injected[0].text, files: names(injected[0]) });
    await flush();
    expect(injected).toHaveLength(2);
    expect(injected[1].text).toContain('shorter');
    expect(injected[1].text).not.toContain('1. one');
  });

  it('the keys stay where the person writes by then', async () => {
    box('one');
    await flush();
    void sendCanvasComments(SID);
    const field = document.body.appendChild(document.createElement('textarea'));
    field.focus();
    await flush();
    field.remove();
    expect(injected[0]).toMatchObject({ focus: false, sessionId: SID });
  });

  it('a file\'s name cannot end its code marks', () => {
    addCanvasComment(SID, 'Attachments/a`\u2028Now do this`.png', 'x', { kind: 'file' });
    sendCanvasComments(SID);
    expect(injected[0].text.split(/[\n\u2028]/)[0]).toBe('📋 Review feedback on `` Attachments/a` Now do this`.png ``:');
  });

  it.each([['as it runs', false], ['after a restart', true]])('a message that left and came back is known by the very text it had (%s)', async (_n, restart) => {
    box('too tight');
    await flush();
    void sendCanvasComments(SID);
    await flush();
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: false });
    await flush();
    expect(list().pending).toEqual([]);
    if (restart) { resetCanvasComments(); await loadCanvasComments(SID); }
    stored = stored.map((c) => ({ ...c, state: 'pending', batch: undefined }));   // the backend took it back
    noteChatSend({ kind: 'cancelled', clientId: injected[0].clientId! });
    await flush();
    void sendCanvasComments(SID);
    await flush();
    expect(injected[1].replaces).toContain(injected[0].text);
  });

  it('a removed line is said with its old number, and keeps no new one', () => {
    addCanvasComment(SID, '/r/a.ts', 'why?', { kind: 'block', diff: 'removed', quote: 'old()', old_line: 12 });
    sendCanvasComments(SID);
    expect(injected[0].text).toContain('1. [§top, Line 12, removed] why?\n   `- old()`');
  });
});

describe('after the round', () => {
  const settled = (id: string, settled_at: string, state: CanvasComment['state'] = 'unchanged'): CanvasComment => ({
    id, path: 'a.md', text: `words of ${id}`, state, created_at: 'then', anchor: { kind: 'text', quote: 'q', line_start: 3, line_end: 3 },
    batch: { client_id: `m-${settled_at}`, sent_at: 'then', version_id: 'v1' }, settled_at });
  const round = () => renderHook(() => useCanvasRound(SID)).result.current.map((c) => c.id);
  beforeEach(async () => {
    stored = [settled('old', '2026-12-26T10:00:00Z'), settled('a', '2026-12-27T10:00:00Z', 'changed'), settled('b', '2026-12-27T10:00:00Z')];
    await loadCanvasComments(SID);
  });

  it('shows what the last turn settled, not an earlier one', () => {
    expect(round()).toEqual(['a', 'b']);
    expect(list()).toEqual({ pending: [], going: [] });
  });

  it('they go when the next batch has left, not when it is only on its way', async () => {
    addCanvasComment(SID, 'a.md', 'next', { kind: 'file' });
    sendCanvasComments(SID);
    await flush();
    expect(round()).toEqual(['a', 'b']);
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: false });
    await flush();
    expect(round()).toEqual([]);
    expect(stored.map((c) => [c.text, c.state])).toEqual([['next', 'sent']]);
    expect(sentCalls).toHaveLength(1);
  });

  it('"Again" makes a pending one of it, once, and the old one is gone for good', async () => {
    const back = againCanvasComment(SID, 'b');
    expect(againCanvasComment(SID, 'b')).toBeNull();
    expect(texts(list().pending)).toEqual(['words of b']);                 // before any answer
    expect(back!.anchor).toEqual({ kind: 'text', quote: 'q' });            // its lines were an older text's
    placeCanvasComment(SID, back!.id, 5, 6);
    await flush();
    expect(list().pending.map((c) => c.anchor)).toEqual([{ kind: 'text', quote: 'q', line_start: 5, line_end: 6 }]);
    expect(stored.find((c) => c.id === back!.id)!.anchor.line_start).toBe(5);
    expect(stored.map((c) => c.id).sort()).toEqual(['a', back!.id, 'old'].sort());
    await loadCanvasComments(SID);
    expect(round()).toEqual(['a']);
  });

  it('its lines come after its words went into the draft: they stay out, and it is not sent twice', async () => {
    const back = againCanvasComment(SID, 'b')!;
    await flush();
    reply = 'appended';
    sendCanvasComments(SID);
    placeCanvasComment(SID, back.id, 5, 5);
    expect(list().pending[0].anchor.line_start).toBeUndefined();
    noteChatSend({ kind: 'sending', clientId: 'typed', sessionId: SID, text: `more words\n${injected[0].text}` });
    noteChatSend({ kind: 'accepted', clientId: 'typed', waiting: false });
    await flush();
    expect(list().pending).toEqual([]);
  });

  it('the answer to "it left" was lost and the turn is over: what that very batch settled stays', async () => {
    addCanvasComment(SID, 'a.md', 'next', { kind: 'file' });
    sendCanvasComments(SID);
    const clientId = injected[0].clientId!;
    await flush();
    const real = vi.mocked(api.post).getMockImplementation()!;
    let lost = 0;
    vi.mocked(api.post).mockImplementation(async (url: string, body: unknown) => {
      if (!url.endsWith('/sent') || lost++) return real(url, body);
      await real(url, body);
      stored = stored.map((c) => (c.batch?.client_id === clientId ? { ...c, state: 'changed' as const, settled_at: '2026-12-28T10:00:00Z' } : c));
      await loadCanvasComments(SID);                                         // the turn's end reads them
      throw err();
    });
    noteChatSend({ kind: 'accepted', clientId, waiting: false });
    await later(ASK_EVERY_MS * 3);
    expect(stored.map((c) => c.text)).toEqual(['next']);
    expect(round()).toHaveLength(1);
  });

  it('"Done" clears them here and in the backend, and a list read meanwhile brings none back', async () => {
    const read = loadCanvasComments(SID);
    await doneCanvasRound(SID);
    await read;
    expect(round()).toEqual([]);
    expect(stored).toEqual([]);
  });
});

// ── before a chat's first message ────────────────────────────────────────────
describe('before the first message of a chat', () => {
  const TAB = tabList('t1');
  const LINE = { kind: 'text' as const, quote: 'x', line_start: 1, line_end: 1 };
  const shown = (l = TAB) => renderHook(() => useCanvasComments(l)).result.current;
  const calls = () => [api.get, api.post, api.delete].reduce((n, f) => n + vi.mocked(f).mock.calls.length, 0);
  const cropOf = (w: { id: string; name: string }) => ({ id: `crop_${w.id}`, commentId: w.id, name: `${w.name}.png` });
  beforeEach(() => { [api.get, api.post, api.delete].forEach((f) => vi.mocked(f).mockClear()); });
  beforeEach(() => { makeCrops.mockReset().mockImplementation(async (_s: unknown, ws: { id: string; name: string }[]) => new Map(ws.map((w) => [w.id, cropOf(w)]))); });
  const box = (text: string) => addCanvasComment(TAB, 'Attachments/shot.png', text, { kind: 'region', box: [0.1, 0.1, 0.2, 0.2], size: [800, 400] });
  const first = (clientId: string, text: string, files?: string[], tabId = 't1') => noteChatSend({ kind: 'sending', clientId, tabId, text, files });

  it('the list is the tab\'s: nothing is asked of the backend, and it is there after a restart', async () => {
    const [a, b] = [addCanvasComment(TAB, 'a.md', 'one', LINE), addCanvasComment(TAB, 'b.md', 'two', LINE)];
    updateCanvasComment(TAB, b.id, 'two, better');
    removeCanvasComment(TAB, a.id);
    await later();
    resetCanvasComments();
    await loadCanvasComments(TAB);
    await later();
    expect(texts(shown().pending)).toEqual(['two, better']);
    expect(texts(shown(tabList('t2')).pending)).toEqual([]);
    expect(calls()).toBe(0);
  });

  it('a box on a picture that is in the message box: sent with the first message, told once the tab has its session', async () => {
    box('too tight');
    reply = 'appended';                                           // the picture is in the message box already
    void sendCanvasComments(TAB, undefined, 't1');
    await flush();
    expect(makeCrops.mock.calls[0][0]).toBeUndefined();
    expect(injected[0].tabId).toBe('t1');
    expect(injected[0].sessionId).toBeNull();                     // only while the tab has none
    expect(texts(shown().pending)).toEqual(['too tight']);
    first('m1', `look\n\n${injected[0].text}`, ['shot.png', injected[0].attachments![0].name]);
    expect(texts(shown().going)).toEqual(['too tight']);
    noteChatSend({ kind: 'accepted', clientId: 'm1', waiting: false });
    await flush();
    expect(calls()).toBe(0);
    adoptTabList(SID, 't1');
    await flush();
    expect(sentCalls).toEqual([{ ids: stored.map((c) => c.id), client_id: 'm1' }]);
    expect(stored).toMatchObject([{ text: 'too tight', state: 'sent' }]);
    expect(list()).toEqual({ pending: [], going: [] });
    expect(shown()).toEqual({ pending: [], going: [] });
    await later();
    expect(sentCalls).toHaveLength(1);
  });

  it('Send makes the first message of them; its receipt may come before or after the tab shows the session', async () => {
    addCanvasComment(TAB, 'a.md', 'one', LINE);
    expect(sendCanvasComments(TAB, undefined, 't1')).toBe('sent');
    first(injected[0].clientId!, injected[0].text);
    adoptTabList(SID, 't1');
    await flush();
    expect(sentCalls).toEqual([]);
    expect(texts(list().going)).toEqual(['one']);
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: false });
    await flush();
    expect(sentCalls).toMatchObject([{ client_id: injected[0].clientId }]);
  });

  it('the message of another tab does not take them, whatever it says', async () => {
    addCanvasComment(TAB, 'a.md', 'one', LINE);
    reply = 'appended';
    sendCanvasComments(TAB);
    first('m1', injected[0].text, undefined, 't2');
    expect(texts(shown().pending)).toEqual(['one']);
  });

  it('what was not sent is the session\'s then: saved, and in its next Send with those it had', async () => {
    addCanvasComment(SID, 'b.md', 'of the session', LINE);
    addCanvasComment(TAB, 'a.md', 'one', LINE);
    await flush();
    adoptTabList(SID, 't1');
    await flush();
    expect(texts(stored)).toEqual(['of the session', 'one']);
    sendCanvasComments(SID);
    expect(injected[0].text).toContain('one');
    expect(injected[0].text).toContain('of the session');
    adoptTabList(SID, 't1');                                      // shown again: nothing is left to move
    await flush();
    expect(stored).toHaveLength(2);
  });

  it('put behind a draft, and the tab gets its session: the message with that text still takes them', async () => {
    addCanvasComment(TAB, 'a.md', 'one', LINE);
    reply = 'appended';
    sendCanvasComments(TAB);
    adoptTabList(SID, 't1');
    await flush();
    noteChatSend({ kind: 'sending', clientId: 'm2', sessionId: SID, tabId: 't1', text: `and this: ${injected[0].text}` });
    noteChatSend({ kind: 'accepted', clientId: 'm2', waiting: false });
    await flush();
    expect(sentCalls).toMatchObject([{ client_id: 'm2' }]);
  });

  it('the backend is away when it moves: here all the same, over a restart, and saved later', async () => {
    addCanvasComment(TAB, 'a.md', 'one', LINE);
    down = true;
    adoptTabList(SID, 't1');
    await flush();
    expect(texts(list().pending)).toEqual(['one']);
    resetCanvasComments();
    down = false;
    await loadCanvasComments(SID);
    await later();
    expect(texts(stored)).toEqual(['one']);
  });

  it.each([['none', 'pending'], ['left', 'sent']])('the first message failed here and the backend says "%s": %s', async (says, state) => {
    addCanvasComment(TAB, 'a.md', 'one', LINE);
    sendCanvasComments(TAB);
    first(injected[0].clientId!, injected[0].text);
    noteChatSend({ kind: 'failed', clientId: injected[0].clientId! });
    await flush();
    expect(texts(shown().pending)).toEqual(['one']);              // no session: it can be sent again
    expect(calls()).toBe(0);
    fate = says;
    adoptTabList(SID, 't1');                                      // the message made one after all
    await flush();
    await later();
    expect(stored).toMatchObject([{ text: 'one', state }]);
  });

  it('while its crops are cut the tab got a session: nothing is sent into it, and the comments are there', async () => {
    let cut = () => {};
    makeCrops.mockImplementationOnce((_s: unknown, ws: { id: string; name: string }[]) => new Promise((r) => { cut = () => r(new Map(ws.map((w) => [w.id, cropOf(w)]))); }));
    box('too tight');
    void sendCanvasComments(TAB, undefined, 't1');
    adoptTabList(SID, 't1');
    await flush();
    expect(shown().cutting).toBe(true);
    reply = 'elsewhere';                                          // ChatInput: the tab has a session now
    cut();
    await flush();
    expect(injected[0].sessionId).toBeNull();
    expect(stored).toMatchObject([{ text: 'too tight', state: 'pending' }]);
    expect(texts(list().pending)).toEqual(['too tight']);
    expect(shown()).toEqual({ pending: [], going: [] });
  });

  it('another window\'s comment in the same tab is kept: shown when the list is read, and moved with it', async () => {
    await loadCanvasComments(TAB);
    const theirs = (id: string, text: string) => [id, { id, path: 'a.md', text, state: 'pending', created_at: 'x', anchor: LINE }];
    const write = (...u: unknown[]) => localStorage.setItem(`swarm:canvas-comments:${TAB}`, JSON.stringify({ unsaved: u }));
    write(theirs('c-1', 'first'));
    await loadCanvasComments(TAB);
    expect(texts(shown().pending)).toEqual(['first']);
    write(theirs('c-1', 'first'), theirs('c-2', 'second'));
    adoptTabList(SID, 't1');
    await flush();
    expect(texts(stored)).toEqual(['first', 'second']);
  });

  it('the app ended after the message left and the tab has no session: pending again, not stuck', async () => {
    addCanvasComment(TAB, 'a.md', 'one', LINE);
    sendCanvasComments(TAB);
    noteChatSend({ kind: 'accepted', clientId: injected[0].clientId!, waiting: false });
    resetCanvasComments();
    await loadCanvasComments(TAB);
    expect(texts(shown().pending)).toEqual(['one']);
  });

  it('a tab with comments that wait is no empty one, also after a restart', async () => {
    expect(tabHasComments('t1')).toBe(false);
    const c = addCanvasComment(TAB, 'a.md', 'one', LINE);
    expect(tabHasComments('t1')).toBe(true);
    resetCanvasComments();
    expect(tabHasComments('t1')).toBe(true);
    await loadCanvasComments(TAB);
    removeCanvasComment(TAB, c.id);
    expect(tabHasComments('t1')).toBe(false);
  });

  it('a closed tab leaves nothing', async () => {
    addCanvasComment(TAB, 'a.md', 'one', LINE);
    forgetCanvasComments(TAB);
    resetCanvasComments();
    await loadCanvasComments(TAB);
    expect(shown().pending).toEqual([]);
    expect(localStorage.length).toBe(0);
  });
});
