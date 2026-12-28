/**
 * kit — what the settings pages are built from (docs/design/2026-12-28-swarm-out-and-settings.md,
 * Settings). A change is saved when it is made, and the row it was made in says that it was
 * saved, or that it was not and why, with the old value back. Drawn from ../look
 * (docs/design/2026-12-28-page-look.md); what only settings have is in ./settings.css.
 *
 * - `SetPage`      a page: its first line says what is true now; opened at a part by a link
 * - `Part`         a titled part of it (`id`: what a link opens it at): its mark, and its rows
 *                  in one card; `bare` when it brings its own
 * - `Card`         the card rows stand in
 * - `Lead`         the page's one tinted card: what it says, and what can be done about it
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
import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import { Act, Icon, Section, Setting, type Hue } from '../look';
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

export function Card({ children, testid }: { children: ReactNode; testid?: string }) {
  return <div className="lk-card lk-settings" data-testid={testid}>{children}</div>;
}

export function Part({ id, title, icon, hue, count, side, bare, children, testid }: {
  id?: string; title: ReactNode; icon: string; hue: Hue; count?: number;
  /** the one way on beside its title (a `Go`) */
  side?: ReactNode;
  bare?: boolean; children: ReactNode; testid?: string;
}) {
  const label = useId();
  return (
    <section className="st-part" data-part={id} data-testid={testid} aria-labelledby={label}>
      <Section icon={icon} hue={hue} count={count} title={<span id={label} tabIndex={-1}>{title}</span>}>{side}</Section>
      {bare ? children : <Card>{children}</Card>}
    </section>
  );
}

/** Something is open under a row or in a card. Escape pressed anywhere in it closes that, after
 *  a field that takes the key for itself and before the page. For that the keyboard has to be
 *  in it: a control that is disabled while it works loses it, and so does a button clicked in
 *  WebKit, so then what is open takes it. */
function useOpened(onEscape?: () => void) {
  const opened = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!onEscape) return;
    const at = document.activeElement;
    if (!at || at === document.body || at.matches(':disabled')) opened.current?.focus({ preventScroll: true });
  });
  const onKeyDown = onEscape && ((e: KeyboardEvent) => {
    if (e.key !== 'Escape' || e.nativeEvent.isComposing || e.defaultPrevented) return;
    e.preventDefault();
    onEscape();
  });
  return { opened, onKeyDown };
}

/** `level`: of its title, 3 on a page that starts with it, 5 inside a part. */
export function Lead({ hue, mark, title, level = 3, side, facts, children, more, foot, onEscape, part, testid }: {
  hue?: Hue; mark?: { icon: string; hue?: Hue }; title: ReactNode; level?: 3 | 5;
  /** at the right of its title: its state, or the one thing to do */
  side?: ReactNode;
  /** the whole width, under its text */
  facts?: ReactNode;
  children?: ReactNode;
  /** opens in it */
  more?: ReactNode;
  foot?: ReactNode; onEscape?: () => void; part?: string; testid?: string;
}) {
  const { opened, onKeyDown } = useOpened(onEscape);
  const Title = `h${level}` as 'h3' | 'h5';
  return (
    <section className="lk-focus st-lead" data-hue={hue} data-part={part} data-testid={testid} onKeyDown={onKeyDown}>
      <div className="st-lead-top">
        {mark && <span className="lk-mark" data-hue={mark.hue}><Icon n={mark.icon} size="md" /></span>}
        <div className="st-lead-what"><Title tabIndex={-1}>{title}</Title>{children}</div>
        {side && <div className="lk-acts">{side}</div>}
      </div>
      {facts}
      {more && <div ref={opened} className="st-lead-more" tabIndex={onEscape && -1}>{more}</div>}
      {foot && <div className="lk-foot"><div className="lk-acts">{foot}</div></div>}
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

/** `onEscape`: something is open under the row (`useOpened`). */
export function Row({ title, note, children, below, more, save, saved, onEscape, testid }: {
  title: ReactNode; note?: ReactNode; children?: ReactNode;
  /** said under the note */
  below?: ReactNode;
  /** opens under the row */
  more?: ReactNode;
  save?: SaveState; saved?: string; onEscape?: () => void; testid?: string;
}) {
  const { opened, onKeyDown } = useOpened(onEscape);
  return (
    <div className="st-row" data-testid={testid} onKeyDown={onKeyDown}>
      <Setting name={title} note={note} below={<>{below}{save && <SaveNote save={save} saved={saved} testid={testid && `${testid}-saved`} />}</>}>
        {children}
      </Setting>
      {more && <div ref={opened} className="st-more" tabIndex={onEscape && -1}>{more}</div>}
    </div>
  );
}

export function Seg<K extends string>({ value, items, onChange, label, disabled, testid }: {
  value: K | null; items: Array<{ key: K; label: string; hint?: string; testid?: string }>; onChange: (k: K) => void;
  label: string; disabled?: boolean; testid: string;
}) {
  return (
    <span className="lk-seg" role="group" aria-label={label} data-testid={testid}>
      {items.map((x) => (
        <button key={x.key} type="button" aria-pressed={x.key === value} title={x.hint} disabled={disabled}
          data-testid={x.testid ?? `${testid}-${x.key}`} onClick={() => { if (x.key !== value) onChange(x.key); }}><span className="lk-cut">{x.label}</span></button>
      ))}
    </span>
  );
}

/** `rest`: said first and chosen by nobody, when `value` is none of them ("4 others"). */
export function Pick({ value, items, onChange, label, disabled, rest, testid }: {
  value: string; items: Array<{ id: string; name: string; testid?: string }>; onChange: (id: string) => void; label: string;
  disabled?: boolean; rest?: string; testid: string;
}) {
  return (
    <select className="st-field" value={value} aria-label={label} disabled={disabled} data-testid={testid}
      onChange={(e) => onChange(e.target.value)}>
      {rest !== undefined && <option value="" disabled>{rest}</option>}
      {items.map((x) => <option key={x.id} value={x.id} data-testid={x.testid ?? `${testid}-${x.id}`}>{x.name}</option>)}
    </select>
  );
}

/** `value`: what is stored (undefined while it is not read: the field waits). `onSave` gets
 *  the trimmed text; afterwards what is stored is shown, the old value when it was refused. */
export function SavedText({ value, onSave, label, placeholder, path, testid }: {
  value: string | undefined; onSave: (text: string) => Promise<unknown>; label: string; placeholder?: string;
  /** it is a folder: as wide as it is long */
  path?: boolean; testid: string;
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
    <input className="st-field" data-path={path || undefined} title={path && stored ? stored : undefined} value={text ?? stored} aria-label={label} placeholder={placeholder} disabled={value === undefined} readOnly={busy}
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
    <div className="st-failed" role="alert" data-testid={testid}>
      <span>{children}</span>
      <Act small icon="refresh" onClick={onRetry} data-testid={`${testid}-retry`}>{t('common.button.retry')}</Act>
    </div>
  );
}

export function OpenFolder({ path, testid }: { path: string; testid: string }) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);
  if (!isDesktop() || !path) return null;
  return (
    <Act small out title={t('ui.Settings.openIn', { app: fileManagerName() })} data-testid={testid}
      onClick={() => { setFailed(false); revealInFolder(path).catch(() => setFailed(true)); }}>
      {failed ? t('ui.Settings.openFailed') : t('ui.Settings.open')}
    </Act>
  );
}
