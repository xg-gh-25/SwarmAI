/**
 * parts — the pieces an item to decide and an opened ToDo are built from.
 *
 * - `Choice`     one way to decide, a button as wide as the card; `pick`: the one Swarm would take,
 *                filled. They stand in `Choices`
 * - `Foot`       the end of the large card: what is no decision (the file, the session, asking
 *                first), at its right
 * - `once`       a press for what it was made on: the second click of a double click does nothing,
 *                or it would act on what took the place of the first
 * - `Confirm`    asked before what cannot be taken back; Escape or Cancel leaves it, and the
 *                focus goes back to the button that asked
 * - `ErrorLine`  why the last try was refused
 * - `OpenFile`   the file beside the page, and closed again
 * - `Diff`       a difference as plain text: + lines, - lines, the lines around them
 * - `useGoTo`    the focus on something that is about to be drawn
 * - `focusFree`  whether the focus may be moved
 * - `ListedFiles`, `useListed`  the files a part of the page has on screen, for ↑ and ↓
 *
 * @exports the pieces above, bodyOf
 */
import { createContext, useContext, useEffect, useRef, type ButtonHTMLAttributes, type MouseEvent, type ReactNode, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import { Act, Icon } from '../../look';
import { usePageCanvas } from '../PageCanvas';
import { usePageFile, type PageFile } from '../pageFiles';

export const once = (act: () => void) => (e: MouseEvent) => { if (e.detail < 2) act(); };

export function Choices({ children }: { children: ReactNode }) {
  return <div className="ny-choices">{children}</div>;
}

/** `sub`: what it means, in a line under its name. */
export function Choice({ icon, label, sub, pick, danger, onClick, ...rest }: Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'type' | 'onClick'> & {
  icon: string; label: ReactNode; sub?: ReactNode; pick?: boolean; danger?: boolean; onClick: () => void; 'data-testid'?: string; 'data-id'?: string;
}) {
  return (
    <button {...rest} type="button" className="ny-choice text-left" data-pick={pick || undefined} data-danger={danger || undefined} onClick={once(onClick)}>
      <Icon n={icon} /><span><b>{label}</b>{sub && <small>{sub}</small>}</span>
    </button>
  );
}

export function Foot({ say, children }: { say?: string; children: ReactNode }) {
  return <div className="lk-foot lk-acts">{say && <span>{say}</span>}<span className="lk-gap" />{children}</div>;
}

export function ErrorLine({ error, testid = 'needs-you-decide-error' }: { error: string; testid?: string }) {
  return error ? <p className="bt-note" data-tone="error" role="alert" data-testid={testid}>{error}</p> : null;
}

export function Confirm({ what, consequence, onConfirm, onCancel, busy, testid }: {
  what: string; consequence: string; onConfirm: () => void; onCancel: () => void; busy: boolean; testid: string;
}) {
  const { t } = useTranslation();
  const no = useRef<HTMLButtonElement>(null);
  const asker = useRef(typeof document === 'undefined' ? null : document.activeElement as HTMLElement | null);
  useEffect(() => {
    const back = asker.current;
    no.current?.focus();
    return () => { if (back?.isConnected && (document.activeElement === document.body || !document.activeElement)) back.focus(); };
  }, []);
  return (
    <div className="ny-confirm" role="group" aria-label={what} data-testid={`${testid}-confirm`}
      onKeyDown={(e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onCancel(); } }}>
      <span>{t('needYou.decide.sure')} {consequence}</span>
      <div className="lk-acts">
        <Act data-danger="" disabled={busy} data-testid={`${testid}-confirm-yes`} onClick={once(onConfirm)}>{what}</Act>
        <Act ref={no} disabled={busy} data-testid={`${testid}-confirm-no`} onClick={onCancel}>{t('needYou.decide.cancel')}</Act>
      </div>
    </div>
  );
}

export function OpenFile({ file }: { file: PageFile }) {
  const { t } = useTranslation();
  const { file: shown, open } = usePageCanvas();
  // folded to the side it is not in sight: the button brings it back
  const on = usePageFile('needs-you').side !== 'folded' && shown?.path === file.path;
  return (
    <Act small icon={on ? 'close' : 'description'} aria-pressed={on} data-testid="needs-you-file" onClick={() => open(file)}>
      {on ? t('ui.NeedsPage.closeFile') : t('ui.NeedsPage.seeFile')}
    </Act>
  );
}

/** Nothing has the focus, or something inside `at` does: only then may it be moved. */
export function focusFree(at?: Element | null): boolean {
  const on = document.activeElement;
  return !on || on === document.body || !on.isConnected || !!at?.contains(on);
}

/** `go(selector)`: the focus goes to that element inside `root`, now or as soon as it is there. */
export function useGoTo(root: RefObject<HTMLElement | null>): (selector: string) => void {
  const to = useRef<string | null>(null);
  const look = () => {
    const el = to.current && root.current?.querySelector<HTMLElement>(to.current);
    if (el) { to.current = null; el.focus(); }
  };
  useEffect(look);
  return (selector) => { to.current = selector; look(); };
}

/** Where a part of the page says which files it shows (NeedsPage puts them in one order). */
export const ListedFiles = createContext<(part: string, files: PageFile[]) => void>(() => undefined);

/** `files` must keep its identity while nothing changes. */
export function useListed(part: string, files: PageFile[]): void {
  const say = useContext(ListedFiles);
  useEffect(() => { say(part, files); return () => say(part, []); }, [say, part, files]);
}

/** A unified diff without its own headers: the file's (`--- ` and `+++ ` only before the first
 *  hunk, so a removed line that starts with `-- ` is kept) and each hunk's `@@ ` line. */
export function bodyOf(diff: string): string[] {
  const out: string[] = [];
  let inHunk = false;
  for (const l of diff.split('\n')) {
    if (l.startsWith('@@ ')) { inHunk = true; continue; }
    if (!inHunk && (l.startsWith('--- ') || l.startsWith('+++ '))) continue;
    out.push(l);
  }
  return out;
}

const signOf = (l: string) => (l.startsWith('+') ? 'add' : l.startsWith('-') ? 'del' : undefined);

export function Diff({ diff, testid }: { diff: string; testid: string }) {
  const { t } = useTranslation();
  return (
    // focusable: it scrolls, and a keyboard has no other way down
    <div className="ny-diff" tabIndex={0} data-own-arrows role="group" aria-label={t('ui.NeedsPage.change')} data-testid={testid}>
      {bodyOf(diff).map((l, n) => <span key={n} data-sign={signOf(l)}>{l || ' '}</span>)}
    </div>
  );
}
