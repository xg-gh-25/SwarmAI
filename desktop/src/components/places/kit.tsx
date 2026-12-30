/**
 * kit — what the pages of Needs You, All Chats, Outputs and Brain are built from
 * (docs/design/2026-12-27-places.md). Presentational: each page keeps its own data and state.
 * Drawn from ../look (docs/design/2026-12-28-page-look.md). Styles: ./place.css, and
 * ../bots/bots.css for what looks the same on the Bots page.
 *
 * - `PlacePage`     the scrolling page; `width="text"` for a page that is read
 * - `PlaceHead`     the page's first line answers its question ("6 made today"); the bar above
 *                   already says which page it is
 * - `PlaceSearch`   the search, plain or (`big`) the first thing on the page; Escape clears it
 * - `useComposing`  whether a word is still being composed in it (Chinese, Japanese, Korean)
 * - `Kinds`         one choice of a few
 * - `Quiet`         what can wait: tiles at the end, one list at a time
 * - `Rows`          the card that rows stand in: `Entry`, `FileRow`, or the look's own rows
 * - `Entry`         a sentence that opens in place
 * - `FileRow`       one file, lit while it is open beside the page
 * - `State`         working / waiting, in words
 * - `usePressed`    what was pressed last on it
 * - `Marked`        a text with the searched words marked
 */
import '../bots/bots.css';
import './place.css';
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode, type RefObject } from 'react';
import { usePageCanvas } from './PageCanvas';
import { clearOnEscape } from '../bots/kit';
import { Chevron, Icon, Open, Section, Tile, type Hue } from '../look';

/** What was pressed last, by hand or by Enter: what a file was opened from. null after any other
 *  key (↑ and ↓ walk to files that nothing was pressed for). */
export function usePressed(): RefObject<Element | null> {
  const at = useRef<Element | null>(null);
  useEffect(() => {
    const on = (e: Event) => {
      const pressed = e.type === 'click' || ['Enter', ' '].includes((e as KeyboardEvent).key);
      at.current = pressed && e.target instanceof Element ? e.target.closest('button, a, [role="treeitem"]') : null;
    };
    window.addEventListener('click', on, true);
    window.addEventListener('keydown', on, true);
    return () => { window.removeEventListener('click', on, true); window.removeEventListener('keydown', on, true); };
  }, []);
  return at;
}
/** *at*, while it is still on this page. */
export const pressedIn = (el: Element, at: RefObject<Element | null>) => (at.current && el.contains(at.current) ? at.current : null);

/** The page in its narrow form is another length: opening a file keeps its row in sight, and
 *  closing it brings back the scroll the page had before. */
/** `scrollRef`: the scrolling element, for a page that keeps a place of its own in it. */
export function PlacePage({ children, width, testid, scrollRef }: {
  children: ReactNode; width?: 'text'; testid: string; scrollRef?: RefObject<HTMLDivElement | null>;
}) {
  const beside = !!usePageCanvas().file;
  const own = useRef<HTMLDivElement>(null);
  const ref = scrollRef ?? own;
  const was = useRef(0);
  const first = useRef(true);
  const pressed = usePressed();
  useLayoutEffect(() => {
    const el = ref.current;
    if (first.current) { first.current = false; if (!beside) return; }
    if (!el) return;
    if (beside) (pressedIn(el, pressed) ?? el.querySelector('[data-open]'))?.scrollIntoView?.({ block: 'nearest' });
    else el.scrollTop = was.current;
  }, [beside, ref, pressed]);
  return (
    <div className="place-page" data-testid={testid}>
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

let composing = false;
const composingHeard = new Set<() => void>();
const compose = (on: boolean) => { composing = on; composingHeard.forEach((f) => f()); };
/** True from the first letter of a word that an input method composes to the word it becomes:
 *  until then the field holds letters nobody searches for. */
export const useComposing = () => useSyncExternalStore((f) => { composingHeard.add(f); return () => { composingHeard.delete(f); }; }, () => composing);

export function PlaceSearch({ value, onChange, label, big, testid }: {
  value: string; onChange: (v: string) => void; label: string; big?: boolean; testid: string;
}) {
  useEffect(() => () => compose(false), []);        // a field that goes away ends nothing itself
  return (
    <label className="pl-search" data-size={big ? 'big' : undefined}>
      <Icon n="search" size={big ? 'md' : 'sm'} />
      <input type="search" value={value} placeholder={label} aria-label={label} data-testid={testid}
        onCompositionStart={() => compose(true)} onCompositionEnd={() => compose(false)}
        onChange={(e) => onChange(e.target.value)} onKeyDown={clearOnEscape(value, onChange)} />
    </label>
  );
}

export function Kinds<K extends string>({ value, onChange, items, label, testid }: {
  value: K; onChange: (k: K) => void; label: string; testid: string; items: Array<{ key: K; label: string }>;
}) {
  return (
    <div className="lk-seg pl-kinds" role="group" aria-label={label} data-testid={testid}>
      {items.map((x) => (
        <button key={x.key} type="button" aria-pressed={x.key === value} data-testid={`${testid}-${x.key}`}
          onClick={() => onChange(x.key)}>{x.label}</button>
      ))}
    </div>
  );
}

export interface QuietGroup {
  key: string; label: string; icon?: string; hue?: Hue;
  /** absent: not counted. 0: the group is left out. A text is shown as it is ("95%") */
  count?: number | string;
  /** what it opens in place; without it the tile leads where `onOpen` does */
  body?: () => ReactNode;
  onOpen?: () => void;
}

/** Closed by default; `openKey`/`onOpenKey` when something else on the page opens a group too. */
export function Quiet({ groups, testid, title, openKey: held, onOpenKey }: {
  groups: QuietGroup[]; testid: string; title?: string; openKey?: string | null; onOpenKey?: (key: string | null) => void;
}) {
  const [own, setOwn] = useState<string | null>(null);
  const openKey = held === undefined ? own : held;
  const setOpen = onOpenKey ?? setOwn;
  const shown = groups.filter((g) => g.count !== 0);
  const open = shown.find((g) => g.key === openKey && g.body);
  if (!shown.length) return null;
  return (
    <section className="bt-rest" data-testid={testid}>
      {title && <Section title={title} />}
      <div className="lk-tiles">
        {shown.map((g) => (
          <Tile key={g.key} icon={g.icon ?? 'list'} hue={g.hue ?? 5} label={g.label} count={g.count?.toLocaleString()} open={g.body ? g === open : undefined} data-testid={`${testid}-${g.key}`}
            onClick={() => (g.body ? setOpen(g === open ? null : g.key) : g.onOpen?.())} />
        ))}
      </div>
      {open?.body && <div className="lk-card bt-rest-list" data-testid={`${testid}-list-${open.key}`}>{open.body()}</div>}
    </section>
  );
}

export function Rows({ children }: { children: ReactNode }) {
  return <div className="lk-card"><div className="lk-rows">{children}</div></div>;
}

/** Closed by default; `open`/`onToggle` when the page holds which one is open. */
export function Entry({ title, side, children, open: held, onToggle, testid }: {
  title: ReactNode; side?: ReactNode; children?: ReactNode; open?: boolean; onToggle?: () => void; testid?: string;
}) {
  const [own, setOwn] = useState(false);
  const open = held ?? own;
  return (
    <Open className="pl-entry" open={open} onToggle={onToggle ?? (() => setOwn(!own))} data-testid={testid}
      row={<span className="lk-say"><span>{title}</span>{side && <small>{side}</small>}</span>}>
      {children && <div className="pl-entry-body">{children}</div>}
    </Open>
  );
}

export function FileRow({ icon = 'description', hue = 0, title, side, open, onOpen, hint, testid }: {
  icon?: string; hue?: Hue; title: ReactNode; side?: ReactNode; open?: boolean; onOpen: () => void; hint?: string; testid?: string;
}) {
  return (
    <button type="button" className="lk-row pl-file text-left" data-open={open || undefined} aria-pressed={!!open} title={hint} onClick={onOpen} data-testid={testid}>
      <span className="lk-mark" data-hue={hue}><Icon n={icon} size="xs" /></span>
      <span className="lk-say"><span className="lk-cut">{title}</span>{side && <small className="lk-cut">{side}</small>}</span><Chevron />
    </button>
  );
}

export function State({ state, children }: { state: 'working' | 'waiting'; children: ReactNode }) {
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
