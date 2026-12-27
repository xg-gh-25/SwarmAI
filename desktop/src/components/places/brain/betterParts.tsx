/**
 * betterParts — the small pieces the three views of the Brain page share (MemoryView,
 * LibraryView, BetterView). Styles: ./views.css (`bv-`).
 *
 * - `Split`      one bar in parts, each with its colour and its size
 * - `Legend`     what the colours of a bar mean, each with its number
 * - `useListed`  the files the page lists, for ↑ ↓ : the page's own, then those of each list
 *                that is open under it (it hands them to `more` with `useMore`)
 * - `useWords`   a search field's words, and the same a moment after the typing stopped
 * - `toast`      the app's own confirmation line
 * - `errorText`  what the server said about a refused request
 *
 * @exports Split, Legend, Part, useListed, useMore, More, useWords, toast, errorText
 */
import './views.css';
import { useCallback, useEffect, useId, useMemo, useState, type ReactNode } from 'react';
import { isApiError } from '../../../services/api';
import { usePageFileOrder } from '../PageCanvas';
import type { PageFile } from '../pageFiles';

export interface Part { key: string; size: number; tint: string; label?: string; value?: ReactNode }

/** `of`: what the whole bar stands for, when the parts do not fill it. */
export function Split({ parts, of, label, tick, thin, testid }: {
  parts: Part[]; of?: number; label?: string; tick?: number; thin?: boolean; testid?: string;
}) {
  const total = Math.max(of ?? 0, parts.reduce((n, p) => n + p.size, 0)) || 1;
  return (
    <span className="bv-split" data-thin={thin || undefined} role={label ? 'img' : undefined} aria-label={label} aria-hidden={label ? undefined : true} data-testid={testid}>
      <span>{parts.filter((p) => p.size > 0).map((p) => <i key={p.key} data-part={p.key} style={{ width: `${(p.size / total) * 100}%`, background: p.tint }} />)}</span>
      {tick != null && <em style={{ left: `${tick * 100}%` }} />}
    </span>
  );
}

export function Legend({ parts, testid }: { parts: Part[]; testid?: string }) {
  return (
    <div className="bv-legend" data-testid={testid}>
      {parts.map((p) => (
        <span key={p.key} data-testid={testid ? `${testid}-${p.key}` : undefined}>
          <i aria-hidden style={{ background: p.tint }} />{p.label}{p.value != null && <> <b>{p.value}</b></>}</span>
      ))}
    </div>
  );
}

export type More = (list: string, files: PageFile[]) => void;

const sameFiles = (a: PageFile[] | undefined, b: PageFile[]) => a?.length === b.length && a.every((f, i) => f.path === b[i].path);

export function useListed(files: PageFile[]): More {
  const [more, setMore] = useState<Record<string, PageFile[]>>({});
  // a file listed twice (two passages found in it) is one stop for ↑ ↓
  usePageFileOrder(useMemo(() => [...new Map([...files, ...Object.values(more).flat()].map((f) => [f.path, f])).values()], [files, more]));
  // the same files in a new array are no change: a list built while rendering must not render again
  return useCallback((list, next) => setMore((was) => (sameFiles(was[list] ?? [], next) ? was : { ...was, [list]: next })), []);
}

/** In a list that comes and goes (a quiet one, what a search found): its files, for as long
 *  as it is there. */
export function useMore(more: More, files: PageFile[]): void {
  const list = useId();
  useEffect(() => { more(list, files); }, [more, list, files]);
  useEffect(() => () => more(list, []), [more, list]);
}

export function useWords(ms = 250): { typed: string; words: string; setTyped: (v: string) => void; waiting: boolean } {
  const [typed, set] = useState('');
  const [late, setLate] = useState('');
  const now = typed.trim();
  useEffect(() => {
    const id = setTimeout(() => setLate(now), now ? ms : 0);
    return () => clearTimeout(id);
  }, [now, ms]);
  const setTyped = useCallback((v: string) => set(v), []);
  return { typed, setTyped, words: now ? late : '', waiting: now !== late };
}

export const toast = (message: string, severity: 'info' | 'warning' = 'info') =>
  document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message, severity } }));

export function errorText(e: unknown): string {
  if (isApiError(e)) return e.response.detail || e.message;
  return (e as { message?: string })?.message ?? String(e);
}
