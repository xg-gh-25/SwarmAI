/**
 * reply — writing and sending one reply (design docs/design/2026-11-20-inbox.md §7-§8), for
 * the Inbox and GitHub Community pages.
 *
 * `useReply(item, onSent)` holds the rules of sending, `DraftBox` draws the box:
 * - the page never waits for the source to say who a reply reaches (it can take seconds): the
 *   recipient the draft was written for shows with it, and the source is asked once the person
 *   starts to write. What is sent carries the fingerprint of the recipient on screen, and the
 *   server resolves it again and refuses another one, so a reply never goes to someone not shown;
 * - someone else than the one shown so far, or, with none on screen yet (a draft that kept none:
 *   Send asks the source and says so), one with something to read about it (public, a warning):
 *   the first press shows it and sends nothing, the next one sends;
 * - a thread nobody can be answered in says so, and Send is off;
 * - from Send to its outcome the text stays as it is: what is on screen is what goes out;
 * - one press, one POST: a press while one is in flight does nothing, and no outcome sends
 *   again. A refusal (target changed, a secret in the text, no longer open) or an error is
 *   said under the draft with the server's reason; every outcome reads the Inbox again, the
 *   target included, so after a changed target the person sees the new recipients;
 * - an unclear outcome (no answer, a 5xx, a source that did not confirm) is said to be
 *   unclear, never "sent" nor "not sent", and the item stays: the backend holds it open and
 *   sends nothing twice;
 * - an outcome that comes after the person went on to something else is said in the page's
 *   confirmation line;
 * - a draft made before others wrote on in the conversation is not offered: another is asked for
 *   (`useDraft`); what the person wrote themselves stays;
 * - the stored draft shown as it is stored is reported as shown, once per draft (its
 *   history: how much is sent unedited).
 *
 * Cmd/Ctrl+Enter in a draft box sends that box's reply. `useItemKeys`: J / K move, E puts
 * away, H later, Cmd/Ctrl+Enter sends the item shown large; none while typing in a field,
 * inside another item, while a menu is open or on a held key's repeat (the next would go too).
 *
 * `useDraft` is what stands as the draft now: what the person is writing, else the stored one.
 * `useDiscuss` opens a chat that works the reply out with the person (../inbox/chatPrompt): it
 * takes the draft as it stands, and what it saves is the draft here afterwards.
 *
 * @exports useReply, useDraft, useDiscuss, DraftBox, SendButton, useItemKeys, isSendKey, sameSender
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { overlayQuery, invalidateOverlay } from '../layout/overlayQueries';
import type { T } from '../layout/botsText';
import { inboxService, type DraftOut, type ItemOut, type SendRefusal } from '../../services/inbox';
import { inboxReplyPrompt } from '../inbox/chatPrompt';
import { isApiError } from '../../services/api';
import { modKeyLabel } from '../../utils/platform';
import { Act, Icon, Tag } from '../look';
import { isTextField, useBots } from './kit';

/** The text for a refusal the server sent without a message of its own. */
const REFUSAL_KEY: Record<string, string> = {
  target_changed: 'ui.InboxOverlay.refusal.targetChanged',
  redacted: 'ui.InboxOverlay.refusal.redacted',
  not_open: 'ui.InboxOverlay.refusal.notOpen',
  forbidden: 'ui.InboxOverlay.refusal.forbidden',
};

const refusalText = (r: SendRefusal, t: T) => r.message || t(REFUSAL_KEY[r.code] ?? 'ui.InboxOverlay.refusal.other');

const codeOf = (e: unknown): unknown => (isApiError(e)
  ? (e.response.data as { detail?: { code?: unknown } } | undefined)?.detail?.code : undefined);
/** The server refused because the source did not answer who the reply reaches: that is asked
 *  before anything is sent, so nothing was. */
const unasked = (e: unknown): boolean => codeOf(e) === 'source_unavailable';
/** Nobody can be answered in this thread: the server's words for it. */
const nobody = (e: unknown): string | null => (codeOf(e) === 'cannot_send' && isApiError(e) ? e.message : null);

export interface Reply {
  text: string;
  setText: (text: string) => void;
  /** the draft is still being written */
  drafting: boolean;
  /** none could be written; the person can write one, or ask again */
  noDraft: boolean;
  retryDraft: () => void;
  note: string;
  evidence: NonNullable<DraftOut['evidence']>;
  /** who it goes to, in words: shown (`ready`), being asked, not to be had, not asked yet, or
   *  nobody (`none`: the thread cannot be answered) */
  to: { state: 'checking' | 'unknown' | 'ready' | 'later' | 'none'; label: string };
  flags: string[];
  canSend: boolean;
  /** Send was pressed: who it reaches is asked first, then it goes out */
  busy: false | 'checking' | 'sending';
  send: () => void;
  redraft: () => void;
  redrafting: boolean;
  problem: string | null;
  refusal: SendRefusal | null;
}

/** The draft as it stands: being written here, else the stored one; none stored while it is out
 *  of date (`ItemOut.moved_at`) and another is made. */
export function useDraft(item: ItemOut) {
  const { edits } = useBots();
  const q = useQuery(overlayQuery.inboxDraft(item.id));
  const { refetch } = q;
  const old = !!q.data && !!item.moved_at && Date.parse(q.data.read_at || q.data.created_at) < Date.parse(item.moved_at);
  // several places on a page read one draft: the first asks for another, the rest join it
  useEffect(() => { if (old) void refetch({ cancelRefetch: false }); }, [old, item.moved_at, refetch]);
  const stored = old ? undefined : q.data;
  const held = edits[item.id];
  const edit = held?.handed && q.data && q.data.id !== held.draftId ? undefined : held;
  return { stored, making: q.isPending || (old && !q.isError), failed: q.isError, refetch,
    edit, text: edit?.text ?? stored?.text ?? '', draftId: edit?.draftId ?? stored?.id ?? null };
}

/** Work the reply out in a chat, from the draft as it stands. */
export function useDiscuss(item: ItemOut): () => void {
  const { toChat, setEdit } = useBots();
  const { edit, text } = useDraft(item);
  return () => {
    if (toChat(inboxReplyPrompt(item, text), true) && edit) setEdit(item.id, { ...edit, handed: true });
  };
}

/** `said`: the confirmation once it went out; `onSent` then. `ask`: when the source is asked
 *  who it reaches while nothing is known of it: once the person writes, or as the item opens. */
export function useReply(item: ItemOut, said: string, onSent: () => void, ask: 'writing' | 'opened' = 'writing'): Reply {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { setEdit, editOf, notify, settled } = useBots();
  const draft = useDraft(item);
  const { stored, edit, text, draftId } = draft;
  const known = stored?.target ?? null;
  const [asked, setAsked] = useState(false);
  const target = useQuery({ ...overlayQuery.inboxTarget(item.id), enabled: asked || (ask === 'opened' && !draft.making && !known) });
  const [busy, setBusy] = useState<Reply['busy']>(false);
  const [redrafting, setRedrafting] = useState(false);
  const [refusal, setRefusal] = useState<SendRefusal | null>(null);
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false);
  const onPage = useRef(true);
  useEffect(() => { onPage.current = true; return () => { onPage.current = false; }; }, []);

  const showsStored = !!stored && !!stored.text.trim() && text === stored.text && draftId === stored.id;
  const reported = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (!stored || !showsStored || reported.current.has(stored.id)) return;
    reported.current.add(stored.id);
    void Promise.resolve().then(() => inboxService.markShown(item.id, stored.id, stored.text)).catch((e: unknown) => {
      reported.current.delete(stored.id);
      console.warn('inbox: the draft was not recorded as shown', isApiError(e) ? e.statusCode : e);
    });
  }, [stored, showsStored, item.id]);

  // what the source said since this item opened, else who the draft was written for
  const [opened] = useState(() => Date.now());
  const live = target.data && target.dataUpdatedAt >= opened ? target.data : null;
  const shown = live ?? known;
  // the one the person was shown: the first there was, then the one a press agreed to. Whoever
  // comes in its place, from the source or with a new draft, is shown before anything goes out
  const [seen, setSeen] = useState<string | null>(null);
  const first = shown?.target_sha;
  useEffect(() => { if (first) setSeen((was) => was ?? first); }, [first]);
  const moved = !!shown && seen !== null && shown.target_sha !== seen;
  // nobody can be answered, as far as the newest answer says
  const [none, setNone] = useState<{ why: string; at: number } | null>(null);
  const noOne = (target.isError && target.errorUpdatedAt >= opened ? nobody(target.error) : null)
    ?? (none && none.at >= target.dataUpdatedAt ? none.why : null);
  const writing = useRef(false);        // a new draft is: the text there was is not on screen
  const send = useCallback(async () => {
    if (inFlight.current || writing.current || !text.trim() || shown?.can_send === false || noOne) return;
    setRefusal(null);
    setError(null);
    if (moved && shown) { setSeen(shown.target_sha); setError(t('ui.InboxOverlay.reply.readFirst')); return; }
    inFlight.current = true;
    const wrong = (why: string) => { setError(why); if (!onPage.current) notify(`${item.author}: ${why}`); };
    const key = overlayQuery.inboxTarget(item.id).queryKey;
    try {
      let to = shown;
      if (!to) {
        setBusy('checking');
        // not the page's read of it, which ends when the item is left: Send was pressed
        try { to = await inboxService.target(item.id); } catch (e) {
          const why = nobody(e);
          if (why) setNone({ why, at: Date.now() });
          wrong(why ?? t('ui.InboxOverlay.reply.notChecked'));
          return;
        }
        setAsked(true);
        setSeen(to.target_sha);
        qc.setQueryData(key, to);
        if (!to.can_send) { wrong(t('ui.InboxOverlay.refusal.other')); return; }
        if (to.public || to.flags.length > 0) { wrong(t('ui.InboxOverlay.reply.readFirst')); return; }
      }
      setBusy('sending');
      const r = await inboxService.send(item.id, { draft_id: draftId, text, target_sha: to.target_sha });
      if (!r.ok) {
        // who it reaches now is what the person has to see before the next press
        if (r.refusal.code === 'target_changed') {
          setAsked(true);
          if (r.refusal.target) { qc.setQueryData(key, r.refusal.target); setSeen(r.refusal.target.target_sha); }
        }
        if (r.refusal.code === 'cannot_send') setNone({ why: refusalText(r.refusal, t), at: Date.now() });
        setRefusal(r.refusal);
        if (!onPage.current) notify(`${item.author}: ${refusalText(r.refusal, t)}`);
      } else if (r.send.status === 'failed') wrong(r.send.error || t('ui.InboxOverlay.reply.sendFailed'));
      else if (r.send.status !== 'sent') wrong(t('ui.Bots.sentUnknown', { who: item.author }));
      else { setEdit(item.id, null); onSent(); settled([item.id]); notify(said); }
    } catch (e) {
      // a 4xx the router explains was refused before any send; anything else may have come
      // after the message went out
      wrong(unasked(e) ? t('ui.InboxOverlay.reply.notChecked')
        : isApiError(e) && e.statusCode >= 400 && e.statusCode < 500
          ? t('ui.InboxOverlay.reply.sendRejected', { reason: e.message })
          : t('ui.InboxOverlay.reply.sendUnclear'));
    } finally {
      inFlight.current = false;
      setBusy(false);
      void invalidateOverlay(qc, 'inbox');
    }
  }, [shown, moved, noOne, text, draftId, item.id, item.author, qc, onSent, said, notify, settled, setEdit, t]);

  const redraft = async () => {
    if (writing.current || inFlight.current) return;
    writing.current = true;
    setRedrafting(true);
    setError(null);
    try {
      const d = await inboxService.redraft(item.id);
      // what was written since it was asked for is what the way back gives
      const before = editOf(item.id) ?? { text, draftId };
      // the stored draft again, no words of the person's: it goes out of date like any other
      qc.setQueryData(overlayQuery.inboxDraft(item.id).queryKey, d);
      setEdit(item.id, null);
      if (d.target) qc.setQueryData(overlayQuery.inboxTarget(item.id).queryKey, d.target);     // asked just now, for this draft
      if (before.text.trim()) notify(t('ui.Bots.redrafted'), () => setEdit(item.id, before));
    } catch {
      setError(t('ui.InboxOverlay.reply.redraftError'));
    } finally {
      writing.current = false;
      setRedrafting(false);
    }
  };

  return {
    text,
    setText: (value) => { setAsked(true); setEdit(item.id, { text: value, draftId }); setRefusal(null); setError(null); },
    drafting: (draft.making && !edit) || redrafting,
    noDraft: draft.failed && !edit,
    retryDraft: () => { void draft.refetch(); },
    note: stored?.note ?? '',
    evidence: stored?.evidence ?? [],
    to: noOne ? { state: 'none', label: '' }
      : shown ? { state: 'ready', label: shown.label }
        : target.isFetching ? { state: 'checking', label: '' }
          : { state: target.isError ? 'unknown' : 'later', label: '' },
    flags: shown?.flags ?? [],
    canSend: shown?.can_send !== false && !noOne && text.trim().length > 0 && !busy && !redrafting,
    busy,
    send: () => { void send(); },
    redraft: () => { void redraft(); },
    redrafting,
    problem: refusal ? refusalText(refusal, t) : error ?? noOne ?? (moved ? t('ui.InboxOverlay.reply.movedTo') : null),
    refusal,
  };
}

/** The draft with the parts redaction would change marked. The backend counts code points:
 *  the text is indexed the same way (an emoji before a span would otherwise shift the mark). */
function MarkedText({ text, spans }: { text: string; spans: SendRefusal['spans'] }) {
  const chars = [...text];
  const parts: ReactNode[] = [];
  let at = 0;
  [...spans].sort((a, b) => a.start - b.start).forEach((s, i) => {
    const start = Math.max(at, Math.min(s.start, chars.length));
    const end = Math.min(s.end, chars.length);
    if (end <= start) return;
    if (start > at) parts.push(chars.slice(at, start).join(''));
    parts.push(
      <mark key={i} data-testid="inbox-redacted-span" className="rounded-sm text-[var(--color-text)]"
        style={{ background: 'color-mix(in srgb, var(--color-status-error) 22%, transparent)' }}>{chars.slice(start, end).join('')}</mark>,
    );
    at = end;
  });
  if (at < chars.length) parts.push(chars.slice(at).join(''));
  return <p data-testid="inbox-redacted-preview" className="bt-note whitespace-pre-wrap">{parts}</p>;
}

/** The draft: who it goes to, what is wrong with it, the text, and what it rests on. */
export function DraftBox({ reply, title, aside }: { reply: Reply; title: string; aside?: ReactNode }) {
  const { t } = useTranslation();
  const { to } = reply;
  // the whole draft is in sight: the box is as high as its text (`field-sizing` is not in every
  // web view), up to its max-height
  const box = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = 'auto';
    if (el.scrollHeight) el.style.height = `${el.scrollHeight}px`;
  }, [reply.text, reply.drafting]);
  return (
    <>
      <div className="bt-paper">
        <div className="bt-paper-head">
          <Icon n="edit_note" />{title}
          <span data-testid="inbox-target">
            {to.state === 'checking' ? t('ui.InboxOverlay.reply.targetLoading')
              : to.state === 'later' ? t('ui.InboxOverlay.reply.targetLater')
                : to.state === 'unknown' ? <em className="not-italic text-[var(--color-status-error)]">{t('ui.InboxOverlay.reply.targetError')}</em>
                  : to.label && `${t('ui.InboxOverlay.reply.replyTo')} ${to.label}`}
          </span>
          <Act small icon="refresh" disabled={reply.drafting || !!reply.busy} onClick={reply.redraft} data-testid="inbox-redraft">
            {reply.redrafting ? t('ui.InboxOverlay.reply.redrafting') : t('ui.InboxOverlay.reply.redraft')}</Act>
        </div>
        {(reply.flags.length > 0 || aside) && (
          <div className="bt-flags">
            {aside}
            {reply.flags.map((f, i) => <Tag key={i} hue="error" icon={f === 'public' ? 'public' : 'warning'} role="alert" data-testid="inbox-target-flag">{f === 'public' ? t('ui.Bots.public') : f}</Tag>)}
          </div>
        )}
        {reply.drafting
          ? <div className="bt-draft text-[var(--color-text-muted)]" role="status">{reply.redrafting ? t('ui.InboxOverlay.reply.redrafting') : t('ui.InboxOverlay.reply.drafting')}</div>
          : (
            <textarea ref={box} className="bt-draft" data-testid="inbox-draft" aria-label={t('ui.InboxOverlay.reply.draftLabel')} readOnly={!!reply.busy}
              value={reply.text} rows={Math.min(12, Math.max(2, reply.text.split('\n').length))} onChange={(e) => reply.setText(e.target.value)}
              onKeyDown={(e) => {
                if (!(e.metaKey || e.ctrlKey) || e.key !== 'Enter') return;
                e.preventDefault();     // this box's reply, never the page's other one
                if (!e.repeat) reply.send();
              }} />
          )}
      </div>
      {reply.noDraft && (
        <p className="bt-note" role="alert" data-testid="inbox-no-draft">{t('ui.Bots.noDraft')}{' '}
          <button type="button" className="bt-link" onClick={reply.retryDraft}>{t('ui.Bots.tryAgain')}</button></p>
      )}
      {reply.note && <p className="bt-note">{reply.note}</p>}
      {reply.evidence.length > 0 && (
        <details className="bt-why" data-testid="inbox-draft-evidence">
          <summary><Icon n="fact_check" size="xs" />{t('ui.Bots.evidence', { count: reply.evidence.length })}</summary>
          <ul className="bt-note flex flex-col gap-1">
            {reply.evidence.map((e, i) => (
              <li key={i}>{e.text}<span className="ml-1.5 text-[var(--color-text-dim)]">
                {e.brain && e.unit ? `${e.brain} · ${e.unit}` : t('ui.InboxOverlay.reply.evidenceUnsourced')}</span></li>
            ))}
          </ul>
        </details>
      )}
      {reply.problem && <p className="bt-note" data-tone="error" role="alert" data-testid="inbox-send-error" data-code={reply.refusal?.code}>{reply.problem}</p>}
      {reply.refusal?.code === 'redacted' && reply.refusal.spans.length > 0 && <MarkedText text={reply.text} spans={reply.refusal.spans} />}
    </>
  );
}

/** Send, naming where it goes: pressing it sends in the person's name, at once. */
export function SendButton({ reply, label }: { reply: Reply; label: string }) {
  const { t } = useTranslation();
  return (
    <Act main icon="send" disabled={!reply.canSend} onClick={reply.send}
      title={`${modKeyLabel()}↵`} data-testid="inbox-send" data-busy={reply.busy || undefined}>
      {reply.busy ? t(reply.busy === 'checking' ? 'ui.InboxOverlay.reply.targetLoading' : 'ui.InboxOverlay.reply.sending') : label}</Act>
  );
}

export const isSendKey = (e: Pick<KeyboardEvent, 'metaKey' | 'ctrlKey' | 'key' | 'repeat'>) =>
  (e.metaKey || e.ctrlKey) && e.key === 'Enter' && !e.repeat;

/** The other rows the server moves with a muted sender: the same source and sender id
 *  (compared lowercased, as it does); none when the item names no sender. */
export const sameSender = (items: ItemOut[], item: ItemOut): string[] => {
  const who = (item.author_id || '').trim().toLowerCase();
  if (!who) return [];
  return items.filter((x) => x.id !== item.id && x.source_id === item.source_id
    && (x.author_id || '').trim().toLowerCase() === who).map((x) => x.id);
};

/** The keys of a page that shows one item of a list large (module docstring). */
export function useItemKeys({ ids, current, onPick, onDone, onLater, onSend }: {
  ids: string[]; current: string | null; onPick: (id: string) => void;
  onDone: () => void; onLater?: () => void; onSend: () => void;
}): void {
  const latest = useRef({ ids, current, onPick, onDone, onLater, onSend });
  latest.current = { ids, current, onPick, onDone, onLater, onSend };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return;
      const page = document.querySelector('.bots-page');
      if (e.target !== document.body && !(e.target instanceof Node && page?.contains(e.target))) return;
      if (e.target instanceof Element && e.target.closest('[role="menu"]')) return;
      const k = latest.current;
      if (isTextField(e.target) || !k.current) return;
      // a control inside another item is that item's: the large one is left alone
      const at = e.target instanceof Element ? e.target.closest('[data-item-id]') : null;
      if (at && !at.hasAttribute('data-large')) return;
      if (isSendKey(e)) {
        if (!at && e.target !== document.body) return;
        e.preventDefault();
        k.onSend();
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey || e.repeat) return;
      const i = k.ids.indexOf(k.current);
      const act = { j: () => k.ids[i + 1] && k.onPick(k.ids[i + 1]), k: () => i > 0 && k.onPick(k.ids[i - 1]),
        e: k.onDone, h: k.onLater }[e.key.toLowerCase() as 'j' | 'k' | 'e' | 'h'];
      if (!act) return;
      e.preventDefault();
      act();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
}
