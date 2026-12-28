/**
 * kit — what the settings pages are built from (docs/design/2026-12-28-swarm-out-and-settings.md,
 * Settings). A change is saved when it is made, and the row it was made in says that it was
 * saved, or that it was not and why, with the old value back. Styles: ./settings.css.
 *
 * - `SetPage`      a page: its first line says what is true now; opened at a part by a link
 * - `Part`         a titled part of it (`id`: what a link opens it at)
 * - `Row`          one setting: name, what it means, its value or control, what opens under it
 * - `Seg`          one of a few, saved at the click
 * - `Pick`         one of many (a native select)
 * - `SavedText`    a text saved on Enter and when the field is left; Escape puts it back
 * - `useSave`      the state behind a control that saves, and what `SaveNote` says about it
 * - `ReadFailed`   a read that failed, with the way to try again
 * - `OpenFolder`   shows a folder in the file manager (desktop only)
 *
 * @exports the above, `Landing`, `SaveState`, `reasonOf`
 */
import { useCallback, useEffect, useId, useRef, useState, type ReactNode, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import { PlaceHead, PlacePage } from '../places/kit';
import { extractErrorResponse } from '../../services/api';
import { isDesktop } from '../../services/tauri';
import { fileManagerName } from '../../utils/platform';
import { revealInFolder } from '../../utils/openExternal';

/** Where a link opens a page: a part of it, and which request it was. */
export interface Landing { part?: string; asked: number }

/** Goes to the part once the page above it has its height (`ready`), once per request. The
 *  part's title takes the focus, so the keyboard and a screen reader go on from there. */
function useLanding(at: Landing | undefined, ready: boolean, root: RefObject<HTMLElement | null>) {
  const done = useRef<number | null>(null);
  useEffect(() => {
    if (!at || !ready || done.current === at.asked) return;
    const first = done.current === null;
    done.current = at.asked;
    const part = at.part && root.current?.querySelector<HTMLElement>(`[data-part="${at.part}"]`);
    if (part) {
      part.scrollIntoView?.({ block: 'start' });
      part.querySelector<HTMLElement>('[tabindex="-1"]')?.focus({ preventScroll: true });
    } else if (!first && root.current) root.current.scrollTop = 0;
  }, [at, ready, root]);
}

export function SetPage({ title, sub, at, ready = true, children }: {
  /** absent when what is on the page has its own title (steps that replace it) */
  title?: ReactNode; sub?: ReactNode; at?: Landing; ready?: boolean; children: ReactNode;
}) {
  const work = useRef<HTMLDivElement>(null);
  useLanding(at, ready, work);
  return (
    <PlacePage testid="settings-body" scrollRef={work}>
      {title && <PlaceHead title={title} sub={sub} />}
      {children}
    </PlacePage>
  );
}

export function Part({ id, title, note, children, testid }: {
  id?: string; title: ReactNode; note?: ReactNode; children: ReactNode; testid?: string;
}) {
  const label = useId();
  return (
    <section className="st-part" data-part={id} data-testid={testid} aria-labelledby={label}>
      <h3 className="pl-zone" id={label} tabIndex={-1}>{title}</h3>
      {note && <p className="st-part-note">{note}</p>}
      {children}
    </section>
  );
}

export type SaveState = { kind: 'idle' | 'saving' | 'saved' } | { kind: 'failed'; why: string };

/** Why a request was refused, in the backend's words, without the setting's internal name. */
export const reasonOf = (e: unknown): string => extractErrorResponse(e).message.replace(/^[a-z]+(_[a-z]+)+: /, '');

const SAID_MS = 4000;

/** `run` does one write and says how it went; true when it was saved. A later one wins. */
export function useSave(): { save: SaveState; run: (write: () => Promise<unknown>) => Promise<boolean> } {
  const [save, setSave] = useState<SaveState>({ kind: 'idle' });
  const turn = useRef(0);
  useEffect(() => {
    if (save.kind !== 'saved') return undefined;
    const id = setTimeout(() => setSave({ kind: 'idle' }), SAID_MS);
    return () => clearTimeout(id);
  }, [save]);
  const run = useCallback(async (write: () => Promise<unknown>) => {
    const mine = ++turn.current;
    setSave({ kind: 'saving' });
    try {
      await write();
      if (mine === turn.current) setSave({ kind: 'saved' });
      return true;
    } catch (e) {
      if (mine === turn.current) setSave({ kind: 'failed', why: reasonOf(e) });
      return false;
    }
  }, []);
  return { save, run };
}

/** Always there: a screen reader announces a change of a status, not a new one. */
export function SaveNote({ save, saved, testid }: { save: SaveState; saved?: string; testid?: string }) {
  const { t } = useTranslation();
  return (
    <span role="status" className="st-saved" data-state={save.kind} data-testid={testid}>
      {save.kind === 'saving' && t('ui.Settings.saving')}
      {save.kind === 'saved' && (saved ?? t('ui.Settings.saved'))}
      {save.kind === 'failed' && t('ui.Settings.notSaved', { why: save.why })}
    </span>
  );
}

/** `onEscape`: something is open under the row. Escape pressed anywhere in the row closes it,
 *  after a field that takes the key for itself and before the page. For that the keyboard has
 *  to be in the row: a control that is disabled while it works loses it, and so does a button
 *  clicked in WebKit, so then what is open takes it. */
export function Row({ title, note, children, below, more, save, saved, onEscape, testid }: {
  title: ReactNode; note?: ReactNode; children?: ReactNode;
  /** a control too wide for the right side */
  below?: ReactNode;
  /** opens under the row */
  more?: ReactNode;
  save?: SaveState; saved?: string; onEscape?: () => void; testid?: string;
}) {
  const opened = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!onEscape) return;
    const at = document.activeElement;
    if (!at || at === document.body || at.matches(':disabled')) opened.current?.focus({ preventScroll: true });
  });
  return (
    <div className="st-row" data-testid={testid} onKeyDown={onEscape && ((e) => {
      if (e.key !== 'Escape' || e.nativeEvent.isComposing || e.defaultPrevented) return;
      e.preventDefault();
      onEscape();
    })}>
      <div className="st-name"><b>{title}</b>{note && <div className="st-note">{note}</div>}</div>
      {children && <div className="st-value">{children}</div>}
      {below && <div className="st-below">{below}</div>}
      {save && <SaveNote save={save} saved={saved} testid={testid && `${testid}-saved`} />}
      {more && <div ref={opened} className="st-more" tabIndex={onEscape && -1}>{more}</div>}
    </div>
  );
}

export function Seg<K extends string>({ value, items, onChange, label, disabled, testid }: {
  value: K | null; items: Array<{ key: K; label: string; hint?: string }>; onChange: (k: K) => void;
  label: string; disabled?: boolean; testid: string;
}) {
  return (
    <span className="st-seg" role="group" aria-label={label} data-testid={testid}>
      {items.map((x) => (
        <button key={x.key} type="button" aria-pressed={x.key === value} title={x.hint} disabled={disabled}
          data-testid={`${testid}-${x.key}`} onClick={() => { if (x.key !== value) onChange(x.key); }}>{x.label}</button>
      ))}
    </span>
  );
}

export function Pick({ value, items, onChange, label, disabled, testid }: {
  value: string; items: Array<{ id: string; name: string }>; onChange: (id: string) => void; label: string; disabled?: boolean; testid: string;
}) {
  return (
    <select className="st-field" value={value} aria-label={label} disabled={disabled} data-testid={testid}
      onChange={(e) => onChange(e.target.value)}>
      {items.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
    </select>
  );
}

/** `value`: what is stored (undefined while it is not read: the field waits). `onSave` gets
 *  the trimmed text; afterwards what is stored is shown, the old value when it was refused. */
export function SavedText({ value, onSave, label, placeholder, testid }: {
  value: string | undefined; onSave: (text: string) => Promise<unknown>; label: string; placeholder?: string; testid: string;
}) {
  const [text, setText] = useState<string | null>(null);   // null: not being changed
  const [busy, setBusy] = useState(false);
  const sending = useRef(false);   // Enter, then leaving the field: one write
  const stored = value ?? '';
  const commit = async () => {
    if (text === null || sending.current) return;
    if (text.trim() === stored) { setText(null); return; }
    sending.current = true;
    setBusy(true);
    try { await onSave(text.trim()); } finally { sending.current = false; setBusy(false); setText(null); }
  };
  return (
    <input className="st-field" value={text ?? stored} aria-label={label} placeholder={placeholder} disabled={value === undefined} readOnly={busy}
      spellCheck={false} autoComplete="off" data-testid={testid}
      onChange={(e) => setText(e.target.value)} onBlur={() => { void commit(); }}
      onKeyDown={(e) => {
        if (e.nativeEvent.isComposing) return;
        if (e.key === 'Enter') void commit();
        if (e.key === 'Escape' && text !== null && text !== stored) {
          e.preventDefault();
          e.stopPropagation();
          setText(null);
        }
      }} />
  );
}

export function ReadFailed({ children, onRetry, testid }: { children: ReactNode; onRetry: () => void; testid: string }) {
  const { t } = useTranslation();
  return (
    <p className="st-failed" role="alert" data-testid={testid}>
      <span>{children}</span>
      <button type="button" className="bt-link" onClick={onRetry} data-testid={`${testid}-retry`}>{t('common.button.retry')}</button>
    </p>
  );
}

export function OpenFolder({ path, testid }: { path: string; testid: string }) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);
  if (!isDesktop() || !path) return null;
  return (
    <button type="button" className="bt-link" data-testid={testid}
      onClick={() => { setFailed(false); revealInFolder(path).catch(() => setFailed(true)); }}>
      {failed ? t('ui.Settings.openFailed') : t('ui.Settings.openIn', { app: fileManagerName() })}
    </button>
  );
}
