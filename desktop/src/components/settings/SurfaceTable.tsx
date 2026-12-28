/**
 * SurfaceTable — a table in a card. Where the card is too narrow for its columns each row
 * becomes a small block, its first cell as the name and the others behind their column's name,
 * so nothing is cut off and nothing scrolls sideways. The roles are written out: a browser drops
 * a table's own ones when its parts are laid out as blocks.
 *
 * @exports SurfaceTable, TableRow
 */
import './surface.css';
import type { ReactNode } from 'react';

type Cell = ReactNode | { node: ReactNode; span?: number; title?: string; testid?: string };
export interface TableRow { id: string; cells: Cell[]; testid?: string; quiet?: boolean }
const asCell = (c: Cell) => (c && typeof c === 'object' && 'node' in c ? c : { node: c as ReactNode });

export function SurfaceTable({ head, rows, label, testid, className = '', layout = 'numbers' }: {
  /** the columns' names; an empty one is a column of buttons */
  head: string[]; rows: TableRow[]; label: string; testid?: string; className?: string;
  /** numbers stand at the right; `text` starts at the left and wraps (class `sf-ends`: a state or a button at its end); `few`: columns that fit any width */
  layout?: 'numbers' | 'text' | 'few';
}) {
  return (
    <div className="lk-card sf-table-card">
      <table className={`sf-table ${className}`} role="table" aria-label={label} data-layout={layout} data-testid={testid}>
        <thead role="rowgroup"><tr role="row">{head.map((h, i) => <th key={i} role="columnheader" scope="col">{h}</th>)}</tr></thead>
        <tbody role="rowgroup">
          {rows.map((r) => {
            let at = 0;
            return (
              <tr key={r.id} role="row" data-testid={r.testid} data-quiet={r.quiet || undefined}>
                {r.cells.map((c, i) => {
                  const { node, span, title, testid: id } = asCell(c) as { node: ReactNode; span?: number; title?: string; testid?: string };
                  const name = head[at];
                  at += span ?? 1;
                  return <td key={i} role="cell" colSpan={span} title={title} data-testid={id} data-label={i > 0 && !span && name ? name : undefined}>{node}</td>;
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
