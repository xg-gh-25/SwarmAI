/**
 * canvasComments — the one list of a chat session's comments on its files that were not sent
 * yet, and their way into a chat message (design
 * docs/design/2026-12-27-canvas-review-in-place.md §3, §6).
 *
 * The backend keeps the list (`/canvas/session/{sid}/comments`), so a comment outlives a
 * switch of file or tab, a closed Canvas and a restart. A change shows here at once and is
 * saved behind it; one the backend did not take stays in the list and is tried again.
 *
 * **Sent only when the message left.** `sendCanvasComments` puts the comments of all files
 * into one chat message with an id of its own. From then on they are "going out": not in the
 * next Send, and not changed. What happens to the message decides (services/chatSends):
 *
 * - its receipt says it left → `/comments/sent` with that id, then they leave the list;
 * - it waits in the queue, or its request ended without a receipt → they keep going out, and
 *   the backend is asked every `ASK_EVERY_MS` until it says what became of it, also after a
 *   restart;
 * - it was cancelled, or there is no such message → they are pending again. A retry of the
 *   same message takes them along again;
 * - its text is in the person's draft (put behind what they were typing, or given back) →
 *   they stay pending. The message that later carries that very text is theirs, whichever
 *   tab sends it; a new Send replaces the text in the draft.
 *
 * A comment on a box of a picture goes with a crop of the box (services/pictureCrop), made just
 * before the message is: that Send is answered a moment later. The crops are images of that very
 * message. Behind a draft they are in the message box with their text, and a message that
 * carries the text without them leaves the comments pending.
 *
 * What the backend does not know yet (what is going out, what is in a draft, a comment it did
 * not take) is kept in localStorage, so a restart loses none of it.
 *
 * **Before a chat's first message** there is no session, and the backend knows nothing of it:
 * the list is the tab's (`tabList`), whole in localStorage. Once the tab gets a session, shown
 * or not, the list becomes the session's (`adoptTabList`), and a message that left is told then.
 *
 * **After the round** (§4): the turn that read them settles the comments. Those of the last
 * round (`useCanvasRound`) stay until the person is done with them, or the next batch leaves; one that was
 * not answered can be put back into the list, once (`againCanvasComment`).
 *
 * Only a click of the person's calls anything here. An HTML page's messages never do
 * (components/file-viewer/htmlPage).
 *
 * @exports useCanvasComments, useCanvasRound, loadCanvasComments, addCanvasComment, updateCanvasComment,
 *   removeCanvasComment, clearCanvasComments, sendCanvasComments, canvasComment, byFile, onPage,
 *   againCanvasComment, placeCanvasComment, doneCanvasRound, forgetCanvasComments, tabList, adoptTabList, tabHasComments, sameFile, toReview, toAnchor, resetCanvasComments, ASK_EVERY_MS, and the types
 */
import { useSyncExternalStore } from 'react';
import api from './api';
import { newClientId } from './clientId';
import { subscribeChatSends, type ChatSend } from './chatSends';
import { makeCrops, type Crop } from './pictureCrop';
import { dispatchInjectChatInput, type InjectOutcome } from '../pages/chat/injectChatInput';
import { placeOf, toPixels, type Box } from '../utils/pictureBox';
import { formatReview, hasLines, REGION_MARK, type ReviewComment } from '../utils/reviewMessage';
import { cutText, wellFormed } from '../utils/wellFormed';

/** The backend's limits (core/canvas_comments MAX_TEXT, routers/canvas_review Anchor). */
const MAX_TEXT = 4000;
const MAX_HEADING = 200;
/** How often the backend is asked about a message that waits, or a save is tried again. */
export const ASK_EVERY_MS = 3000;
/** A request whose receipt is this late is asked about too: one that was never opened, and one
 *  that is open (its receipt or its end is still to come). */
const LATE_MS = 10_000;
const OPEN_LATE_MS = 60_000;

export interface CommentAnchor {
  kind: 'text' | 'block' | 'region' | 'cell' | 'file';
  quote?: string;
  line_start?: number;
  line_end?: number;
  element_path?: string;
  page?: number;
  /** `region`: the box, and the size of the picture it was drawn on */
  box?: Box;
  size?: [number, number];
  heading?: string;
  diff?: 'added' | 'removed' | 'unchanged';
  old_line?: number;
}

export interface CanvasComment {
  id: string;
  path: string;
  text: string;
  state: 'pending' | 'sent' | 'changed' | 'unchanged';
  created_at: string;
  anchor: CommentAnchor;
  batch?: { client_id: string; sent_at: string; version_id: string | null };
  settled_at?: string;
}

/** The comments in a text that may be in the person's draft. `crops`: the names of the images
 *  that belong to it. */
interface Draft { ids: string[]; text: string; crops?: string[] }
/** Comments that go with one message. `going`: its receipt is not here; `failed`: there is no
 *  such message; kept, because a retry sends the same message again. */
interface Batch extends Draft { clientId: string; at: number; phase: 'going' | 'waiting' | 'left' | 'failed' }

/** What the backend does not know. */
interface Kept {
  batches: Batch[];
  /** texts that may be in a draft, the newest last */
  drafts: Draft[];
  /** changes the backend has not taken: the comment as it is, or null for a removal */
  unsaved: Map<string, CanvasComment | null>;
  /** the last messages with crops that left, by their id: one that comes back has this text,
   *  which cannot be made again (what could not be cut is said in it) */
  said: Map<string, Omit<Draft, 'ids'>>;
}

interface Session extends Kept {
  all: CanvasComment[];
  /** `all` is what the backend has: until then nothing is concluded from what is not in it */
  loaded: boolean;
  /** grows with every change made here: a list read before one is not taken after it */
  edits: number;
  /** of `unsaved`: refused as it is, so not tried again until it changes */
  refused: Set<string>;
  /** the save of a comment that runs now */
  saving: Map<string, Promise<void>>;
  /** what this window ever put in localStorage: the rest there is another window's */
  held: Set<string>;
  /** a Send that still cuts its crops */
  cutting?: Promise<InjectOutcome>;
  snap: CanvasCommentsState;
  round: CanvasComment[];
}

export interface CanvasCommentsState {
  /** not sent and not on their way, oldest first */
  pending: CanvasComment[];
  /** in a message that has not left yet */
  going: CanvasComment[];
  /** a message is being made of them: its pictures are cut */
  cutting?: true;
}

const NONE: CanvasCommentsState = { pending: [], going: [] };
const NO_ROUND: CanvasComment[] = [];
const MAX_DRAFTS = 5;
const MAX_SAID = 5;
let sessions = new Map<string, Session>();
const listeners = new Set<() => void>();
let timer: ReturnType<typeof setTimeout> | undefined;
let gen = 0;
/** The messages whose request is open now. */
const open = new Set<string>();
/** The workspace's folder: a comment names its file from there or by its whole path. */
let root = '';

const url = (sid: string, rest = '') => `/canvas/session/${encodeURIComponent(sid)}/comments${rest}`;
const statusOf = (e: unknown) => (e as { statusCode?: number })?.statusCode
  ?? (e as { response?: { status?: number } })?.response?.status;
/** The backend refused it as it is: trying again changes nothing. Not "sign in" (401), "too
 *  slow" (408) or "too many" (429), which say nothing about it. */
const isRefusal = (e: unknown) => [400, 403, 404, 409, 413, 422].includes(statusOf(e) ?? 0);

// ── before the first message ─────────────────────────────────────────────────
const TAB = 'tab:';
/** The list of a chat tab that has no session yet, wherever a session's id is asked for. */
export const tabList = (tabId: string) => TAB + tabId;
const isTab = (sid: string) => sid.startsWith(TAB);

/** Whether comments wait in the tab `tabId`, which has no session. */
export function tabHasComments(tabId: string): boolean {
  const { all, unsaved } = sessions.get(tabList(tabId)) ?? { all: [], unsaved: kept(tabList(tabId)).unsaved };
  return all.length > 0 || [...unsaved.values()].some((c) => c !== null);
}

/** What another window put into a tab's list: only the browser's store has it. */
function rejoin(tab: string, s: Session) {
  const there = kept(tab);
  for (const [id, c] of there.unsaved) {
    if (s.held.has(id) || s.unsaved.has(id)) continue;
    s.unsaved.set(id, c);
    if (c) s.all = [...s.all, c];
  }
  s.batches = [...s.batches, ...there.batches.filter((b) => !s.held.has(b.clientId) && !s.batches.some((x) => x.clientId === b.clientId))];
  s.drafts = [...s.drafts, ...there.drafts.filter((d) => !s.held.has(d.text) && !s.drafts.some((x) => x.text === d.text))];
}

/** The tab got a session: what its list holds is the session's from now on. */
export function adoptTabList(sid: string, tabId: string): void {
  const tab = tabList(tabId);
  if (!sessions.has(tab) && localStorage.getItem(KEY + tab) === null) return;
  const from = session(tab);
  // a Send is being made of it: it is still about this list
  if (from.cutting) { void from.cutting.catch(() => undefined).finally(() => adoptTabList(sid, tabId)); return; }
  rejoin(tab, from);
  forgetCanvasComments(tab);
  const to = session(sid);
  to.all = [...to.all, ...from.all.filter((c) => !to.all.some((x) => x.id === c.id))];
  from.unsaved.forEach((c, id) => to.unsaved.set(id, c));
  // "not sent" was all that could be said without a session: now the backend is asked
  to.batches = [...to.batches, ...from.batches.map((b) => (b.phase === 'failed' ? { ...b, phase: 'going' as const, at: 0 } : b))];
  to.drafts = [...to.drafts, ...from.drafts].slice(-MAX_DRAFTS);
  to.edits++;
  changed(sid);
  void settle(sid);
}

// ── over a restart ───────────────────────────────────────────────────────────
const KEY = 'swarm:canvas-comments:';
const list = <T>(v: unknown): T[] => (Array.isArray(v) ? v : []);
function kept(sid: string): Kept {
  let v: { batches?: unknown; drafts?: unknown; unsaved?: unknown; said?: unknown } | null = null;
  try { v = JSON.parse(localStorage.getItem(KEY + sid) ?? 'null'); } catch { /* unreadable: none */ }
  return { batches: list(v?.batches), drafts: list(v?.drafts), unsaved: new Map(list(v?.unsaved)), said: new Map(list(v?.said)) };
}
function keep(sid: string, s: Session) {
  s.batches.forEach((b) => s.held.add(b.clientId));
  s.drafts.forEach((d) => s.held.add(d.text));
  s.unsaved.forEach((_c, id) => s.held.add(id));
  try {
    const there = kept(sid);
    const v = {
      batches: [...there.batches.filter((b) => !s.held.has(b.clientId)), ...s.batches],
      drafts: [...there.drafts.filter((d) => !s.held.has(d.text)), ...s.drafts],
      unsaved: [...[...there.unsaved].filter(([id]) => !s.held.has(id)), ...s.unsaved],
    };
    const said = [...new Map([...there.said, ...s.said])].slice(-MAX_SAID);
    if (said.length) Object.assign(v, { said });
    if (Object.values(v).some((x) => x.length)) localStorage.setItem(KEY + sid, JSON.stringify(v));
    else localStorage.removeItem(KEY + sid);
  } catch { /* no storage: a restart forgets what was on its way */ }
}

function session(sid: string): Session {
  let s = sessions.get(sid);
  if (!s) {
    const k = kept(sid);
    s = {
      ...k, all: [...k.unsaved.values()].filter((c) => c !== null), loaded: false, edits: 0,
      refused: new Set(), saving: new Map(), held: new Set(), snap: NONE, round: NO_ROUND,
    };
    // what left before the app ended and its tab got no session: nobody will say so any more
    if (isTab(sid)) s.batches = s.batches.map((b) => ({ ...b, phase: 'going', at: 0 }));
    sessions.set(sid, s);
  }
  return s;
}

const onTheWay = (s: Session) => new Set(s.batches.filter((b) => b.phase !== 'failed').flatMap((b) => b.ids));

function changed(sid: string) {
  const s = session(sid);
  const out = onTheWay(s);
  const all = s.all.filter((c) => c.state === 'pending');
  s.snap = { pending: all.filter((c) => !out.has(c.id)), going: all.filter((c) => out.has(c.id)), ...(s.cutting && { cutting: true }) };
  const last = s.all.reduce((m, c) => (c.settled_at && c.settled_at > m ? c.settled_at : m), '');
  const round = last ? s.all.filter((c) => c.settled_at === last) : NO_ROUND;
  if (round.length !== s.round.length || round.some((c, i) => c !== s.round[i])) s.round = round;
  keep(sid, s);
  listeners.forEach((l) => l());
  schedule();
}

// ── asking again ─────────────────────────────────────────────────────────────
const toSave = (s: Session, ids: Iterable<string> = s.unsaved.keys()) => [...ids].filter((id) => s.unsaved.has(id) && !s.refused.has(id));
const asks = (sid: string, s: Session) => (isTab(sid) ? s.batches.some((b) => b.phase === 'going')
  : !s.loaded || toSave(s).length > 0 || s.batches.some((b) => b.phase !== 'failed'));
function schedule() {
  if (timer !== undefined || ![...sessions].some(([sid, s]) => asks(sid, s))) return;
  timer = setTimeout(() => {
    timer = undefined;
    const mine = gen;
    void Promise.all([...sessions].filter(([sid, s]) => asks(sid, s)).map(([sid]) => settle(sid)))
      .finally(() => { if (mine === gen) schedule(); });
  }, ASK_EVERY_MS);
}

/** The list read, every change saved, every message on its way asked about. */
async function settle(sid: string): Promise<void> {
  const s = session(sid);
  const mine = gen;
  if (!s.loaded) await load(sid);
  await Promise.all(toSave(s).map((id) => save(sid, id)));
  if (mine !== gen) return;
  changed(sid);
  for (const b of [...s.batches]) {
    if (b.phase === 'left') await tell(sid, b);
    else if (b.phase === 'waiting' || isLate(b)) await ask(sid, b);
  }
}

/** Its receipt should be here: until then "no such message" only means "not there yet". */
const isLate = (b: Batch) => b.phase === 'going' && Date.now() - b.at > (open.has(b.clientId) ? OPEN_LATE_MS : LATE_MS);

async function ask(sid: string, b: Batch): Promise<void> {
  if (isTab(sid)) { if (b.phase === 'going') notSent(sid, b); return; }
  const mine = gen;
  const { at, phase } = b;
  let state: string | undefined;
  try {
    state = (await api.get<{ state: string }>(
      `/canvas/session/${encodeURIComponent(sid)}/messages/${encodeURIComponent(b.clientId)}`)).data?.state;
  } catch (e) {
    if (statusOf(e) === 404) state = 'none';                       // the session is gone
  }
  // its receipt, a retry or a cancel came meanwhile: that is newer than this answer
  if (mine !== gen || !session(sid).batches.includes(b) || b.phase !== phase || b.at !== at) return;
  if (state === 'left') await left(sid, b);
  else if (state === 'waiting') { b.phase = 'waiting'; changed(sid); }
  else if (state === 'none') notSent(sid, b);
}

function drop(s: Session, b: Batch) { s.batches = s.batches.filter((x) => x !== b); }
function inDraft(s: Session, d: Draft) { s.drafts = [...s.drafts.filter((x) => x.text !== d.text), d].slice(-MAX_DRAFTS); }

/** The message did not go. It may still be retried ("Not sent"), or its text is back in the
 *  draft (a cancel): both are remembered until the comments went with another message, or
 *  changed. */
function notSent(sid: string, b: Batch) {
  b.phase = 'failed';
  inDraft(session(sid), { ids: b.ids, text: b.text, crops: b.crops });
  changed(sid);
}

/** These comments go with the message `clientId`, whatever an earlier unsent one held. */
function goWith(s: Session, clientId: string, { ids, text, crops }: Draft) {
  s.batches.filter((x) => x.phase === 'failed' || x.phase === 'going').forEach((x) => { x.ids = x.ids.filter((id) => !ids.includes(id)); });
  s.drafts.forEach((d) => { d.ids = d.ids.filter((id) => !ids.includes(id)); });
  s.batches = [...s.batches.filter((x) => x.ids.length), { clientId, ids, text, at: Date.now(), phase: 'going', ...(crops?.length && { crops }) }];
}

async function left(sid: string, b: Batch): Promise<void> { b.phase = 'left'; changed(sid); await tell(sid, b); }

/** The backend learns that the message left: it takes a version of each file and the
 *  comments are sent. Not reached, or not all of them saved: asked again later. */
async function tell(sid: string, b: Batch): Promise<void> {
  const s = session(sid);
  const mine = gen;
  if (!s.loaded) await load(sid);
  await Promise.all(b.ids.map((id) => s.saving.get(id)));
  await Promise.all(toSave(s, b.ids).map((id) => save(sid, id)));
  if (mine !== gen || !s.loaded || !s.batches.includes(b) || toSave(s, b.ids).length) return;
  // one the backend refused went with the message all the same: its words are in it
  const lost = b.ids.filter((id) => s.refused.has(id));
  const known = b.ids.filter((id) => !lost.includes(id) && s.all.some((c) => c.id === id && c.state === 'pending'));
  let now: CanvasComment[] = [];
  // the next batch left: the last round is over. Not when this one is settled itself: it was
  // told before, and only the answer did not come.
  const done = s.all.filter((c) => c.settled_at);
  if (done.length && !done.some((c) => c.batch?.client_id === b.clientId)) await clearSettled(sid);
  if (mine !== gen || !s.batches.includes(b)) return;
  try {
    if (known.length) now = (await api.post<{ comments: CanvasComment[] }>(url(sid, '/sent'), { ids: known, client_id: b.clientId })).data?.comments ?? [];
    if (mine !== gen) return;
    // cancelled meanwhile: what the backend has now is right, not this answer
    if (b.phase !== 'left') { await reload(sid); return; }
  } catch (e) {
    if (mine !== gen || !isRefusal(e) || !await load(sid)) return;
    if (b.phase !== 'left') { changed(sid); return; }
    // one of them is gone or was sent from another window: what the backend has is right
    const rest = known.filter((id) => s.all.some((c) => c.id === id && c.state === 'pending'));
    if (rest.length && rest.length < known.length) { b.ids = [...rest, ...lost]; changed(sid); return; }
  }
  const by = new Map(now.map((c) => [c.id, c]));
  s.all = s.all.filter((c) => !lost.includes(c.id)).map((c) => by.get(c.id) ?? c);
  s.edits++;
  if (b.text.includes(REGION_MARK)) s.said = new Map([...s.said, [b.clientId, { text: b.text, crops: b.crops }] as const].slice(-MAX_SAID));
  drop(s, b);
  // an older text of it may be there
  lost.forEach((id) => { s.refused.delete(id); s.unsaved.set(id, null); void save(sid, id); });
  changed(sid);
}

/** A message that had left came back after all (cancelled where it waited, or handed back):
 *  the backend has its comments pending again, and its text may be in the draft. */
async function cameBack(clientId: string): Promise<void> {
  for (const [sid, s] of sessions) {
    const ids = s.all.filter((c) => c.state === 'sent' && c.batch?.client_id === clientId).map((c) => c.id);
    if (!ids.length) continue;
    inDraft(s, { ids, ...(s.said.get(clientId) ?? { text: messageOf(s.all.filter((c) => ids.includes(c.id))) }) });
    await reload(sid);
  }
}
/** The list as the backend has it now; not reached: read by the next `settle`. */
async function reload(sid: string): Promise<void> {
  const mine = gen;
  session(sid).loaded = false;
  await load(sid);
  if (mine === gen) changed(sid);
}

// ── the list ─────────────────────────────────────────────────────────────────
/** Read the list. False: not reached. */
async function load(sid: string): Promise<boolean> {
  if (isTab(sid)) { rejoin(sid, session(sid)); return true; }      // all there is of it is here
  const s = session(sid);
  const mine = gen;
  for (let tries = 0; tries < 3; tries++) {
    const { edits } = s;
    let got: CanvasComment[];
    try {
      const data = (await api.get<{ comments: CanvasComment[]; root?: string }>(url(sid))).data;
      if (mine !== gen) return false;
      got = list(data?.comments);
      root = data?.root ?? root;
    } catch (e) {
      if (mine !== gen || !isRefusal(e)) return false;
      s.loaded = true;                                             // no such session: nothing there
      return true;
    }
    if (s.edits !== edits) continue;                               // read before a change made here
    const here = new Map(s.all.map((c) => [c.id, c]));
    for (const c of got) {
      // refused because it was sent already, from another window
      if (s.refused.has(c.id) && c.state !== 'pending') { s.refused.delete(c.id); s.unsaved.delete(c.id); }
    }
    const ours = (id: string) => s.unsaved.has(id) || s.saving.has(id);
    s.all = [
      ...got.filter((c) => !(ours(c.id) && !here.has(c.id))).map((c) => (ours(c.id) ? here.get(c.id)! : c)),
      ...s.all.filter((c) => ours(c.id) && !got.some((g) => g.id === c.id)),
    ];
    s.loaded = true;
    s.edits++;                                                     // a read that began before this one is older
    return true;
  }
  return false;
}

/** Read the list (the Canvas shows this session, or this tab without one). */
export async function loadCanvasComments(sid: string): Promise<void> {
  const mine = gen;
  await load(sid);
  if (mine !== gen) return;
  changed(sid);
  // a restart: what happened to the messages that were on their way
  for (const b of [...session(sid).batches]) if (b.phase === 'waiting' || isLate(b)) await ask(sid, b);
}

/** Save what `unsaved` holds for this comment: one request at a time, the newest text last. A
 *  tab's stay there until its list is a session's, and so nothing of them is `sent` before. */
function save(sid: string, id: string): Promise<void> {
  if (isTab(sid)) return Promise.resolve();
  const s = session(sid);
  const running = s.saving.get(id);
  if (running) return running;
  const mine = gen;
  const run = (async () => {
    while (toSave(s, [id]).length) {
      const c = s.unsaved.get(id)!;
      try {
        if (c) await api.post(url(sid), { comment: { id, path: c.path, text: c.text, anchor: c.anchor } });
        else await api.delete(url(sid, `/${encodeURIComponent(id)}`));
      } catch (e) {
        if (mine !== gen || !isRefusal(e)) return;
        if (s.unsaved.get(id) !== c) continue;                     // changed since: that one is tried
        // a removal of what is not there is done; a comment that is refused stays in the list
        // (its words can still be sent)
        if (c) s.refused.add(id); else s.unsaved.delete(id);
        continue;
      }
      if (mine !== gen) return;
      s.edits++;
      if (s.unsaved.get(id) === c) s.unsaved.delete(id);
    }
  })().finally(() => { s.saving.delete(id); })
    // it may be refused because it was sent already
    .then(async () => { if (mine === gen && s.refused.has(id)) await load(sid); });
  s.saving.set(id, run);
  return run;
}

function store(sid: string, id: string, c: CanvasComment | null) {
  const s = session(sid);
  s.unsaved.set(id, c);
  s.refused.delete(id);
  s.edits++;
  // a changed comment is no longer what a draft or an unsent message says
  s.drafts.forEach((d) => { d.ids = d.ids.filter((x) => x !== id); });
  s.batches.filter((b) => b.phase === 'failed').forEach((b) => { b.ids = b.ids.filter((x) => x !== id); });
  s.batches = s.batches.filter((b) => b.ids.length);
  changed(sid);
  void save(sid, id).then(() => { if (sessions.get(sid) === s) changed(sid); });
}

function commentId(): string {
  return `c-${Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, '0')).join('')}`;
}

const clean = (t: string, max: number) => cutText(wellFormed(t), max);

export function addCanvasComment(sid: string, path: string, text: string, anchor: CommentAnchor): CanvasComment {
  const c: CanvasComment = {
    id: commentId(), path, text: wellFormed(text), state: 'pending', created_at: new Date().toISOString(),
    anchor: {
      ...anchor,
      ...(anchor.quote !== undefined && { quote: clean(anchor.quote, MAX_TEXT) }),
      ...(anchor.heading !== undefined && { heading: clean(anchor.heading, MAX_HEADING) }),
    },
  };
  session(sid).all = [...session(sid).all, c];
  store(sid, c.id, c);
  return c;
}

/** A pending comment that is not on its way, by id. */
export function canvasComment(sid: string, id: string): CanvasComment | undefined {
  return session(sid).snap.pending.find((c) => c.id === id);
}

/** The new words of a comment. One that went out while they were typed is not changed: the
 *  words become a comment of their own. The id of the pending comment that has them, null
 *  when there is none. */
export function updateCanvasComment(sid: string, id: string, words: string): string | null {
  const text = wellFormed(words);
  const c = canvasComment(sid, id);
  if (!c) {
    const out = session(sid).all.find((x) => x.id === id);
    return out && out.text !== text ? addCanvasComment(sid, out.path, text, out.anchor).id : null;
  }
  if (c.text === text) return id;
  const next = { ...c, text };
  session(sid).all = session(sid).all.map((x) => (x.id === id ? next : x));
  store(sid, id, next);
  return id;
}

export function removeCanvasComment(sid: string, id: string): void {
  if (!canvasComment(sid, id)) return;                             // on its way, or gone
  session(sid).all = session(sid).all.filter((x) => x.id !== id);
  store(sid, id, null);
}

export function clearCanvasComments(sid: string): void {
  session(sid).snap.pending.forEach((c) => removeCanvasComment(sid, c.id));
}

// ── after the round ──────────────────────────────────────────────────────────

/** Drop the settled ones, here and in the backend. Not reached: they are there again when the
 *  list is read, and dropped with the next batch. */
async function clearSettled(sid: string): Promise<void> {
  const s = session(sid);
  s.all = s.all.filter((c) => !c.settled_at);
  s.edits++;
  changed(sid);
  try { await api.post(url(sid, '/clear'), {}); } catch { /* see above */ }
  s.edits++;                                                       // a list read meanwhile still had them
}

/** The person is done with the last round's comments. */
export const doneCanvasRound = (sid: string): Promise<void> => clearSettled(sid);

/** Put a settled comment back into the list with its words, at once: its lines were those of an
 *  older text, so they are left out until `placeCanvasComment` says them. Null when it is not
 *  there any more: a second click adds no second one. */
export function againCanvasComment(sid: string, id: string): CanvasComment | null {
  const s = session(sid);
  const c = s.all.find((x) => x.id === id && x.settled_at);
  if (!c) return null;
  s.all = s.all.filter((x) => x.id !== id);
  store(sid, id, null);
  const { line_start: _from, line_end: _to, ...anchor } = c.anchor;
  return addCanvasComment(sid, c.path, c.text, anchor);
}

/** The lines a pending comment is on. Nothing when it is gone by then, or its words are in a
 *  message already, on its way or in the draft: that text says no lines, and it stays the text
 *  the comment goes with. */
export function placeCanvasComment(sid: string, id: string, line_start: number, line_end: number): void {
  const c = canvasComment(sid, id);
  const s = session(sid);
  if (!c || [...s.drafts, ...s.batches].some((m) => m.ids.includes(id))) return;
  const next = { ...c, anchor: { ...c.anchor, line_start, line_end } };
  s.all = s.all.map((x) => (x.id === id ? next : x));
  store(sid, id, next);
}

// ── sending ──────────────────────────────────────────────────────────────────

const cropFor = (crop: Crop | undefined) => crop && { crop: typeof crop === 'string' ? { none: crop } : { name: crop.name } };
const messageOf = (comments: CanvasComment[], crops?: Map<string, Crop>) =>
  formatReview(byFile(comments).map((f) => ({
    path: f.path, comments: f.comments.map((c) => ({ ...toReview(c), ...cropFor(crops?.get(c.id)) })),
  })));

const isBox = (c: CanvasComment) => c.anchor.kind === 'region' && !!c.anchor.box;
/** What to cut out for the boxes among them, in the order the message has them. The name says
 *  which picture and which box, and is no other's: a file of that name may be there already. */
const toCut = (comments: CanvasComment[]) => byFile(comments).flatMap((f) => {
  const stem = (f.path.split(/[\\/]/).pop() ?? '').replace(/\.[^.]*$/, '').replace(/[^\p{L}\p{N}]+/gu, '-').slice(0, 40) || 'picture';
  return f.comments.filter(isBox).map((c, i) => ({
    id: c.id, path: f.path, box: c.anchor.box!, size: c.anchor.size, name: `${stem}-box-${i + 1}-${c.id.slice(-6)}`,
  }));
});

/** All pending comments (or `ids` of them) into the chat as one message. What the chat did
 *  with it: at once, or once the crops of boxes among them are cut (`tabId`: the chat's tab,
 *  which may not be the active one any more then). Whether it left is learned later. */
export function sendCanvasComments(sid: string, ids?: string[], tabId?: string): InjectOutcome | Promise<InjectOutcome> {
  const s = session(sid);
  const pick = (of = ids) => s.snap.pending.filter((c) => !of || of.includes(c.id));
  const chosen = pick();
  if (chosen.length === 0) return 'none';
  if (!s.cutting && !chosen.some(isBox)) return put(sid, chosen);
  const mine = gen;
  const before = s.cutting;
  const run = (async (): Promise<InjectOutcome> => {
    await before?.catch(() => undefined);
    // what the Send before took is not sent again; the words of the rest may have changed since
    const wanted = pick(chosen.map((c) => c.id));
    const crops = await makeCrops(isTab(sid) ? undefined : sid, toCut(wanted));
    if (mine !== gen || sessions.get(sid) !== s) return 'none';
    const now = pick(wanted.map((c) => c.id));
    if (!now.length) return 'sent';
    // the person may write somewhere else by now: the keys stay there
    const writing = !!document.activeElement?.closest('textarea, input, [contenteditable="true"]');
    const outcome = put(sid, now, { crops, tabId, sessionId: isTab(sid) ? null : sid, focus: !writing });
    // the message box still holds this one until its request opens: the next Send waits for that
    if (outcome === 'sent') await handedOver(s.batches[s.batches.length - 1].clientId);
    return outcome;
  })().finally(() => { if (s.cutting === run) { s.cutting = undefined; if (sessions.get(sid) === s) changed(sid); } });
  s.cutting = run;
  changed(sid);
  return run;
}

const HAND_OVER_MS = 5000;
const handing = new Map<string, () => void>();
/** The chat took the message out of its box: its request opens, or it says there is none. */
const handedOver = (clientId: string) => new Promise<void>((done) => {
  const t = setTimeout(() => handing.get(clientId)?.(), HAND_OVER_MS);
  handing.set(clientId, () => { clearTimeout(t); handing.delete(clientId); done(); });
});

type Late = { crops: Map<string, Crop>; tabId?: string; sessionId?: string | null; focus: boolean };
function put(sid: string, chosen: CanvasComment[], { crops, ...late }: Partial<Late> = {}): InjectOutcome {
  const s = session(sid);
  const text = messageOf(chosen, crops);
  const clientId = newClientId();
  const images = chosen.flatMap((c) => { const x = crops?.get(c.id); return x && typeof x !== 'string' ? [x] : []; });
  const outcome = dispatchInjectChatInput({
    text, focus: true, autoSend: true, append: true, clientId, replaces: s.drafts.map((d) => d.text), attachments: images, ...late,
  });
  const it: Draft = { ids: chosen.map((c) => c.id), text, ...(images.length && { crops: images.map((a) => a.name) }) };
  // the chat sends after this returns (ChatInput's second phase), so nothing is reported yet
  if (outcome === 'sent') goWith(s, clientId, it);
  else if (outcome === 'appended') inDraft(s, it);
  changed(sid);
  return outcome;
}

/** A message opens that no batch is about: the comments whose text it carries go with it. Not
 *  when the images of that text are not in it: then they are still to be sent. */
function carried(sid: string, clientId: string, message: string, files: string[] = []) {
  if (!sessions.has(sid) && localStorage.getItem(KEY + sid) === null) return;
  const s = session(sid);
  const unsent = s.batches.filter((b) => b.phase === 'going' || b.phase === 'failed');
  const found = [...s.drafts, ...unsent]
    .filter((d) => message.includes(d.text) && (d.crops ?? []).every((n) => files.includes(n)));
  if (!found.length) return;
  const taken = new Set(s.batches.filter((b) => !unsent.includes(b)).flatMap((b) => b.ids));
  const ids = [...new Set(found.flatMap((d) => d.ids))]
    .filter((id) => !taken.has(id) && (!s.loaded || s.all.some((c) => c.id === id && c.state === 'pending')));
  s.drafts = s.drafts.filter((d) => !found.includes(d));
  if (ids.length) goWith(s, clientId, { ids, text: found.length === 1 ? found[0].text : message, crops: found.flatMap((d) => d.crops ?? []) });
  changed(sid);
}

function onChatSend(e: ChatSend) {
  if (e.kind === 'sending') open.add(e.clientId); else open.delete(e.clientId);
  handing.get(e.clientId)?.();
  const [sid, b] = [...sessions].map(([id, s]) => [id, s.batches.find((x) => x.clientId === e.clientId)] as const)
    .find(([, x]) => x) ?? [];
  if (!sid || !b) {
    const list = e.kind !== 'sending' ? undefined : e.sessionId ?? (e.tabId && tabList(e.tabId));
    if (e.kind === 'sending' && list) carried(list, e.clientId, e.text, e.files);
    else if (e.kind === 'cancelled') void cameBack(e.clientId);
  } else if (e.kind === 'accepted') {
    if (e.waiting) { b.phase = 'waiting'; changed(sid); } else void left(sid, b);
  } else if (e.kind === 'sending') {
    b.at = Date.now();
    if (b.phase === 'failed') { b.phase = 'going'; changed(sid); }
  } else if (e.kind === 'cancelled') notSent(sid, b);               // also after its receipt
  else if (b.phase !== 'left') {
    // the request ended without its receipt: the message may be there all the same
    Object.assign(b, { phase: 'going', at: 0 });
    changed(sid);
    void ask(sid, b);
  }
}
subscribeChatSends(onChatSend);

// ── a file's comments ────────────────────────────────────────────────────────

const whole = (p: string) => (/^([a-z]:)?[\\/]/i.test(p) ? p : `${root}/${p}`).replace(/\\/g, '/');
/** One file, named from the workspace or by its whole path. */
export function sameFile(a: string, b: string): boolean {
  return a === b || (root !== '' && whole(a) === whole(b));
}

export function byFile(comments: CanvasComment[]): { path: string; comments: CanvasComment[] }[] {
  const out: { path: string; comments: CanvasComment[] }[] = [];
  for (const c of comments) {
    const f = out.find((x) => sameFile(x.path, c.path));
    if (f) f.comments.push(c); else out.push({ path: c.path, comments: [c] });
  }
  return out;
}

/** Of one file's comments, those a page shows a number for, in the order of the numbers. */
export const onPage = (comments: CanvasComment[]) => comments.filter((c) => !!c.anchor.element_path || isBox(c));

/** The editor's form of a comment. */
export function toReview(c: CanvasComment): ReviewComment {
  const a = c.anchor;
  const lineStart = a.line_start ?? a.old_line ?? 0;
  const onLines = lineStart >= 1;
  return {
    id: c.id, text: c.text, timestamp: Date.parse(c.created_at) || 0,
    lineStart, lineEnd: a.line_end ?? lineStart, sectionHeading: a.heading ?? null,
    ...(a.diff ? {
      diffContext: { type: a.diff, content: a.quote ?? '', newLineNumber: a.line_start, oldLineNumber: a.old_line },
    } : onLines && a.kind === 'block' ? { originalLineContent: a.quote } : { quote: a.quote }),
    ...(a.element_path && { elementPath: a.element_path }),
    ...(a.page && { page: a.page }),
    ...(a.kind === 'block' && a.element_path && { block: true }),
    ...(a.kind === 'file' && { wholeFile: true }),
    ...(isBox(c) && { region: {
      place: placeOf(a.box!), box: a.box!, ...(a.size && { pixels: { ...toPixels(a.box!, a.size), of: a.size } }),
    } }),
  };
}

/** Where the editor's comment is, as the backend keeps it. */
export function toAnchor(c: ReviewComment): CommentAnchor {
  const heading = c.sectionHeading ? { heading: c.sectionHeading } : {};
  if (c.diffContext) {
    const { type, content, newLineNumber, oldLineNumber } = c.diffContext;
    return {
      kind: 'block', diff: type, quote: content, ...heading,
      ...(newLineNumber && { line_start: newLineNumber }), ...(oldLineNumber && { old_line: oldLineNumber }),
    };
  }
  const lines = hasLines(c) ? { line_start: c.lineStart, line_end: c.lineEnd } : {};
  return c.quote !== undefined ? { kind: 'text', quote: c.quote, ...lines, ...heading }
    : { kind: 'block', quote: c.originalLineContent ?? '', ...lines, ...heading };
}

// ── React ────────────────────────────────────────────────────────────────────
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };

export function useCanvasComments(sid: string | null | undefined): CanvasCommentsState {
  const pick = () => (sid && sessions.get(sid)?.snap) || NONE;
  return useSyncExternalStore(subscribe, pick, pick);
}

/** What the last turn that read comments settled; none once the person is done with them. */
export function useCanvasRound(sid: string | null | undefined): CanvasComment[] {
  const pick = () => (sid && sessions.get(sid)?.round) || NO_ROUND;
  return useSyncExternalStore(subscribe, pick, pick);
}

/** The session was deleted, or the tab that has none was closed, and its comments with it:
 *  nothing of them stays here. */
export function forgetCanvasComments(sid: string): void {
  sessions.delete(sid);
  localStorage.removeItem(KEY + sid);
  listeners.forEach((l) => l());
}

/** Test seam: the app starts again (what the browser stores stays). */
export function resetCanvasComments() {
  gen++;
  root = '';
  open.clear();
  sessions = new Map();
  clearTimeout(timer);
  timer = undefined;
}
