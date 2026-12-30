/**
 * kit — what every page of Bots is built from (docs/design/2026-12-27-bots-redesign.md):
 * the page's shared actions (`BotsApi`, one per open Bots page) and the small pieces drawn
 * the same way everywhere. Styles: ./bots.css.
 *
 * `BotsApi` (context, provided by BotsContent) owns what must survive a switch between Bots
 * and what every page does the same way:
 * - `edits`      a reply being written, per item: never lost by looking at another Bot, or by
 *                closing the page (asking about it in a chat closes it)
 * - `putAway`    hide at once (`gone`), say so with a way back, and write once that is over
 * - `picked`     the row open in each zone of each Bot; opening one goes to it (`useArrive`)
 * - `toChat`     a prompt into a chat tab, sent only when the button says so; the page closes
 *                once it landed, else the person is told no chat could take it
 *
 * Pieces: `PageHead`, `Quote` (a message as paragraphs, cut with "show all"), `StopLine`,
 * `Calm`, `Rest` (tiles at the end of a page, a list only once asked for), `LineRow` (one
 * row of such a list), `OpenLink`, `Mark`, `BarControls` (into the page's bar).
 *
 * @exports BotsApi, BotsApiContext, useBots, useBotsApi, and the pieces above
 */
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ButtonHTMLAttributes, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useQueryClient, type Query } from '@tanstack/react-query';
import { invalidateOverlay, overlayQuery } from '../layout/overlayQueries';
import type { DispatchPrompt } from '../layout/overlayRegistry';
import { HeaderSlotContext } from '../overlay';
import { ToastContext } from '../../contexts/ToastContext';
import { isApiError } from '../../services/api';
import { openExternal } from '../../utils/openExternal';
import { modKeyLabel } from '../../utils/platform';
import { webUrl } from '../inbox/parts';
import { Act, Chevron, Section, Tile, type Hue } from '../look';
import type { ItemOut } from '../../services/inbox';
import type { BotCard } from '../../services/bots';

/** A reply being written: its text and the stored draft it started from. `handed`: it went to a
 *  chat to be worked out there, so a draft stored since stands in its place. */
export interface DraftEdit { text: string; draftId: string | null; handed?: boolean }

/** The pages of a Bot's gear: its settings, what it sent, its runs, its week. */
export type GearTab = 'settings' | 'sent' | 'runs' | 'report';

interface Counted { bot: string; kind: string; n?: number }
/** Put away; `at`: when it was written, from when on what is read no longer counts it. */
export interface Leaving extends Counted { at?: number }
type Attention = Pick<BotCard, 'id' | 'attention_count' | 'draft'>;
/** What GitHub Community has is in words only: in no number (backend core/bots/roster). */
const IN_WORDS = new Set(['post', 'unsure', 'answer']);

/** The Bots read at `readAt` without what was put away since: the list, the overview and the
 *  page say the same number at once, whatever is read in between. */
export function without<R extends Attention & { waits?: Record<string, number> }>(rows: R[], leaving: Leaving[], readAt: number): R[] {
  const left = leaving.filter((c) => !c.at || readAt < c.at);
  return !left.length ? rows : rows.map((r) => left.filter((c) => c.bot === r.id).reduce((x, { kind, n = 1 }) => {
    const less = (v: number) => Math.max(0, v - n);
    return { ...x, ...(x.waits && { waits: { ...x.waits, [kind]: less(x.waits[kind] ?? 0) } }),
      ...(typeof x.attention_count === 'number' && !IN_WORDS.has(kind) && { attention_count: less(x.attention_count) }) };
  }, r));
}

export interface PutAway {
  /** what goes from the lists: item ids, or a review comment's, a question's, a loop's */
  ids: string[];
  /** `asOf`: when it was put away, which is before this runs */
  write: (asOf: string) => Promise<unknown>;
  /** the confirmation ("Done") */
  said: string;
  /** opened again when it is taken back */
  at?: { zone: string; id: string };
  /** what it was counted as, on which Bot (`RosterRow.waits`): the numbers go down with it.
   *  Absent for what no number counts */
  counted?: Counted;
  /** the Bot whose page holds it; absent for an Inbox item */
  bot?: string;
}

export interface BotsApi {
  edits: Record<string, DraftEdit>;
  setEdit: (id: string, edit: DraftEdit | null) => void;
  /** The one held now, also from a callback that began earlier. */
  editOf: (id: string) => DraftEdit | undefined;
  /** put away and not written yet, or not read again yet: in no list */
  gone: ReadonlySet<string>;
  /** Hide it now and write it once the way back is over (the line went, another thing was put
   *  away, the page or the window was left). So taking it back never depends on the network,
   *  and nothing written has to be undone. A write that fails puts it back and says so; one
   *  lost because the app was quit within those seconds leaves the thing in its list. */
  putAway: (what: PutAway) => void;
  /** Items the backend closed (a reply went out): out of the lists held here at once, and not
   *  put away a second time. */
  settled: (ids: string[]) => void;
  notify: (message: string, undo?: () => void) => void;
  picked: Record<string, string | null | undefined>;
  /** Open `id` in its zone and go to it (`useArrive`); null closes. */
  pick: (zone: string, id: string | null) => void;
  /** Keep `id` open without moving to it: a list that changes never changes what is open. */
  hold: (zone: string, id: string | null) => void;
  /** `from` left its zone: `to` opens, unless the person opened something else meanwhile. It
   *  is gone to only when they are still at `from`: never out of what they are typing. */
  passOn: (zone: string, from: string, to: string | null) => void;
  arriving: string | null;
  arrived: () => void;
  toChat: (prompt: string, send?: boolean) => boolean;
  /** Open a Bot, on one of its items when given (`zone` as `pick` takes it). */
  go: (bot: string, at?: { zone: string; id: string }) => void;
  openGear: (tab?: GearTab) => void;
}

export const BotsApiContext = createContext<BotsApi | null>(null);

export function useBots(): BotsApi {
  const api = useContext(BotsApiContext);
  if (!api) throw new Error('a Bots page is rendered outside BotsContent');
  return api;
}

const TOAST_MS = 3500;
/** A confirmation with a way back stays longer: it has to be read, then reached. */
const TOAST_UNDO_MS = 7000;

export interface Toast { message: string; undo?: () => void; n: number }
/** What was put away, with its way back, and any other message beside it: neither ends the other. */
export interface Toasts { away: Toast | null; note: Toast | null }

/** What `useArrive` calls the page's own title: gone to when nothing is left to open. */
const TITLE = ':title';

/** Replies being written, for as long as the app runs (`BotsApi.edits`). */
let heldEdits: Record<string, DraftEdit> = {};
/** Tests start without the last one's. */
export const forgetEdits = () => { heldEdits = {}; };

/** The state behind `BotsApi` and the toast it shows (one per open Bots page). */
export function useBotsApi({ close, onDispatch, go, openGear }: {
  close: () => void; onDispatch?: DispatchPrompt; go: BotsApi['go']; openGear: BotsApi['openGear'];
}): { api: BotsApi; toasts: Toasts; clearToast: (which: keyof Toasts) => void; leaving: Leaving[] } {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [edits, setEdits] = useState<Record<string, DraftEdit>>(heldEdits);
  const [gone, setGone] = useState<ReadonlySet<string>>(new Set());
  const [leaving, setLeaving] = useState<Leaving[]>([]);
  const [picked, setPicked] = useState<BotsApi['picked']>({});
  const [arriving, setArriving] = useState<string | null>(null);
  const [toasts, setToasts] = useState<Toasts>({ away: null, note: null });
  /** The one thing put away and not written yet. */
  const pending = useRef<{ ids: string[]; write: () => void; drop: () => void } | null>(null);
  const app = useContext(ToastContext);
  const mounted = useRef(true);

  const flush = useCallback(() => { const p = pending.current; pending.current = null; p?.write(); }, []);
  const say = useCallback((which: keyof Toasts, message: string, undo?: () => void) =>
    setToasts((all) => ({ ...all, [which]: { message, undo, n: (all[which]?.n ?? 0) + 1 } })), []);
  const notify = useCallback((message: string, undo?: () => void) => {
    // the page was closed meanwhile: said by the app
    if (mounted.current) say('note', message, undo); else app?.addToast({ severity: 'info', message });
  }, [say, app]);
  const clearToast = useCallback((which: keyof Toasts) => {
    if (which === 'away') flush();
    setToasts((all) => ({ ...all, [which]: null }));
  }, [flush]);
  useEffect(() => {
    mounted.current = true;
    // the window is hidden or closed: written now, and nothing offers a way back any more
    const leave = () => clearToast('away');
    const hidden = () => { if (document.visibilityState === 'hidden') leave(); };
    document.addEventListener('visibilitychange', hidden);
    window.addEventListener('pagehide', leave);
    return () => {
      mounted.current = false;
      document.removeEventListener('visibilitychange', hidden);
      window.removeEventListener('pagehide', leave);
      flush();
    };
  }, [flush, clearToast]);

  const editsNow = useRef(edits);
  const setEdit = useCallback((id: string, edit: DraftEdit | null) => {
    const put = ({ [id]: _old, ...rest }: Record<string, DraftEdit>) => (edit ? { ...rest, [id]: edit } : rest);
    editsNow.current = put(editsNow.current);
    // held also when the page was closed meanwhile: a save that ends then takes its words away
    heldEdits = put(heldEdits);
    setEdits(editsNow.current);
  }, []);
  const editOf = useCallback((id: string) => editsNow.current[id], []);
  const open = useRef(picked);
  const put = useCallback((zone: string, id: string | null) => {
    if (open.current[zone] === id) return;
    open.current = { ...open.current, [zone]: id };
    setPicked(open.current);
  }, []);
  const pick = useCallback((zone: string, id: string | null) => { put(zone, id); setArriving(id); }, [put]);
  const hold = put;
  const passOn = useCallback((zone: string, from: string, to: string | null) => {
    if (open.current[zone] !== from) return;
    put(zone, to);
    const at = document.activeElement;
    if (at === document.body || at?.closest(`[data-item-id="${CSS.escape(from)}"]`)) setArriving(to ?? TITLE);
  }, [put]);
  const arrived = useCallback(() => setArriving(null), []);

  const settled = useCallback((ids: string[]) => {
    if (pending.current?.ids.some((x) => ids.includes(x))) pending.current.drop();
    qc.setQueriesData<ItemOut[]>({ queryKey: ['overlay', 'inbox', 'items'] }, (rows) => rows?.filter((x) => !ids.includes(x.id)));
  }, [qc]);

  const putAway = useCallback<BotsApi['putAway']>(({ ids, write, said, at, bot, counted }) => {
    const mine: Leaving | undefined = counted && { ...counted };
    const asOf = new Date().toISOString();
    const show = () => {
      setGone((g) => { const n = new Set(g); ids.forEach((x) => n.delete(x)); return n; });
      setLeaving((all) => all.filter((x) => x !== mine));
    };
    const drop = () => {
      pending.current = null;
      setToasts((all) => ({ ...all, away: null }));
      show();
      void qc.invalidateQueries({ queryKey: overlayQuery.botsAttention().queryKey });
    };
    flush();
    setGone((g) => new Set([...g, ...ids]));
    if (mine) {
      setLeaving((all) => [...all, mine]);
      // the nav key's own number, best effort: its next read (a minute) is the truth
      qc.setQueryData<Attention[]>(overlayQuery.botsAttention().queryKey, (rows) => rows && without(rows, [mine], 0));
    }
    const done = async () => {
      if (mine) mine.at = Date.now();
      if (bot) {
        const its = { predicate: (q: Query) => q.queryKey[1] === 'bots' && q.queryKey.includes(bot) };
        await invalidateOverlay(qc, 'bots');
        // a Bot not on screen is read again too, or it would show this once more
        await qc.refetchQueries({ type: 'inactive', ...its });
        // asked for once more meanwhile (the next one put away): that answer is waited for
        await qc.refetchQueries({ type: 'active', predicate: (q) => its.predicate(q) && q.state.isInvalidated }, { cancelRefetch: false });
        // not read again: what is held here still lists it, so it stays hidden (one that was never
        // read, as the details of a Bot that has none, lists nothing)
        if (qc.getQueryCache().findAll(its).some((q) => q.state.data !== undefined && q.state.isInvalidated)) return;
      } else {
        qc.setQueriesData<ItemOut[]>({ queryKey: ['overlay', 'inbox', 'items'] }, (rows) => rows?.filter((x) => !ids.includes(x.id)));
        await invalidateOverlay(qc, 'inbox');
      }
      show();
    };
    pending.current = { ids, drop, write: () => {
      void write(asOf).then(done, (e: unknown) => {
        show();
        notify(`${t('ui.Bots.notWritten')} ${reasonOf(e)}`.trim());
        void invalidateOverlay(qc, bot ? 'bots' : 'inbox');
      });
    } };
    say('away', said, () => { drop(); if (at) pick(at.zone, at.id); });
  }, [flush, notify, say, pick, qc, t]);

  const toChat = useCallback((prompt: string, send = false) => {
    if (onDispatch?.(prompt, { autoSend: send })) { close(); return true; }
    notify(t('ui.Bots.noChat'));
    return false;
  }, [onDispatch, close, notify, t]);

  const api = useMemo<BotsApi>(() => ({ edits, setEdit, editOf, gone, putAway, settled, notify, picked, pick, hold, passOn, arriving, arrived, toChat, go, openGear }),
    [edits, setEdit, editOf, gone, putAway, settled, notify, picked, pick, hold, passOn, arriving, arrived, toChat, go, openGear]);
  return { api, toasts, clearToast, leaving };
}

/** The reason a refused request gives (a 4xx says why), else nothing. */
export const reasonOf = (e: unknown) => (isApiError(e) && e.statusCode < 500 ? e.message : '');

/** Put on the heading (or the row's button) of something that can be opened: when it was
 *  just opened it is scrolled into sight and focused, so it is found wherever it was opened
 *  from, and the keyboard goes on from there after the thing before it was put away. */
export function useArrive<E extends HTMLElement>(id: string) {
  const { arriving, arrived } = useBots();
  const ref = useRef<E | null>(null);
  useEffect(() => {
    if (arriving !== id || !ref.current) return;
    ref.current.focus({ preventScroll: true });
    ref.current.scrollIntoView?.({ block: 'nearest' });
    arrived();
  }, [arriving, id, arrived]);
  return ref;
}

export const isTextField = (el: EventTarget | null) =>
  el instanceof HTMLElement && (el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName));

/** Escape in a search clears it first; an empty one leaves the page, as anywhere. */
export const clearOnEscape = (words: string, set: (v: string) => void) => (e: ReactKeyboardEvent) => {
  if (e.key !== 'Escape' || !words) return;
  e.preventDefault();
  e.stopPropagation();
  set('');
};

/** The confirmation lines at the bottom of the page (`Toasts`). One waits while the pointer or
 *  the focus is on it; Cmd/Ctrl+Z takes back what the last one with a way back says was done. */
export function ToastLines({ toasts, onDone }: { toasts: Toasts; onDone: (which: keyof Toasts) => void }) {
  const which = toasts.away?.undo ? 'away' : toasts.note?.undo ? 'note' : null;
  const undo = which && toasts[which]?.undo;
  useEffect(() => {
    if (!undo) return undefined;
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.shiftKey || e.key.toLowerCase() !== 'z' || isTextField(e.target) || e.defaultPrevented) return;
      e.preventDefault();
      undo();
      onDone(which);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [undo, which, onDone]);
  return (
    <div className="bt-toast-place" role="status">
      {(['away', 'note'] as const).map((k) => toasts[k] && <ToastLine key={k} toast={toasts[k]} onDone={() => onDone(k)} />)}
    </div>
  );
}

function ToastLine({ toast, onDone }: { toast: Toast; onDone: () => void }) {
  const { t } = useTranslation();
  const [held, setHeld] = useState(false);
  const end = useRef(onDone);
  end.current = onDone;
  useEffect(() => { setHeld(false); }, [toast.n]);
  useEffect(() => {
    if (held) return undefined;
    const id = setTimeout(() => end.current(), toast.undo ? TOAST_UNDO_MS : TOAST_MS);
    return () => clearTimeout(id);
  }, [toast, held]);
  const { undo } = toast;
  return (
    <div className="bt-toast" data-testid="bots-toast" onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)} onBlur={() => setHeld(false)}>
      <span>{toast.message}</span>
      {undo && <button type="button" data-testid="bots-undo" title={`${modKeyLabel()}Z`} onClick={() => { undo(); onDone(); }}>{t('ui.Bots.undo')}</button>}
    </div>
  );
}

export function Ic({ n }: { n: string }) {
  return <span className="material-symbols-outlined icon-md" aria-hidden>{n}</span>;
}

/** A Bot's own mark: always the same icon and hue, so it is found without reading. */
export function Mark({ icon, hue, small, tone, label }: {
  icon: string; hue?: number; small?: boolean; tone?: 'error' | 'warning' | 'off'; label?: string;
}) {
  return (
    <span className="bt-mark" data-hue={hue} data-size={small ? 'sm' : undefined}>
      <Ic n={icon} />
      {tone && <i data-tone={tone} role="img" aria-label={label} title={label} />}
    </span>
  );
}

export function PageHead({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  const ref = useArrive<HTMLHeadingElement>(TITLE);
  return (
    <header className="bt-head">
      <div><h2 ref={ref} tabIndex={-1} data-testid="bot-title">{title}</h2>{sub && <p>{sub}</p>}</div>
      {children}
    </header>
  );
}

/** What stops a Bot, with the way to deal with it. */
export function StopLine({ children, action, onAction, tone = 'warning', testid = 'bot-stop' }: {
  children: ReactNode; action?: string; onAction?: () => void; tone?: 'warning' | 'error'; testid?: string;
}) {
  return (
    <div className="bt-stop" data-tone={tone} role="status" data-testid={testid}>
      <span>{children}</span>
      {action && onAction && <Act small onClick={onAction} data-testid={`${testid}-action`}>{action}</Act>}
    </div>
  );
}

export function Calm({ title, sub, icon = 'done_all', tone, children }: { title: string; sub?: string; icon?: string; tone?: 'error'; children?: ReactNode }) {
  return (
    <div className="bt-calm" data-tone={tone} data-testid="bot-calm">
      <Ic n={icon} />
      <b>{title}</b>
      {sub && <span>{sub}</span>}
      {children}
    </div>
  );
}

/** A message as paragraphs: mail rendered as text puts a blank line between every line, so
 *  a blank line becomes paragraph spacing. A long one is cut at `cut` px with "show all",
 *  measured again whenever the pane changes width. */
export function Quote({ text, cut = 120, small, testid }: { text: string; cut?: number; small?: boolean; testid?: string }) {
  const { t } = useTranslation();
  const ref = useRef<HTMLDivElement | null>(null);
  const [open, setOpen] = useState(false);
  const [long, setLong] = useState(false);
  const paragraphs = text.trim().split(/\n[ \t]*(?:\n[ \t]*)+/).filter((p) => p.trim());
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || open) return undefined;
    const measure = () => setLong(el.scrollHeight > el.clientHeight + 1);
    measure();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [text, open]);
  if (!paragraphs.length) return null;
  return (
    <div className="bt-quote" data-size={small ? 'sm' : undefined} data-testid={testid}>
      <div ref={ref} className="bt-quote-text" data-cut={open ? undefined : ''} data-long={long || undefined}
        style={{ ['--cut' as string]: `${cut}px` }}>
        {paragraphs.map((p, i) => <p key={i}>{p.trim()}</p>)}
      </div>
      {(long || open) && (
        <div className="mt-2">
          <Act small icon={open ? 'expand_less' : 'expand_more'} aria-expanded={open} onClick={() => setOpen(!open)} data-testid="bot-quote-toggle">
            {open ? t('ui.InboxOverlay.reply.showLess') : t('ui.InboxOverlay.reply.showMore')}</Act>
        </div>
      )}
    </div>
  );
}

/** A link out, only for an http(s) address. */
export function OpenLink({ url, label, testid, small }: { url: string | null | undefined; label: string; testid?: string; small?: boolean }) {
  const { notify } = useBots();
  const { t } = useTranslation();
  const to = webUrl(url);
  if (!to) return null;
  return (
    <Act out small={small} data-testid={testid}
      onClick={() => { void openExternal(to).catch(() => notify(t('ui.BotsReview.openFailed', { url: to }))); }}>{label}</Act>
  );
}

export interface RestGroup { key: string; label: string; count: number; icon: string; hue?: Hue; body: () => ReactNode; bulk?: { label: string; run: () => void } }

/** What can wait on a page: a tile with its count at the end, one list at a time. */
export function Rest({ zone, groups }: { zone: string; groups: RestGroup[] }) {
  const { t } = useTranslation();
  const { picked, hold } = useBots();
  const shown = groups.filter((g) => g.count > 0);
  const open = shown.find((g) => g.key === picked[zone]);
  if (!shown.length) return null;
  return (
    <section className="bt-rest" data-testid="bot-rest">
      <Section title={t('ui.Bots.notNow')} />
      <div className="lk-tiles">
        {shown.map((g) => (
          <Tile key={g.key} icon={g.icon} hue={g.hue ?? 5} label={g.label} count={g.count} open={g === open} data-testid={`bot-rest-${g.key}`}
            onClick={() => hold(zone, g === open ? null : g.key)} />
        ))}
      </div>
      {open && (
        <div className="lk-card mt-2">
          {open.bulk && <div className="bt-bulk"><Act small icon="done_all" onClick={open.bulk.run} data-testid={`bot-rest-bulk-${open.key}`}>{open.bulk.label}</Act></div>}
          <div className="bt-rest-list" data-testid={`bot-rest-list-${open.key}`}>{open.body()}</div>
        </div>
      )}
    </section>
  );
}

/** The button of a row opened in place, gone to when it was opened from elsewhere. */
export function ArriveButton({ id, ...rest }: { id: string } & ButtonHTMLAttributes<HTMLButtonElement>) {
  const ref = useArrive<HTMLButtonElement>(id);
  return <button ref={ref} type="button" {...rest} />;
}

/** The heading of a card opened from elsewhere. */
export function ArriveTitle({ id, children }: { id: string; children: ReactNode }) {
  const ref = useArrive<HTMLHeadingElement>(id);
  return <h3 ref={ref} tabIndex={-1}>{children}</h3>;
}

/** Messages that did not go out, or were not confirmed: they wait on the page of what was sent. */
export function UnsentLine({ count }: { count: number | undefined }) {
  const { t } = useTranslation();
  const { openGear } = useBots();
  return count ? <StopLine tone="error" testid="bots-unsent" action={t('ui.Bots.look')} onAction={() => openGear('sent')}>{t('ui.Bots.unsent', { count })}</StopLine> : null;
}

/** One row of a quiet list: who, what, when; opened in place. */
export function LineRow({ zone, id, who, what, when, late, children }: {
  zone: string; id: string; who: string; what: string; when?: string; late?: boolean; children: ReactNode;
}) {
  const { picked, pick } = useBots();
  const open = picked[zone] === id;
  return (
    <div className="bt-line" data-open={open || undefined} data-item-id={id} data-testid={`bot-line-${id}`}>
      <ArriveButton id={id} className="text-left" aria-expanded={open} onClick={() => pick(zone, open ? null : id)}>
        <span className="bt-line-who">{who}</span>
        <span className="bt-line-what">{what}</span>
        <span className="bt-line-when" data-late={late || undefined}>{when}</span>
        <Chevron down />
      </ArriveButton>
      {open && <div className="bt-line-body">{children}</div>}
    </div>
  );
}

/** Icon buttons at the right end of the page's bar; above the page when there is no bar. */
export function BarControls({ children }: { children: ReactNode }) {
  const slot = useContext(HeaderSlotContext);
  const row = <div className="flex items-center justify-end gap-0.5">{children}</div>;
  return slot ? createPortal(row, slot) : row;
}

export function BarButton({ icon, label, on, busy, onClick, testid }: {
  icon: string; label: string; on?: boolean; busy?: boolean; onClick: () => void; testid: string;
}) {
  return (
    <button type="button" className="icon-btn-lg text-[var(--color-text-muted)] hover:bg-[var(--color-hover)] hover:text-[var(--color-text)] disabled:opacity-40"
      aria-pressed={on} disabled={busy} title={label} aria-label={label} onClick={onClick} data-testid={testid}>
      <span className="material-symbols-outlined icon-md" aria-hidden>{icon}</span>
    </button>
  );
}
