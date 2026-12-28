/**
 * Honeycomb — what the Brain page opens on: a cell per Brain, three for what goes with the
 * person, one to make a new Brain (./comb places them). The deeper a Brain's colour, the more
 * of what it knows is from this week. Each cell is a button over its own SVG hexagon: one tab
 * stop, the arrows move between cells. Below 640 px the same rows are shown as a list instead
 * (./BrainList `CellList`, brain.css).
 *
 * @exports Honeycomb, OwnCell, NEW, MORE
 */
import { Fragment, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { HIGH, layComb, stepFrom } from './comb';
import { splitQuiet, type BrainRow, type ViewKey } from './brainRows';

/** A fixed cell: its own icon and hue in the list, its own colour here. */
export interface OwnCell { key: ViewKey; name: string; says: string; icon: string; hue: number }
export const NEW = ':new';
export const MORE = ':more';

const hexagon = (r: number) => Array.from({ length: 6 }, (_, k) => {
  const a = (Math.PI / 3) * k - Math.PI / 2;
  return `${(50 + r * Math.cos(a)).toFixed(2)} ${(50 * HIGH + r * Math.sin(a)).toFixed(2)}`;
}).join('L');
/** Inside its cell by half the gap; the outline's round corners take the rest. */
const PATH = `M${hexagon(50 * HIGH - 5)}Z`;

/** A name may break after what joins its parts, before it breaks inside one. */
const Breakable = ({ text }: { text: string }) => (
  <>{text.split(/(?<=[-_./])/).map((p, i) => <Fragment key={i}>{i > 0 && <wbr />}{p}</Fragment>)}</>
);

interface Cell { key: ViewKey; name: string; says: string; mark?: string; tone: string; title?: string }

export function Honeycomb({ rows, own, at, onOpen }: {
  rows: BrainRow[]; own: OwnCell[];
  /** the cell the person came back from: the keyboard goes on there */
  at?: ViewKey;
  onOpen: (key: ViewKey) => void;
}) {
  const { t } = useTranslation();
  const { cells, cols, height } = useMemo(() => {
    const { shown, more } = splitQuiet(rows);
    const cell = (r: BrainRow): Cell => ({ key: r.key, name: r.name, says: r.says, mark: r.mark, tone: `depth-${r.depth}`, title: r.description });
    const last: Cell[] = [];
    if (more.length) {
      last.push({ key: MORE, name: t('ui.BrainPage.moreBrains', { count: more.length }), says: t('ui.BrainPage.moreSays'), mark: more.find((r) => r.mark)?.mark, tone: 'depth-0' });
    }
    last.push({ key: NEW, name: t('ui.BrainPage.newBrain'), says: '', tone: 'new' });
    return layComb<Cell>(shown.map(cell), own.map((o) => ({ key: o.key, name: o.name, says: o.says, tone: `own-${o.hue}` })), last);
  }, [rows, own, t]);

  const [stop, setStop] = useState<ViewKey | undefined>(at);
  const box = useRef<HTMLDivElement>(null);
  const current = Math.max(0, cells.findIndex((c) => c.item.key === stop));
  const focus = (key: ViewKey) => box.current?.querySelector<HTMLElement>(`[data-key="${CSS.escape(key)}"]`)?.focus();

  // back from a view: its cell, or the one it is behind, once the Brains are there; on a page
  // too narrow for cells (brain.css: not displayed, so it takes no focus) its row
  const came = useRef(at);
  useEffect(() => {
    const from = came.current;
    const key = [from, MORE].find((k) => cells.some((c) => c.item.key === k));
    if (!from || (!key && !rows.length)) return;
    came.current = undefined;
    if (document.activeElement !== document.body) return;
    if (key) { setStop(key); focus(key); }
    const page = box.current?.closest('.pl-in');
    if (document.activeElement === document.body) page?.querySelector<HTMLElement>(`[data-testid="${CSS.escape(`brains-item-${from}`)}"]`)?.focus();
    if (document.activeElement === document.body) page?.querySelector<HTMLElement>('[data-testid="place-title"]')?.focus();
  }, [cells, rows.length]);

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.altKey || e.metaKey || e.ctrlKey || e.shiftKey || !/^(Arrow|Home$|End$)/.test(e.key)) return;
    e.preventDefault();
    const { key } = cells[stepFrom(cells, current, e.key)].item;
    setStop(key);
    focus(key);
  };

  return (
    <div ref={box} className="br-comb" role="group" aria-label={t('ui.BrainPage.allBrains')} data-testid="honeycomb" data-own-arrows onKeyDown={onKeyDown}
      style={{ '--cols': cols, aspectRatio: `${cols} / ${height}` } as CSSProperties}>
      {cells.map(({ item: c, x, y }, i) => (
        <button key={c.key} type="button" className="br-cell" data-tone={c.tone} data-key={c.key} data-testid={`cell-${c.key}`} tabIndex={i === current ? 0 : -1}
          style={{ left: `${(x / cols) * 100}%`, top: `${(y / height) * 100}%` }} title={[c.name, c.mark, c.title].filter(Boolean).join('\n')}
          aria-label={[c.name, c.says, c.mark].filter(Boolean).join(', ')} onFocus={() => setStop(c.key)} onClick={() => onOpen(c.key)}>
          <svg viewBox={`0 0 100 ${100 * HIGH}`} aria-hidden><path d={PATH} /></svg>
          <span className="br-cell-name"><Breakable text={c.name} /></span>
          {c.says && <span className="br-cell-says">{c.says}</span>}
          {c.mark && <i aria-hidden data-testid={`cell-mark-${c.key}`} />}
        </button>
      ))}
    </div>
  );
}
