/**
 * kit — what the pages of Needs You, All Chats, Outputs and Brain are built from
 * (docs/design/2026-12-27-places.md). Presentational: each page keeps its own data and state.
 * Styles: ./place.css, and ../bots/bots.css for what looks the same on the Bots page.
 *
 * - `PlacePage`     the scrolling page; `width="text"` for a page that is read, `side` for a
 *                   list of its own on the left (Brain)
 * - `PlaceHead`     the page's first line answers its question ("6 made today"); the bar above
 *                   already says which page it is
 * - `PlaceSearch`   the search, plain or (`big`) the first thing on the page; Escape clears it
 * - `Kinds`         one choice of a few, as chips
 * - `Quiet`         what is not urgent, counted in one line at the end; one list at a time
 * - `Entry`         a sentence that opens in place
 * - `FileRow`       one file, lit while it is open beside the page
 * - `State`         working / waiting / done, in words
 * - `Marked`        a text with the searched words marked
 */
import '../bots/bots.css';
import './place.css';
import { useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { usePageCanvas } from './PageCanvas';
import { clearOnEscape, Ic } from '../bots/kit';

/** The page in its narrow form is another length: opening a file keeps its row in sight, and
 *  closing it brings back the scroll the page had before. */
/** `scrollRef`: the scrolling element, for a page that keeps a place of its own in it. */
export function PlacePage({ children, width, side, testid, scrollRef }: {
  children: ReactNode; width?: 'text'; side?: ReactNode; testid: string; scrollRef?: RefObject<HTMLDivElement | null>;
}) {
  const beside = !!usePageCanvas().file;
  const own = useRef<HTMLDivElement>(null);
  const ref = scrollRef ?? own;
  const was = useRef(0);
  const first = useRef(true);
  useLayoutEffect(() => {
    const el = ref.current;
    if (first.current) { first.current = false; if (!beside) return; }
    if (!el) return;
    if (beside) el.querySelector('[data-open]')?.scrollIntoView?.({ block: 'nearest' });
    else el.scrollTop = was.current;
  }, [beside, ref]);
  return (
    <div className="place-page" data-testid={testid}>
      {side}
      <div ref={ref} className="pl-work" onScroll={(e) => { if (!beside && e.target === e.currentTarget) was.current = e.currentTarget.scrollTop; }}><div className="pl-in" data-width={width}>{children}</div></div>
    </div>
  );
}

export function PlaceHead({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  return (
    <header className="pl-head">
      <div><h2 tabIndex={-1} data-testid="place-title">{title}</h2>{sub && <p>{sub}</p>}</div>
      {children}
    </header>
  );
}

export function PlaceSearch({ value, onChange, label, big, testid }: {
  value: string; onChange: (v: string) => void; label: string; big?: boolean; testid: string;
}) {
  return (
    <label className="pl-search" data-size={big ? 'big' : undefined}>
      <Ic n="search" />
      <input type="search" value={value} placeholder={label} aria-label={label} data-testid={testid}
        onChange={(e) => onChange(e.target.value)} onKeyDown={clearOnEscape(value, onChange)} />
    </label>
  );
}

export function Kinds<K extends string>({ value, onChange, items, label, testid }: {
  value: K; onChange: (k: K) => void; label: string; testid: string; items: Array<{ key: K; label: string; icon?: string }>;
}) {
  return (
    <div className="pl-kinds" role="group" aria-label={label} data-testid={testid}>
      {items.map((x) => (
        <button key={x.key} type="button" className="bt-chip" aria-pressed={x.key === value} data-testid={`${testid}-${x.key}`}
          onClick={() => onChange(x.key)}>{x.icon && <Ic n={x.icon} />}{x.label}</button>
      ))}
    </div>
  );
}

export interface QuietGroup {
  key: string; label: string;
  /** absent: not counted. 0: the group is left out. A text is shown as it is ("95%") */
  count?: number | string;
  /** what it opens in place; without it the chip does `onOpen` */
  body?: () => ReactNode;
  onOpen?: () => void;
}

/** Closed by default; `openKey`/`onOpenKey` when something else on the page opens a group too. */
export function Quiet({ groups, testid, openKey: held, onOpenKey }: {
  groups: QuietGroup[]; testid: string; openKey?: string | null; onOpenKey?: (key: string | null) => void;
}) {
  const [own, setOwn] = useState<string | null>(null);
  const openKey = held === undefined ? own : held;
  const setOpen = onOpenKey ?? setOwn;
  const shown = groups.filter((g) => g.count !== 0);
  const open = shown.find((g) => g.key === openKey && g.body);
  if (!shown.length) return null;
  return (
    <section className="bt-rest" data-testid={testid}>
      <div className="bt-chips">
        {shown.map((g) => (
          <button key={g.key} type="button" className="bt-chip" aria-expanded={g.body ? g === open : undefined} data-testid={`${testid}-${g.key}`}
            onClick={() => (g.body ? setOpen(g === open ? null : g.key) : g.onOpen?.())}>{g.label}{g.count != null && <b>{g.count.toLocaleString()}</b>}</button>
        ))}
      </div>
      {open?.body && <div className="bt-rest-list" data-testid={`${testid}-list-${open.key}`}>{open.body()}</div>}
    </section>
  );
}

/** Closed by default; `open`/`onToggle` when the page holds which one is open. */
export function Entry({ title, side, children, open: held, onToggle, testid }: {
  title: ReactNode; side?: ReactNode; children?: ReactNode; open?: boolean; onToggle?: () => void; testid?: string;
}) {
  const [own, setOwn] = useState(false);
  const open = held ?? own;
  return (
    <div className="pl-entry" data-open={open || undefined} data-testid={testid}>
      <button type="button" aria-expanded={open} onClick={onToggle ?? (() => setOwn(!own))}><span>{title}</span>{side && <small>{side}</small>}</button>
      {open && children && <div className="pl-entry-body">{children}</div>}
    </div>
  );
}

export function FileRow({ icon = 'description', title, side, open, onOpen, hint, testid }: {
  icon?: string; title: ReactNode; side?: ReactNode; open?: boolean; onOpen: () => void; hint?: string; testid?: string;
}) {
  return (
    <button type="button" className="pl-file" data-open={open || undefined} aria-pressed={!!open} title={hint} onClick={onOpen} data-testid={testid}>
      <Ic n={icon} /><span>{title}</span>{side && <small>{side}</small>}
    </button>
  );
}

export function State({ state, children }: { state: 'working' | 'waiting' | 'done'; children: ReactNode }) {
  return <span className="pl-state" data-state={state}><i aria-hidden />{children}</span>;
}

/** Case does not matter; the text is shown as it is written. */
export function Marked({ text, words }: { text: string; words: string }) {
  const w = words.trim();
  if (!w) return <>{text}</>;
  const out: ReactNode[] = [];
  const low = text.toLowerCase(), key = w.toLowerCase();
  // a character whose lower case is longer would shift every place after it
  if (low.length !== text.length) return <>{text}</>;
  let from = 0;
  for (let at = low.indexOf(key); at >= 0; at = low.indexOf(key, from)) {
    out.push(text.slice(from, at), <mark key={at}>{text.slice(at, at + key.length)}</mark>);
    from = at + key.length;
  }
  return <>{out}{text.slice(from)}</>;
}
