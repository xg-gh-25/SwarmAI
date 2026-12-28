/**
 * runsTable — the rows of the Swarm Out runs answer as they travel (backend
 * core/swarm_out_answer ``pack``): one column per field instead of the field's name in front
 * of every value of every run, so the list of 800 runs is a few hundred KB and not some MB.
 *
 * A field inside a part is named by its path (`result.ended_at`). A column under `same` holds
 * each value's place in that list. null: the row does not say, and what a row does not say is
 * null (or an empty list) here too, so a reader needs no other case for it.
 *
 * @exports RunsTable, rowsOf
 */
import type { SwarmOutRun } from './swarmOut';

export interface RunsTable {
  n: number;
  cols: Record<string, unknown[]>;
  same: Record<string, unknown[]>;
}

type Part = Record<string, unknown>;

/** A row of no list says these by leaving them out. */
const RESULT = { ended_at: null, active_s: null, tokens: null, cost_usd: null, pipeline: null };

export function rowsOf({ n, cols, same }: RunsTable): SwarmOutRun[] {
  const rows: Part[] = Array.from({ length: n }, () => ({}));
  for (const [field, col] of Object.entries(cols)) {
    const values = same[field];
    const path = field.split('.');
    const leaf = path.pop() as string;
    for (let i = 0; i < n; i += 1) {
      const v = values ? values[col[i] as number] : col[i];
      if (v == null) continue;
      let at = rows[i];
      for (const p of path) at = (at[p] ??= {}) as Part;
      at[leaf] = v;
    }
  }
  for (const row of rows) {
    // the backend sends who dispatched it only when it does not know of owners at all
    if (row.dispatched_from === undefined) row.owner_session ??= null;
    row.session_id ??= null;
    row.why ??= null;
    if (row.settle) row.settle = { why_not: [], settled: null, ...(row.settle as Part) };
    if (row.funnel) row.funnel = { gates: [], current: null, ask: null, reruns: 0, ...(row.funnel as Part) };
    if (row.result) {
      const { work, pipeline, ...said } = row.result as Part;
      row.result = { ...RESULT, ...said,
        ...(pipeline ? { pipeline: { run_id: null, profile: null, audit: [], ...(pipeline as Part) } } : {}),
        work: { repos: null, files: [], ...(work as Part), human: { answered_questions: 0, ...((work as Part | undefined)?.human as Part) } } };
    }
  }
  return rows as unknown as SwarmOutRun[];
}
