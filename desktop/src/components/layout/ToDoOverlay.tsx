/**
 * ToDoOverlay — the left-nav "ToDo" surface: a single sortable flat table.
 *
 * Redesigned run_7ccfe39f (was a 4-zone kanban + Flow/History toggle + 5 charts
 * + confirm/reject review closure — judged over-engineered). Now ONE table the
 * user reads at a glance:
 *
 *   ┌ FilterBar: Time range [7d|30d|90d|All] · Status chips ······· + New ToDo ┐
 *   ├ KPI row: Open · In Progress · Completed(range) · completion rate          ┤
 *   ├ Analytics strip (always visible): Weekly created-vs-completed bars +      ┤
 *   │                                   Source distribution horizontal bars     ┤
 *   ├ Table: Priority │ Title │ Source │ Status │ Created │ Updated │ Completed ┤
 *   │   click any header → toggle asc/desc; per-row Dispatch + Withdraw;        │
 *   │   click row → detail drawer                                               │
 *   └──────────────────────────────────────────────────────────────────────────┘
 *
 * DATA: fetch list(1000) + history(1000, windowDays) ONCE, merge+dedup by id
 * (prefer the newer updatedAt on collision), exclude status='deleted' entirely
 * (withdrawn = gone; the backend soft-delete does NOT filter deleted from list —
 * sqlite.py list_by_workspace — so we exclude client-side). One range-filtered
 * array feeds table + KPI + BOTH charts, so their口径 is always identical.
 *
 * ACTIONS: + New ToDo (inline form → create) · Dispatch (onDispatch: hand the work
 * packet to Swarm Out, which decides where it runs) · Do in a chat tab (onDispatchToTab:
 * the packet lands unsent in a free chat tab; not offered once Swarm Out holds the ToDo)
 * — both ChatPage-owned · Withdraw (todosService.delete + optimistic removal).
 * Row click → detail drawer (work packet + 4 timestamps). A ToDo waiting for the person
 * (To Confirm: something other than them said it is done) is decided in the drawer with
 * Confirm / Reopen (POST /confirm, /reopen); a closed one shows the fact Swarm closed it
 * on (closedBy) and can be reopened; an open one shows what closes it (doneWhen).
 *
 * PRESERVED CONTRACT (do not change — external consumers depend):
 *   • ToDoContent{onDispatch, close}  — overlaySurfaces.tsx
 *   • parseWorkPacket / WorkPacket    — re-exported from todoWorkPacket.ts (ChatPage imports that file)
 *
 * Local state ONLY — never MessageStore / active-tab mutation (OT01 safety).
 *
 * @exports ToDoContent, parseWorkPacket, WorkPacket
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation, Trans } from 'react-i18next';
import { overlayQuery, invalidateOverlay, TODO_DEFAULT_DAYS, TODO_FETCH_CAP } from './overlayQueries';
import { todosService } from '../../services/todos';
import { classifyLoadError } from '../../services/api';
import type { ToDo, Priority, ToDoAttachment, ToDoCondition } from '../../types/todo';
import {
  deriveStatus, canDoInTab, isSettled, sortTodos, filterByRange, computeKpis, weeklyBuckets, sourceDist, sourceLabel,
  type SortKey, type SortDir, type TodoStatusLabel,
} from './todoTable';
import { fmtTs, WorkbenchToolbar, OverlayDrawer } from './overlayShell';
import { parseWorkPacket, type WorkPacket } from './todoWorkPacket';
import { OverlayError } from './OverlayState';
import { Stat, SectionLabel, StatusBadge as Badge, Hint, tableHeadClass, type Tone } from '../overlay';

export interface ToDoContentProps {
  /** Hand a todo to Swarm Out, which decides where it runs (ChatPage handleDispatchTodo).
   *  Returns true when it landed in a chat tab the person goes to (→ host closes the
   *  overlay); false when it did not land in a tab: handed to the dispatch conductor
   *  (pages/chat/todoHandOff), or refused (→ overlay stays open). */
  onDispatch: (todo: ToDo) => boolean;
  /** Do a todo in a chat tab: its work packet lands, unsent, in a free tab
   *  (ChatPage handleDispatchTodoToTab). True when it landed (→ the overlay closes),
   *  false when every tab is busy or a draft is in the way. Absent → the action is not
   *  offered. */
  onDispatchToTab?: (todo: ToDo) => boolean;
  /** Host-owned close (called after a successful dispatch). */
  close: () => void;
}

// WorkPacket + parseWorkPacket live in todoWorkPacket.ts so ChatPage can use them
// without pulling this overlay into the first bundle; re-exported for existing callers.
export { parseWorkPacket, type WorkPacket } from './todoWorkPacket';

/** Merge a user's form edits INTO the existing work-packet JSON without dropping
 *  any key the form doesn't expose. This is the Gate-1 F6 safety property: the
 *  edit form exposes ONLY next_step, but buildDispatchPrompt (ChatPage) consumes
 *  9 keys (files/design_docs/commits/sessions/memory_refs/blockers/next_step/
 *  acceptance/notes) + possibly _missing_fields — a spread of the parsed existing
 *  packet preserves ALL of them (stronger than an explicit allow-list), so a
 *  system/dispatched todo never loses context on edit. `edits` overwrites only
 *  any key the form doesn't expose. Returns a JSON string for linkedContext, or
 *  undefined if the result is empty (no packet at all). `edits` overwrites only
 *  the named keys; every pre-existing key (incl. unknowns / _missing_fields) is
 *  carried through verbatim. */
function mergeWorkPacket(
  existing: string | null,
  edits: Partial<WorkPacket>,
): string | undefined {
  const base = parseWorkPacket(existing) ?? {};
  const merged: WorkPacket = { ...base };
  for (const [k, v] of Object.entries(edits)) {
    // An explicit '' / undefined clears that field; anything else sets it.
    if (v === undefined || v === '' || (Array.isArray(v) && v.length === 0)) {
      delete merged[k];
    } else {
      merged[k] = v;
    }
  }
  const keys = Object.keys(merged);
  // Empty packet → return "" (NOT undefined). In edit mode this is an intentional
  // clear (user emptied the sole field); toSnakeCase skips `undefined`, so an
  // undefined here would silently drop the write and the old value would stick
  // (Gate-2 MED). An empty string IS sent, and the backend's `is not None` guard
  // persists it; parseWorkPacket("") → null on next read (a clean empty packet).
  if (keys.length === 0) return '';
  return JSON.stringify(merged);
}
// ── Range + status filter options ───────────────────────────────────
// id: the option's value / test id (never shown); labelKey: the i18n key shown.
type RangeOpt = { id: string; labelKey: string; days: number | null };
const RANGES: RangeOpt[] = [
  { id: '7d', labelKey: 'ui.ToDoOverlay.range7d', days: 7 },
  { id: '30d', labelKey: 'ui.ToDoOverlay.range30d', days: TODO_DEFAULT_DAYS },
  { id: '90d', labelKey: 'ui.ToDoOverlay.range90d', days: 90 },
  { id: 'All', labelKey: 'common.label.all', days: null },
];
const DEFAULT_RANGE_IDX = 1; // 30d

// Status chips filter the TABLE only (not the charts/KPI, which follow the range).
type StatusFilter = 'All' | 'Open' | TodoStatusLabel;
const STATUS_FILTERS: StatusFilter[] = ['All', 'Open', 'To Confirm', 'In Progress', 'Completed', 'Cancelled'];
// 'Open' = what waits for the person (Pending + To Confirm). 'All' = everything.
// Display text for each filter / status value (the values themselves stay English ids).
const STATUS_LABEL_KEY: Record<StatusFilter, string> = {
  All: 'common.label.all',
  Open: 'ui.ToDoOverlay.statusOpen',
  Pending: 'ui.ToDoOverlay.statusPending',
  'In Progress': 'ui.ToDoOverlay.statusInProgress',
  'To Confirm': 'ui.ToDoOverlay.statusToConfirm',
  Completed: 'ui.ToDoOverlay.statusCompleted',
  Cancelled: 'ui.ToDoOverlay.statusCancelled',
};
const PRIORITY_LABEL_KEY: Record<Priority, string> = {
  high: 'ui.ToDoOverlay.priorityHigh',
  medium: 'ui.ToDoOverlay.priorityMedium',
  low: 'ui.ToDoOverlay.priorityLow',
  none: 'ui.ToDoOverlay.priorityNone',
};
function matchesStatusFilter(t: ToDo, f: StatusFilter): boolean {
  if (f === 'All') return true;
  const s = deriveStatus(t);
  if (f === 'Open') return s === 'Pending' || s === 'To Confirm';
  return s === f;
}

/**
 * Segmented control — the ONE filter primitive shared by BOTH the Range and Status
 * groups (Method B). A single filled slider is the selected state (bg-primary +
 * white); everything else is a transparent tab. Because both groups render through
 * this one component they can never drift into inconsistent selected styles. The
 * bordered container is the visible group boundary (Gestalt common-region), so the
 * label no longer has to carry the grouping.
 */
function Segmented<T extends string>({
  label, options, value, onChange, testid, optionTestid,
}: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
  testid?: string;
  optionTestid?: (v: T) => string;
}) {
  return (
    <div className="flex items-center gap-2">
      <span className="text-meta uppercase tracking-wider text-[var(--color-text-muted)] shrink-0">{label}</span>
      <div
        role="tablist"
        aria-label={label}
        data-testid={testid}
        className="flex items-center gap-0.5 rounded-md border border-[var(--color-border)] p-0.5"
      >
        {options.map((o) => {
          const active = o.value === value;
          return (
            <button
              key={o.value}
              role="tab"
              aria-selected={active}
              onClick={() => onChange(o.value)}
              data-testid={optionTestid?.(o.value)}
              style={active ? { background: 'color-mix(in srgb, var(--color-primary) 15%, transparent)' } : undefined}
              className={`h-6 px-2.5 rounded text-small transition-colors whitespace-nowrap ${
                active
                  ? 'text-[var(--color-primary)] font-semibold'
                  : 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)]'
              }`}
            >{o.label}</button>
          );
        })}
      </div>
    </div>
  );
}

/** Merge active-list + history rows: dedup by id, prefer the newer updatedAt on
 *  collision, drop soft-deleted rows (withdrawn = gone). */
function mergeRows(list: ToDo[], history: ToDo[]): ToDo[] {
  const byId = new Map<string, ToDo>();
  for (const t of [...list, ...history]) {
    if (t.status === 'deleted') continue;
    const prev = byId.get(t.id);
    if (!prev || (t.updatedAt ?? '') > (prev.updatedAt ?? '')) byId.set(t.id, t);
  }
  return [...byId.values()];
}

export function ToDoContent({ onDispatch, onDispatchToTab, close }: ToDoContentProps) {
  const { t } = useTranslation();
  const [rangeIdx, setRangeIdx] = useState(DEFAULT_RANGE_IDX);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('Open');
  const [sortKey, setSortKey] = useState<SortKey>('created');
  const [sortDir, setSortDir] = useState<SortDir>('desc');
  const [selected, setSelected] = useState<ToDo | null>(null);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<ToDo | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);
  const windowDays = RANGES[rangeIdx].days;
  const qc = useQueryClient();
  // Active + windowed terminal, through the shared overlay query (overlayQueries):
  // a reopen inside the freshness window, or after a nav hover prefetch, shows the
  // cached rows at once. history windowDays is a fetch-breadth hint; the authoritative
  // range filter is client-side on createdAt (below), so table/KPI/charts share one口径.
  const todoQ = overlayQuery.todo(windowDays);
  type TodoQueryData = Awaited<ReturnType<typeof todoQ.queryFn>>;
  const query = useQuery(todoQ);
  const rows = useMemo(() => (query.data ? mergeRows(query.data.list, query.data.history) : []), [query.data]);
  // A leg at the cap is truncated — surface it so the count is never silently wrong.
  const truncated = !!query.data
    && (query.data.list.length >= TODO_FETCH_CAP || query.data.history.length >= TODO_FETCH_CAP);
  // the toolbar hint shows any fetch; the rows stay on screen during a refresh
  const loading = query.isFetching;
  const loadErr = query.isError && !query.data ? classifyLoadError(query.error, 'ToDos') : null;
  const refresh = useCallback(() => invalidateOverlay(qc, 'todo'), [qc]);

  // One range-filtered set feeds charts + KPI (口径统一). The table additionally
  // applies the status chip + sort.
  const rangeRows = useMemo(() => filterByRange(rows, windowDays), [rows, windowDays]);
  const kpis = useMemo(() => computeKpis(rangeRows), [rangeRows]);
  const weekly = useMemo(() => weeklyBuckets(rangeRows), [rangeRows]);
  const sources = useMemo(() => sourceDist(rangeRows), [rangeRows]);
  const tableRows = useMemo(
    () => sortTodos(rangeRows.filter((t) => matchesStatusFilter(t, statusFilter)), sortKey, sortDir),
    [rangeRows, statusFilter, sortKey, sortDir],
  );

  const onSort = useCallback((key: SortKey) => {
    // Compute the next direction from current state, then set BOTH at top level.
    // (A nested setSortDir inside the setSortKey updater is an impure updater —
    // StrictMode double-invokes it → the toggle fires twice → net no-op. Gate-2 HIGH.)
    const nextDir: SortDir = sortKey === key ? (sortDir === 'asc' ? 'desc' : 'asc') : (key === 'created' ? 'desc' : 'asc');
    setSortKey(key);
    setSortDir(nextDir);
  }, [sortKey, sortDir]);

  const handleDispatch = useCallback((todo: ToDo) => {
    const landed = onDispatch(todo);
    if (landed) {
      requestAnimationFrame(() => requestAnimationFrame(() => close()));
    }
  }, [onDispatch, close]);

  const handleDispatchToTab = useMemo(() => (onDispatchToTab ? (todo: ToDo) => {
    if (onDispatchToTab(todo)) {
      requestAnimationFrame(() => requestAnimationFrame(() => close()));
    }
  } : undefined), [onDispatchToTab, close]);

  const handleWithdraw = useCallback(async (todo: ToDo) => {
    setActionErr(null);
    // optimistic removal, in the cache (every view of it updates)
    qc.setQueryData(todoQ.queryKey, (d: TodoQueryData | undefined) => d && ({
      list: d.list.filter((t) => t.id !== todo.id),
      history: d.history.filter((t) => t.id !== todo.id),
    }));
    if (selected?.id === todo.id) setSelected(null);
    try {
      await todosService.delete(todo.id);
    } catch {
      setActionErr(t('ui.ToDoOverlay.errWithdraw'));
      void refresh(); // restore truth on failure
    }
  }, [selected, refresh, qc, todoQ.queryKey, t]);

  const handleSaved = useCallback(() => {
    setCreating(false);
    setEditing(null);
    void refresh();
  }, [refresh]);

  // Manual status change from the detail drawer's dropdown. Routes each target ZONE
  // through its SANCTIONED endpoint — NOT a raw PUT of status. This preserves the
  // backend lifecycle invariants that a bare `update({status})` bypasses:
  //   • Completed → mark-handled  (transition_status, guards terminal re-entry)
  //   • Cancelled → mark-cancelled (same)
  //   • To Do (Pending) → retreat  (clears the dispatch snapshot ②→①)
  // 'In Progress' is intentionally NOT a manual target — it is entered by DISPATCH
  // (drag-to-chat, needs a tab), not a status flip. Terminal zones show no control
  // (see StatusSelect), so this only ever fires for legal forward transitions.
  //
  // Guard on the DERIVED zone (not raw status): a dispatched-but-pending todo derives
  // 'In Progress' while raw status is still 'pending' — comparing raw would fire a
  // spurious write. No rows[] optimistic patch (it made the row vanish under the
  // 'Open' filter mid-write); we refresh from server truth. Terminal transitions
  // close the drawer (matches Withdraw); retreat keeps it open and re-syncs `selected`.
  const handleSetZone = useCallback(async (todo: ToDo, target: TodoStatusLabel) => {
    if (deriveStatus(todo) === target) return;
    setActionErr(null);
    try {
      if (target === 'Completed') {
        await todosService.markHandled(todo.id);
        setSelected((cur) => (cur?.id === todo.id ? null : cur));
      } else if (target === 'Cancelled') {
        await todosService.markCancelled(todo.id);
        setSelected((cur) => (cur?.id === todo.id ? null : cur));
      } else if (target === 'Pending') {
        const updated = await todosService.retreat(todo.id);
        setSelected((cur) => (cur?.id === todo.id ? updated : cur));
      } else {
        return; // 'In Progress' is dispatch-only — not a manual target
      }
      void refresh();
    } catch {
      setActionErr(t('ui.ToDoOverlay.errChangeStatus'));
      void refresh();
    }
  }, [refresh, t]);

  // The person's Confirm / Reopen (To Confirm, or a closed ToDo): their own endpoints, the
  // drawer stays open on the ToDo as it now is.
  const handleReview = useCallback(async (todo: ToDo, action: 'confirm' | 'reopen') => {
    setActionErr(null);
    try {
      const updated = action === 'confirm'
        ? await todosService.confirm(todo.id)
        : await todosService.reopen(todo.id);
      setSelected((cur) => (cur?.id === todo.id ? updated : cur));
    } catch {
      setActionErr(t(action === 'confirm' ? 'ui.ToDoOverlay.errConfirm' : 'ui.ToDoOverlay.errReopen'));
    }
    void refresh();
  }, [refresh, t]);

  return (
    // @container: the KPI row, the charts and the table's columns follow the overlay's
    // own width (it sits beside the nav and an open Canvas), not the window's
    <div className="@container flex-1 min-h-0 flex flex-col relative" data-testid="todo-overlay">
      {/* FilterBar: range + status chips (left) · New ToDo (right) */}
      <WorkbenchToolbar
        gap={2}
        loading={loading}
        left={(
          // Method B: two matching segmented controls through the SAME <Segmented>
          // primitive (one selected-state rule → no style drift). A 1px vertical rule
          // + wide gap BETWEEN groups, tight gap WITHIN each — spacing hierarchy makes
          // "which group / which All" self-evident (Refactoring UI #9). Distinct
          // bordered containers + kept-visible labels → the two 'All's can't confuse.
          <div className="flex items-center gap-3 flex-wrap">
            <Segmented
              label={t('ui.ToDoOverlay.range')}
              testid="todo-range"
              options={RANGES.map((r) => ({ value: r.id, label: t(r.labelKey) }))}
              value={RANGES[rangeIdx].id}
              onChange={(v) => setRangeIdx(RANGES.findIndex((r) => r.id === v))}
              optionTestid={(v) => `todo-range-${v}`}
            />
            <span aria-hidden className="h-5 w-px bg-[var(--color-border)] shrink-0" />
            <Segmented
              label={t('common.label.status')}
              testid="todo-status-chips"
              options={STATUS_FILTERS.map((f) => ({ value: f, label: t(STATUS_LABEL_KEY[f]) }))}
              value={statusFilter}
              onChange={setStatusFilter}
              optionTestid={(v) => `todo-chip-${v.replace(/\s+/g, '-')}`}
            />
          </div>
        )}
        right={(
          <button
            onClick={() => { setSelected(null); setCreating(true); }}
            data-testid="todo-new-btn"
            className="btn-md btn-primary hover:opacity-90 transition-opacity shrink-0 shadow-sm"
          >
            <span className="material-symbols-outlined icon-sm">add</span>{t('ui.ToDoOverlay.newTodo')}
          </button>
        )}
      />

      {/* One scroll area from the guide to the last row (the table's header stays at its
          top): in a short window the KPIs and charts scroll away, where fixed above a
          scrolling table they left it room for a handful of rows. */}
      <div className="flex-1 min-h-0 overflow-y-auto flex flex-col" data-testid="todo-scroll">
      <GuideBanner />

      {/* KPI row */}
      <KpiRow kpis={kpis} rangeLabel={t(RANGES[rangeIdx].labelKey)} />

      {/* Analytics strip — always visible */}
      <AnalyticsStrip weekly={weekly} sources={sources} />

      {/* Truncation hint — never silently drop rows (meta-review scaling finding) */}
      {truncated && (
        <div
          data-testid="todo-truncated"
          className="shrink-0 mx-4 mt-2 text-meta text-[var(--color-text-faint)] flex items-center gap-1.5"
        >
          <span className="material-symbols-outlined icon-xs">info</span>
          {t('ui.ToDoOverlay.truncated', { cap: TODO_FETCH_CAP })}
        </div>
      )}

      {/* Fetch failure (distinct from empty) */}
      {loadErr && (
        <OverlayError
          compact
          className="mx-4 mt-2"
          testid="todo-load-error"
          retryTestid="todo-load-retry"
          message={loadErr}
          onRetry={() => void refresh()}
        />
      )}
      {actionErr && (
        <div
          data-testid="todo-action-error"
          className="mx-4 mt-2 flex items-center gap-2 rounded-md bg-[var(--color-status-error)]/10 px-3 py-2 text-small text-[var(--color-status-error)]"
        >
          <span className="material-symbols-outlined icon-sm">warning</span>
          <span className="flex-1">{actionErr}</span>
          <button onClick={() => setActionErr(null)} className="text-meta underline opacity-80 hover:opacity-100">{t('ui.ToDoOverlay.dismiss')}</button>
        </div>
      )}

      {/* The table */}
      <TodoTable
        rows={tableRows}
        sortKey={sortKey}
        sortDir={sortDir}
        onSort={onSort}
        onDispatch={handleDispatch}
        onDispatchToTab={handleDispatchToTab}
        onWithdraw={handleWithdraw}
        onSelect={setSelected}
      />
      </div>

      {selected && (
        <DetailDrawer
          todo={selected}
          onClose={() => setSelected(null)}
          onEdit={() => { setEditing(selected); setSelected(null); }}
          onDispatch={handleDispatch}
          onDispatchToTab={handleDispatchToTab}
          onWithdraw={(t) => { void handleWithdraw(t); }}
          onSetZone={(t, z) => { void handleSetZone(t, z); }}
          onReview={(t, a) => { void handleReview(t, a); }}
        />
      )}
      {creating && <TodoForm mode="create" onSaved={handleSaved} onCancel={() => setCreating(false)} />}
      {editing && <TodoForm mode="edit" initial={editing} onSaved={handleSaved} onCancel={() => setEditing(null)} />}
    </div>
  );
}

// ── KPI row ──────────────────────────────────────────────────────────

function KpiRow({ kpis, rangeLabel }: { kpis: ReturnType<typeof computeKpis>; rangeLabel: string }) {
  const { t } = useTranslation();
  const pct = Math.round(kpis.completionRate * 100);
  // The KPI row is the PRIMARY scannable layer — big numbers, the one thing that
  // stands out (Von Restorff). 'Open' is the actionable headline, emphasized; the
  // rest are context. Grid (not flex-gap) so it shares the analytics strip's
  // column rhythm below → no more misalignment (Gate-1 F4).
  return (
    <div className="shrink-0 grid grid-cols-2 @3xl:grid-cols-4 gap-3 px-4 py-3 border-b border-[var(--color-border)]" data-testid="todo-kpis">
      <Kpi label={t('ui.ToDoOverlay.statusOpen')} value={kpis.open} testid="kpi-open" icon="pending_actions" primary />
      <Kpi label={t('ui.ToDoOverlay.statusInProgress')} value={kpis.inProgress} testid="kpi-inprogress" icon="autorenew" />
      <Kpi label={t('ui.ToDoOverlay.kpiCompletedRange', { range: rangeLabel })} value={kpis.completed} testid="kpi-completed" icon="task_alt" />
      <Kpi label={t('ui.ToDoOverlay.kpiCompletion')} value={`${pct}%`} testid="kpi-rate" icon="donut_large" />
    </div>
  );
}

function Kpi({ label, value, testid, primary }: { label: string; value: number | string; testid: string; icon?: string; primary?: boolean }) {
  // One stat look across the nav overlays (components/overlay Stat); the actionable
  // headline (Open) is the one value in the primary colour.
  return <Stat label={label} value={value} testid={testid} tone={primary ? 'primary' : undefined} />;
}

// ── Analytics strip (always visible) ─────────────────────────────────

function AnalyticsStrip({ weekly, sources }: {
  weekly: ReturnType<typeof weeklyBuckets>;
  sources: ReturnType<typeof sourceDist>;
}) {
  const { t } = useTranslation();
  // Secondary layer: same px-4 + 2-col grid as KpiRow (shared rhythm → aligned,
  // not offset). Headers are deliberately muted/smaller than the KPI numbers so
  // this reads as supporting context, not a competing headline (Von Restorff:
  // only ONE thing dominant — the KPIs above).
  return (
    <div className="shrink-0 grid grid-cols-1 @3xl:grid-cols-2 gap-3 px-4 py-3 border-b border-[var(--color-border)]" data-testid="todo-analytics">
      {/* Each chart lives in a matching card (same border/radius/bg as the KPI cards
          above) so the whole surface reads as one system, not stacked ad-hoc rows. */}
      <div className="flex flex-col gap-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] px-3 py-2.5" data-testid="todo-weekly">
        <div className="flex items-center justify-between">
          <SectionLabel>{t('ui.ToDoOverlay.weeklyActivity')}</SectionLabel>
          {/* Legend — was missing entirely; gray vs accent bars were unlabeled. */}
          <div className="flex items-center gap-2.5 text-meta text-[var(--color-text-muted)]">
            <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-sm bg-[var(--color-text-faint)]/40" />{t('ui.ToDoOverlay.created')}</span>
            <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-sm bg-primary" />{t('ui.ToDoOverlay.completed')}</span>
          </div>
        </div>
        <WeeklyBars data={weekly} />
      </div>
      <div className="flex flex-col gap-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] px-3 py-2.5" data-testid="todo-sources">
        <SectionLabel>{t('ui.ToDoOverlay.sourceDistribution')}</SectionLabel>
        <SourceBars data={sources} />
      </div>
    </div>
  );
}

function WeeklyBars({ data }: { data: ReturnType<typeof weeklyBuckets> }) {
  const { t } = useTranslation();
  if (data.length === 0) return <div className="text-meta text-[var(--color-text-faint)] py-4 text-center">{t('ui.ToDoOverlay.noActivity')}</div>;
  const max = Math.max(1, ...data.map((d) => Math.max(d.created, d.completed)));
  return (
    // the columns stretch to the row's 64 px (no items-end here): the bars' percentage
    // heights resolve against that, where an end-aligned column had no height to give
    <div className="flex gap-1.5 h-16" data-testid="todo-weekly-bars">
      {data.slice(-10).map((d) => (
        <div key={d.week} className="flex-1 flex flex-col justify-end group" title={t('ui.ToDoOverlay.weekTooltip', { week: d.week, created: d.created, completed: d.completed })}>
          <div className="flex items-end gap-0.5 h-full">
            <div className="flex-1 bg-[var(--color-text-faint)]/40 rounded-sm self-end transition-opacity group-hover:opacity-80" style={{ height: `${(d.created / max) * 100}%` }} />
            <div className="flex-1 bg-primary rounded-sm self-end transition-opacity group-hover:opacity-80" style={{ height: `${(d.completed / max) * 100}%` }} />
          </div>
        </div>
      ))}
    </div>
  );
}

function SourceBars({ data }: { data: ReturnType<typeof sourceDist> }) {
  const { t } = useTranslation();
  if (data.length === 0) return <div className="text-meta text-[var(--color-text-faint)] py-2">{t('ui.ToDoOverlay.noData')}</div>;
  const total = Math.max(1, data.reduce((s, d) => s + d.count, 0));
  return (
    // one grid: the label column is as wide as the longest source name, so names are read
    // whole and every bar starts on the same line
    <div className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1 text-meta">
      {data.map((d) => (
        <div key={d.source} className="contents" title={`${sourceLabel(t, d.source)}: ${d.count}`}>
          <span className="max-w-[10rem] text-[var(--color-text-muted)] truncate">{sourceLabel(t, d.source)}</span>
          <div className="h-2.5 rounded-sm bg-[var(--color-bg)] overflow-hidden">
            <div className="h-full bg-primary/70 rounded-sm" style={{ width: `${(d.count / total) * 100}%` }} />
          </div>
          <span className="text-right text-[var(--color-text-faint)] tabular-nums">{d.count}</span>
        </div>
      ))}
    </div>
  );
}

// ── The sortable table ───────────────────────────────────────────────

/** The table's columns. `fit` hides a column below an overlay width (a container query on
 *  the overlay root), least needed first, so the title keeps the room: Updated, then
 *  Completed, then Source. Completed is shown at all only when a listed ToDo has a date
 *  in it (under Open every cell would be a dash). */
const COLUMNS: { key: SortKey; labelKey: string; fit?: string }[] = [
  { key: 'priority', labelKey: 'ui.ToDoOverlay.priority' },
  { key: 'title', labelKey: 'ui.ToDoOverlay.title' },
  { key: 'source', labelKey: 'ui.ToDoOverlay.source', fit: 'hidden @3xl:table-cell' },
  { key: 'status', labelKey: 'common.label.status' },
  { key: 'created', labelKey: 'ui.ToDoOverlay.created' },
  { key: 'updated', labelKey: 'common.label.updated', fit: 'hidden @5xl:table-cell' },
  { key: 'completed', labelKey: 'ui.ToDoOverlay.completed', fit: 'hidden @4xl:table-cell' },
];

const fitOf = (key: SortKey) => COLUMNS.find((c) => c.key === key)?.fit ?? '';

const PRIORITY_TONE: Record<Priority, Tone> = {
  high: 'error', medium: 'warning', low: 'primary', none: 'neutral',
};
const PRIORITY_COLOR: Record<Priority, string> = {
  high: 'var(--color-status-error)', medium: 'var(--color-status-warning)', low: 'var(--color-primary)', none: 'transparent',
};

function TodoTable({ rows, sortKey, sortDir, onSort, onDispatch, onDispatchToTab, onWithdraw, onSelect }: {
  rows: ToDo[];
  sortKey: SortKey;
  sortDir: SortDir;
  onSort: (k: SortKey) => void;
  onDispatch: (t: ToDo) => void;
  onDispatchToTab?: (t: ToDo) => void;
  onWithdraw: (t: ToDo) => void;
  onSelect: (t: ToDo) => void;
}) {
  const { t } = useTranslation();
  const withCompleted = rows.some((r) => !!r.completedAt);
  const columns = COLUMNS.filter((c) => c.key !== 'completed' || withCompleted);
  return (
    <div className="flex-1" data-testid="todo-table">
      {rows.length === 0 ? (
        <EmptyTodoHint />
      ) : (
        <table className="w-full text-small">
          <thead className="sticky top-0 bg-[var(--color-card)] z-[1]">
            <tr className="border-b border-[var(--color-border)]">
              {columns.map((c) => {
                const active = sortKey === c.key;
                return (
                  <th
                    key={c.key}
                    onClick={() => onSort(c.key)}
                    data-testid={`todo-th-${c.key}`}
                    aria-sort={active ? (sortDir === 'asc' ? 'ascending' : 'descending') : undefined}
                    className={`${tableHeadClass} ${c.fit ?? ''} px-3 py-2 cursor-pointer select-none whitespace-nowrap hover:text-[var(--color-text)]`}
                  >
                    {t(c.labelKey)}
                    <span className="ml-1 text-meta">{active ? (sortDir === 'asc' ? '▲' : '▼') : ''}</span>
                  </th>
                );
              })}
              {/* the row's actions float over its end on hover: no column of their own */}
              <th className="w-0 p-0" aria-label={t('common.label.actions')} />
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <TodoRow key={row.id} todo={row} withCompleted={withCompleted} onDispatch={onDispatch} onDispatchToTab={onDispatchToTab} onWithdraw={onWithdraw} onSelect={onSelect} />
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function TodoRow({ todo, withCompleted, onDispatch, onDispatchToTab, onWithdraw, onSelect }: {
  todo: ToDo; withCompleted: boolean; onDispatch: (t: ToDo) => void; onDispatchToTab?: (t: ToDo) => void;
  onWithdraw: (t: ToDo) => void; onSelect: (t: ToDo) => void;
}) {
  const { t } = useTranslation();
  const status = deriveStatus(todo);
  const settled = isSettled(status);
  return (
    <tr
      className="group border-b border-[var(--color-border)]/60 text-[var(--color-text)] hover:bg-[var(--color-hover)] cursor-pointer transition-colors"
      data-testid="todo-row"
      onClick={() => onSelect(todo)}
    >
      {/* Priority — colored dot + label; the dot doubles as a left status accent. */}
      <td className="px-3 py-2.5">
        <Badge tone={PRIORITY_TONE[todo.priority]}><span className="capitalize">{todo.priority === 'none' ? '—' : t(PRIORITY_LABEL_KEY[todo.priority])}</span></Badge>
      </td>
      {/* w-full + max-w-0: the title takes whatever the other columns leave and
          truncates there, at any overlay width */}
      <td className="px-3 py-2.5 w-full max-w-0">
        <span className="block truncate text-[var(--color-text)]" title={todo.title}>{todo.title}</span>
      </td>
      <td className={`${fitOf('source')} px-3 py-2.5 tabular-nums text-meta text-[var(--color-text-muted)] whitespace-nowrap`}>{sourceLabel(t, todo.sourceType)}</td>
      <td className="px-3 py-2.5 whitespace-nowrap"><StatusBadge status={status} /></td>
      <td className="px-3 py-2.5 tabular-nums text-meta text-[var(--color-text-faint)] whitespace-nowrap">{fmtTs(todo.createdAt)}</td>
      <td className={`${fitOf('updated')} px-3 py-2.5 tabular-nums text-meta text-[var(--color-text-faint)] whitespace-nowrap`}>{fmtTs(todo.updatedAt)}</td>
      {withCompleted && (
        <td className={`${fitOf('completed')} px-3 py-2.5 tabular-nums text-meta text-[var(--color-text-faint)] whitespace-nowrap`}>{fmtTs(todo.completedAt)}</td>
      )}
      {/* Actions must not open the drawer. They float over the row's end on hover or
          keyboard focus (the dates under them stay one click away in the drawer), so
          they take no column and can never push the table past the overlay. */}
      <td className="relative w-0 p-0" onClick={(e) => e.stopPropagation()}>
        <div className="absolute right-2 top-1/2 -translate-y-1/2 flex items-center gap-1 whitespace-nowrap rounded-md bg-[var(--color-card)] px-1 py-0.5 shadow-sm ring-1 ring-[var(--color-border)] opacity-0 pointer-events-none group-hover:opacity-100 group-hover:pointer-events-auto focus-within:opacity-100 focus-within:pointer-events-auto transition-opacity"
          data-testid="todo-row-actions">
          {!settled && (
            <RowBtn onClick={() => onDispatch(todo)} icon="play_arrow" label={t('ui.ToDoOverlay.dispatch')} primary labelFit="@max-3xl:sr-only" testid="todo-action-dispatch" />
          )}
          {onDispatchToTab && canDoInTab(todo) && (
            <RowBtn onClick={() => onDispatchToTab(todo)} icon="chat" label={t('ui.ToDoOverlay.dispatchToTab')} quiet labelFit="@max-5xl:sr-only" testid="todo-action-dispatch-tab" />
          )}
          <RowBtn onClick={() => onWithdraw(todo)} icon="delete" label={t('ui.ToDoOverlay.withdraw')} labelFit="@max-5xl:sr-only" testid="todo-action-withdraw" />
        </div>
      </td>
    </tr>
  );
}

/** Status badge — colored dot + label so status is legible at a glance and color is
 *  never the SOLE signal (accessibility). Shared by the table AND the detail header. */
function StatusBadge({ status }: { status: TodoStatusLabel }) {
  const { t } = useTranslation();
  return <Badge tone={STATUS_TONE[status]}>{t(STATUS_LABEL_KEY[status])}</Badge>;
}

const STATUS_TONE: Record<TodoStatusLabel, Tone> = {
  Pending: 'neutral', 'In Progress': 'warning', 'To Confirm': 'primary', Completed: 'success', Cancelled: 'error',
};

/** Status control for the detail drawer — a StatusBadge that becomes a dropdown when
 *  (and only when) legal manual transitions exist. Covers the case the auto-hook
 *  can't: a manual todo with no bound session / no linked files never auto-completes,
 *  so a human close needs a direct control.
 *
 *  Operates in the derived-ZONE domain (the label the user sees), and offers ONLY
 *  targets that map to a SANCTIONED backend endpoint from the current zone:
 *    • To Do / In Progress → Completed | Cancelled  (mark-handled / mark-cancelled)
 *    • In Progress → (also) To Do                    (retreat — clears dispatch)
 *  To Confirm and the terminal zones (Completed, Cancelled) expose NO dropdown: the
 *  drawer's own Confirm / Reopen buttons decide them (POST /confirm, /reopen), and the
 *  rest render as a plain read-only badge. This is deliberate: `transition_status` refuses terminal→X on the
 *  backend, so a dropdown there would be a dead control that silently no-ops (the exact
 *  reviewed-todo failure the adversarial review caught). 'In Progress' is never a
 *  manual TARGET — it is reached by Dispatch (drag-to-chat), not a status flip. */
const ZONE_TARGETS: Record<TodoStatusLabel, TodoStatusLabel[]> = {
  Pending: ['Completed', 'Cancelled'],
  'In Progress': ['Completed', 'Cancelled', 'Pending'],
  'To Confirm': [],
  Completed: [],
  Cancelled: [],
};
function StatusSelect({ todo, onSetZone }: {
  todo: ToDo;
  onSetZone: (t: ToDo, target: TodoStatusLabel) => void;
}) {
  const { t } = useTranslation();
  const status = deriveStatus(todo);
  const targets = ZONE_TARGETS[status];
  // Terminal (or no legal move) → read-only badge, no dropdown affordance.
  if (targets.length === 0) {
    return <span data-testid="todo-status-readonly"><StatusBadge status={status} /></span>;
  }
  return (
    <span className="relative inline-flex items-center" data-testid="todo-status-select">
      <StatusBadge status={status} />
      <span className="material-symbols-outlined icon-xs text-[var(--color-text-muted)] -ml-0.5 pointer-events-none">arrow_drop_down</span>
      {/* Native <select> overlaid transparently → real keyboard/a11y + zero-dep menu.
          value pinned to the current zone; options are current + legal targets. The
          onChange only fires onSetZone for a DIFFERENT target (handler also guards). */}
      <select
        aria-label={t('ui.ToDoOverlay.changeStatus')}
        data-testid="todo-status-select-input"
        value={status}
        onChange={(e) => onSetZone(todo, e.target.value as TodoStatusLabel)}
        onClick={(e) => e.stopPropagation()}
        className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
      >
        <option value={status}>{t(STATUS_LABEL_KEY[status])}</option>
        {targets.map((z) => (
          <option key={z} value={z}>{t(STATUS_LABEL_KEY[z])}</option>
        ))}
      </select>
    </span>
  );
}

/** A row action. `labelFit`: below that overlay width the label folds to the icon (it
 *  stays the accessible name and the tooltip). */
function RowBtn({ onClick, icon, label, primary, quiet, labelFit, testid }: { onClick: () => void; icon: string; label: string; primary?: boolean; quiet?: boolean; labelFit?: string; testid: string }) {
  return (
    <button
      onClick={onClick}
      title={label}
      data-testid={testid}
      className={`btn-sm ${primary ? 'btn-soft' : quiet ? 'btn-ghost' : 'btn-ghost hover:!text-[var(--color-status-error)]'}`}
    >
      <span className="material-symbols-outlined icon-xs" aria-hidden>{icon}</span><span className={labelFit}>{label}</span>
    </button>
  );
}

/** Empty-table hint — the full how-to lives in the persistent GuideBanner. */
function EmptyTodoHint() {
  return (
    <div className="text-small text-[var(--color-text-faint)] leading-relaxed px-4 py-10 text-center" data-testid="todo-empty-hint">
      <Trans i18nKey="ui.ToDoOverlay.emptyHint" components={{ act: <span className="text-primary " /> }} />
    </div>
  );
}

/**
 * Persistent user-guide banner — leads with the AI-native path: chat handles
 * add / bulk-import / update / report; manual "+ New ToDo" is the fallback.
 */
function GuideBanner() {
  return (
    <div className="shrink-0 mx-4 mt-3" data-testid="todo-guide-banner">
      <Hint>
        <Trans
          i18nKey="ui.ToDoOverlay.guide"
          components={{ em: <span className="text-[var(--color-text)]" />, act: <span className="text-[var(--color-primary)]" /> }}
        />
      </Hint>
    </div>
  );
}

// ── Detail drawer ───────────────────────────────────────────────────

function DetailDrawer({ todo, onClose, onEdit, onDispatch, onDispatchToTab, onWithdraw, onSetZone, onReview }: {
  todo: ToDo;
  onClose: () => void;
  onEdit: () => void;
  onDispatch: (t: ToDo) => void;
  onDispatchToTab?: (t: ToDo) => void;
  onWithdraw: (t: ToDo) => void;
  onSetZone: (t: ToDo, target: TodoStatusLabel) => void;
  onReview: (t: ToDo, action: 'confirm' | 'reopen') => void;
}) {
  const { t } = useTranslation();
  const wp = parseWorkPacket(todo.linkedContext);
  const priColor = PRIORITY_COLOR[todo.priority] === 'transparent' ? 'var(--color-text-faint)' : PRIORITY_COLOR[todo.priority];
  const status = deriveStatus(todo);
  const terminal = status === 'Completed' || status === 'Cancelled';
  const toConfirm = status === 'To Confirm';
  // Attachments are fetched lazily when the drawer opens (metadata only).
  const [attachments, setAttachments] = useState<ToDoAttachment[]>([]);
  useEffect(() => {
    let alive = true;
    void todosService.listAttachments(todo.id).then((a) => { if (alive) setAttachments(a); }).catch(() => {});
    return () => { alive = false; };
  }, [todo.id]);
  return (
    <OverlayDrawer widthPx={440} maxWidthPct={70} z={10} testid="todo-detail-drawer">
      {/* Header: title is the headline; status is a first-class COLORED badge (was
          buried in a gray "·"-joined line). Priority pill replaces the redundant
          lowercase text; source stays quiet. Hierarchy: title → status → meta. */}
      <div className="px-4 py-3 border-b border-[var(--color-border)] shrink-0">
        <div className="flex items-start gap-2.5">
          <span className="mt-0.5 w-1 h-5 rounded-full shrink-0" style={{ background: priColor }} />
          <div className="flex-1 min-w-0 text-heading font-semibold text-[var(--color-text)] leading-snug break-words">{todo.title}</div>
          <button onClick={onEdit} data-testid="todo-drawer-edit" title={t('common.button.edit')} className="text-[var(--color-text-muted)] hover:text-primary shrink-0">
            <span className="material-symbols-outlined icon-md">edit</span>
          </button>
          <button onClick={onClose} data-testid="todo-drawer-close" title={t('common.button.close')} className="text-[var(--color-text-muted)] hover:text-[var(--color-text)] shrink-0">
            <span className="material-symbols-outlined icon-md">close</span>
          </button>
        </div>
        <div className="mt-2 flex items-center gap-2 flex-wrap pl-3.5">
          <StatusSelect todo={todo} onSetZone={onSetZone} />
          <PriorityPill priority={todo.priority} />
          <span className="text-meta tabular-nums text-[var(--color-text-faint)]">{sourceLabel(t, todo.sourceType)}</span>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-3.5 flex flex-col gap-4 text-small">
        {/* The one decision a ToDo waiting for the person asks of them comes first. */}
        {toConfirm && (
          <div className="rounded-lg border border-primary/25 bg-primary/[0.06] px-3 py-2.5" data-testid="todo-drawer-toconfirm">
            <div className="text-meta uppercase tracking-wider text-primary">{t('ui.ToDoOverlay.toConfirmTitle')}</div>
            <p className="mt-1 text-small text-[var(--color-text)] leading-relaxed">{t('ui.ToDoOverlay.toConfirmNote')}</p>
          </div>
        )}
        {terminal && todo.closedBy && (
          <Section label={t(todo.closedBy.then === 'expire' ? 'ui.ToDoOverlay.expiredTitle' : 'ui.ToDoOverlay.closedByTitle')}>
            <p className="text-[var(--color-text)] break-words" data-testid="todo-drawer-closedby">
              {factText(t, todo.closedBy.condition, todo.closedBy.observed)}
            </p>
            {todo.closedBy.checkedAt && (
              <p className="text-meta tabular-nums text-[var(--color-text-faint)]">{t('ui.ToDoOverlay.checkedAt', { when: fmtTs(todo.closedBy.checkedAt) })}</p>
            )}
          </Section>
        )}
        {terminal && todo.closedByJudge && (
          <Section label={t('ui.ToDoOverlay.closedByJudgeTitle')}>
            <p className="text-[var(--color-text)] break-words" data-testid="todo-drawer-closedbyjudge">
              {t('ui.ToDoOverlay.closedByJudgeNote')}
            </p>
            <ul className="flex flex-col gap-0.5 font-mono text-meta text-[var(--color-text-muted)]">
              {todo.closedByJudge.evidence.map((e) => <li key={e} className="break-all">{e}</li>)}
            </ul>
            {todo.closedByJudge.at && (
              <p className="text-meta tabular-nums text-[var(--color-text-faint)]">{t('ui.ToDoOverlay.checkedAt', { when: fmtTs(todo.closedByJudge.at) })}</p>
            )}
          </Section>
        )}
        {!terminal && todo.doneWhen && (
          <Section label={t('ui.ToDoOverlay.waitsTitle')}>
            <p className="text-[var(--color-text)] break-words" data-testid="todo-drawer-doneWhen">{waitsText(t, todo.doneWhen)}</p>
            {todo.sourceType === 'manual' && (
              <p className="text-meta text-[var(--color-text-faint)]">{t('ui.ToDoOverlay.waitsPersonNote')}</p>
            )}
          </Section>
        )}
        {/* Next step — THE thing you open a todo to see; promoted to a highlighted
            callout above the fold, not a gray peer of Timeline. */}
        {wp?.next_step && (
          <div className="rounded-lg border border-primary/25 bg-primary/[0.06] px-3 py-2.5" data-testid="todo-drawer-nextstep">
            <div className="flex items-center gap-1.5 text-meta uppercase tracking-wider text-primary">
              <span className="material-symbols-outlined icon-xs">arrow_forward</span>{t('ui.ToDoOverlay.nextStep')}
            </div>
            <p className="mt-1 text-small text-[var(--color-text)] leading-relaxed break-words">{wp.next_step}</p>
          </div>
        )}

        {todo.description && (
          <Section label={t('common.label.description')}>
            <p className="text-[var(--color-text)] leading-relaxed whitespace-pre-wrap break-words">{todo.description}</p>
          </Section>
        )}

        <Section label={t('ui.ToDoOverlay.timeline')}>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 tabular-nums text-meta">
            <TsRow label={t('ui.ToDoOverlay.created')} iso={todo.createdAt} />
            <TsRow label={t('ui.ToDoOverlay.dispatched')} iso={todo.dispatchedAt} />
            <TsRow label={t('ui.ToDoOverlay.completed')} iso={todo.completedAt} />
            <TsRow label={t('ui.ToDoOverlay.reviewed')} iso={todo.reviewedAt} />
          </dl>
          {todo.dispatchedTabLabel && (
            <div className="mt-1 text-meta tabular-nums text-[var(--color-text-muted)]">→ {todo.dispatchedTabLabel}</div>
          )}
        </Section>

        {wp ? (
          <>
            {/* next_step rendered as the callout above — not repeated here. */}
            {wp.acceptance && <Section label={t('ui.ToDoOverlay.doneWhen')}><p className="text-[var(--color-text)] break-words">{wp.acceptance}</p></Section>}
            <MaterialList label={t('ui.ToDoOverlay.files')} items={wp.files} mono />
            <MaterialList label={t('ui.ToDoOverlay.designDocs')} items={wp.design_docs} mono />
            <MaterialList label={t('ui.ToDoOverlay.commits')} items={wp.commits} mono />
            <MaterialList label={t('ui.ToDoOverlay.sessions')} items={wp.sessions} mono />
            <MaterialList label={t('ui.ToDoOverlay.memoryRefs')} items={wp.memory_refs} mono />
            <MaterialList label={t('ui.ToDoOverlay.blockers')} items={wp.blockers} />
            {wp.notes && <Section label={t('ui.ToDoOverlay.notes')}><p className="text-[var(--color-text-muted)] break-words whitespace-pre-wrap">{wp.notes}</p></Section>}
          </>
        ) : (
          <div className="text-meta text-[var(--color-text-faint)] italic">{t('ui.ToDoOverlay.noWorkPacket')}</div>
        )}

        {attachments.length > 0 && (
          <Section label={t('ui.ToDoOverlay.attachmentsCount', { n: attachments.length })}>
            <ul className="flex flex-col gap-1">
              {attachments.map((a) => (
                <li key={a.id} data-testid="todo-detail-attachment">
                  <button
                    type="button"
                    onClick={() => openAttachment(a.relPath)}
                    title={t('ui.ToDoOverlay.openFile', { name: a.filename })}
                    data-testid="todo-detail-attachment-open"
                    className="w-full flex items-center gap-2 text-meta text-[var(--color-text)] hover:text-primary hover:bg-[var(--color-hover)] rounded px-1 py-0.5 -mx-1 transition-colors text-left"
                  >
                    <span className="material-symbols-outlined icon-xs text-[var(--color-text-muted)]">attach_file</span>
                    <span className="flex-1 truncate">{a.filename}</span>
                    <span className=" text-meta text-[var(--color-text-faint)] tabular-nums">{fmtBytes(a.size)}</span>
                    <span className="material-symbols-outlined icon-xs text-[var(--color-text-faint)]">open_in_new</span>
                  </button>
                </li>
              ))}
            </ul>
          </Section>
        )}
      </div>

      {/* Footer action bar — the drawer's primary CTA. Opening a todo then having to
          close + hunt for the row's Dispatch button was the real gap; Dispatch is now
          the emphasized action right here, Withdraw the quiet destructive secondary. */}
      <div className="flex items-center gap-2 px-4 py-3 border-t border-[var(--color-border)] shrink-0">
        {toConfirm ? (
          <>
            <button
              onClick={() => onReview(todo, 'confirm')}
              data-testid="todo-drawer-confirm"
              className="btn-md btn-primary flex-1 hover:opacity-90 transition-opacity shadow-sm"
            >
              <span className="material-symbols-outlined icon-sm">task_alt</span>{t('ui.ToDoOverlay.confirm')}
            </button>
            <button
              onClick={() => onReview(todo, 'reopen')}
              data-testid="todo-drawer-reopen"
              title={t('ui.ToDoOverlay.reopenHint')}
              className="btn-md btn-soft"
            >
              <span className="material-symbols-outlined icon-sm">undo</span>{t('ui.ToDoOverlay.reopen')}
            </button>
          </>
        ) : !terminal ? (
          <button
            onClick={() => onDispatch(todo)}
            data-testid="todo-drawer-dispatch"
            className="btn-md btn-primary flex-1 hover:opacity-90 transition-opacity shadow-sm"
          >
            <span className="material-symbols-outlined icon-sm">play_arrow</span>{t('ui.ToDoOverlay.dispatchToChat')}
          </button>
        ) : (
          <>
            <span className="flex-1 text-meta text-[var(--color-text-faint)]">{t('ui.ToDoOverlay.terminalNote', { status: t(STATUS_LABEL_KEY[status]).toLowerCase() })}</span>
            <button
              onClick={() => onReview(todo, 'reopen')}
              data-testid="todo-drawer-reopen"
              title={t('ui.ToDoOverlay.reopenHint')}
              className="btn-md btn-soft"
            >
              <span className="material-symbols-outlined icon-sm">undo</span>{t('ui.ToDoOverlay.reopen')}
            </button>
          </>
        )}
        {onDispatchToTab && canDoInTab(todo) && (
          <button
            onClick={() => onDispatchToTab(todo)}
            data-testid="todo-drawer-dispatch-tab"
            title={t('ui.ToDoOverlay.dispatchToTabHint')}
            className="btn-md btn-soft"
          >
            <span className="material-symbols-outlined icon-sm">chat</span>{t('ui.ToDoOverlay.dispatchToTab')}
          </button>
        )}
        <button
          onClick={() => onWithdraw(todo)}
          data-testid="todo-drawer-withdraw"
          title={t('ui.ToDoOverlay.withdraw')}
          className="btn-md btn-ghost hover:!text-[var(--color-status-error)]"
        >
          <span className="material-symbols-outlined icon-sm">delete</span>{t('ui.ToDoOverlay.withdraw')}
        </button>
      </div>
    </OverlayDrawer>
  );
}

type TFn = (key: string, opts?: Record<string, unknown>) => string;

/** The fact a closed ToDo was closed on, in one sentence. */
function factText(t: TFn, c: ToDoCondition, observed: string): string {
  if (c.kind === 'date') return t('ui.ToDoOverlay.factDate', { at: c.at ?? '' });
  if (c.kind === 'swarm_out_run') return t('ui.ToDoOverlay.factRun', { ref: c.ref ?? '', observed });
  return t('ui.ToDoOverlay.factOther', { kind: c.kind, ref: c.ref ?? '', observed });
}

/** What an open ToDo waits for, in one sentence. */
function waitsText(t: TFn, c: ToDoCondition): string {
  if (c.kind === 'date') return t('ui.ToDoOverlay.waitsDateExpire', { at: c.at ?? '' });
  const states = (c.states ?? []).join(' / ');
  if (c.kind === 'swarm_out_run') return t('ui.ToDoOverlay.waitsRun', { ref: c.ref ?? '', states });
  return t('ui.ToDoOverlay.waitsOther', { kind: c.kind, ref: c.ref ?? '', states });
}

/** Small colored priority pill for the detail header (replaces redundant text). */
function PriorityPill({ priority }: { priority: Priority }) {
  const { t } = useTranslation();
  if (priority === 'none') return null;
  return <Badge tone={PRIORITY_TONE[priority]}><span className="capitalize">{t(PRIORITY_LABEL_KEY[priority])}</span></Badge>;
}

/** Human-readable byte size. */
function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

/** Open a ToDo attachment in the in-app FileViewer/Canvas. The attachment's
 *  relPath is workspace-relative, so we reuse the SAME `swarm:open-file` event
 *  that explorer/chat file-clicks use (handled by ChatPage's useCanvasHost →
 *  FileViewer, which renders images/PDF/text). This is the sanctioned open path:
 *  a raw `window.open` is silently ignored by the Tauri v2 webview (see
 *  utils/openExternal.ts), so we do NOT use it. No new backend endpoint — the
 *  FileViewer streams from the existing GET /api/workspace/file/raw. */
function openAttachment(relPath: string): void {
  document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path: relPath } }));
}

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <div className="text-meta uppercase tracking-wider text-[var(--color-text-faint)]">{label}</div>
      {children}
    </div>
  );
}

function TsRow({ label, iso }: { label: string; iso: string | null }) {
  return (
    <>
      <dt className="text-[var(--color-text-faint)]">{label}</dt>
      <dd className={iso ? 'text-[var(--color-text)]' : 'text-[var(--color-text-faint)]'}>{fmtTs(iso)}</dd>
    </>
  );
}

function MaterialList({ label, items, mono }: { label: string; items?: string[]; mono?: boolean }) {
  if (!items || items.length === 0) return null;
  return (
    <Section label={label}>
      <ul className="flex flex-col gap-0.5">
        {items.map((it, i) => (
          <li key={i} className={`text-[var(--color-text)] break-all ${mono ? 'font-mono text-meta' : ''}`}>{it}</li>
        ))}
      </ul>
    </Section>
  );
}

// ── Unified ToDo form (create + edit) ───────────────────────────────
// One component for BOTH "+ New ToDo" and "Edit" (Detail's pencil). The layout
// is shared so editing a todo reuses the create surface (issue 5). The critical
// safety property (Gate-1 F6): in EDIT mode, save READ-MERGES the existing work
// packet — it only overwrites next_step (the one packet field the form exposes)
// and preserves every other dispatch key (files/commits/design_docs/sessions/
// memory_refs/blockers/acceptance/notes) so a system/dispatched todo never loses
// its context on edit. Attachments are a full-stack feature: uploaded to disk via
// the backend endpoint, listed/removed live. In CREATE mode the todo doesn't
// exist yet, so attachments upload right after create (staged, then flushed).

interface StagedFile { key: string; file: File }

function TodoForm({ mode, initial, onSaved, onCancel }: {
  mode: 'create' | 'edit';
  initial?: ToDo;
  onSaved: () => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const initialWp = useMemo(() => parseWorkPacket(initial?.linkedContext ?? null), [initial]);
  const [title, setTitle] = useState(initial?.title ?? '');
  // a new ToDo has no priority until the person picks one (the backend refuses none);
  // an older ToDo saved with none keeps it until they pick one
  const [priority, setPriority] = useState<Priority | null>(initial?.priority ?? null);
  const [description, setDescription] = useState(initial?.description ?? '');
  const [nextStep, setNextStep] = useState((initialWp?.next_step as string) ?? '');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // Existing (already-uploaded) attachments — edit mode only.
  const [attachments, setAttachments] = useState<ToDoAttachment[]>([]);
  // Staged files in create mode (no todo id yet) — uploaded after create.
  const [staged, setStaged] = useState<StagedFile[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const isEdit = mode === 'edit';

  useEffect(() => {
    if (isEdit && initial) {
      let alive = true;
      void todosService.listAttachments(initial.id).then((a) => { if (alive) setAttachments(a); }).catch(() => {});
      return () => { alive = false; };
    }
  }, [isEdit, initial]);

  const onPickFiles = useCallback(async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setErr(null);
    if (isEdit && initial) {
      // Upload immediately against the existing todo.
      setBusy(true);
      try {
        for (const f of Array.from(files)) {
          const row = await todosService.uploadAttachment(initial.id, f);
          setAttachments((prev) => [row, ...prev]);
        }
      } catch {
        setErr(t('ui.ToDoOverlay.errUpload'));
      } finally {
        setBusy(false);
      }
    } else {
      // Create mode: stage for upload-after-create.
      const add = Array.from(files).map((file, i) => ({ key: `${file.name}-${file.size}-${i}-${staged.length}`, file }));
      setStaged((prev) => [...prev, ...add]);
    }
    if (fileInputRef.current) fileInputRef.current.value = '';
  }, [isEdit, initial, staged.length, t]);

  const removeExisting = useCallback(async (att: ToDoAttachment) => {
    if (!initial) return;
    setAttachments((prev) => prev.filter((a) => a.id !== att.id)); // optimistic
    try {
      await todosService.deleteAttachment(initial.id, att.id);
    } catch {
      setErr(t('ui.ToDoOverlay.errRemoveAttachment'));
      void todosService.listAttachments(initial.id).then(setAttachments).catch(() => {});
    }
  }, [initial, t]);

  const submit = useCallback(async () => {
    const trimmedTitle = title.trim();
    if (!trimmedTitle) { setErr(t('ui.ToDoOverlay.errTitleRequired')); return; }
    if (!isEdit && (!priority || priority === 'none')) { setErr(t('ui.ToDoOverlay.errPriorityRequired')); return; }
    setBusy(true); setErr(null);
    const ns = nextStep.trim();
    try {
      if (isEdit && initial) {
        // READ-MERGE: overwrite ONLY next_step; preserve all other packet keys.
        const linkedContext = mergeWorkPacket(initial.linkedContext, { next_step: ns });
        await todosService.update(initial.id, {
          title: trimmedTitle,
          // a priority is sent only once there is a real one (the backend refuses none)
          ...(priority && priority !== 'none' ? { priority } : {}),
          description: description.trim(),
          linkedContext,
        });
      } else {
        const created = await todosService.create({
          workspaceId: 'swarmws',
          title: trimmedTitle,
          priority: priority as Priority,
          // the person's own ToDo: they are who acts on it (they may still let Swarm do it)
          owner: 'person',
          sourceType: 'manual',
          description: description.trim() || undefined,
          linkedContext: ns ? JSON.stringify({ next_step: ns }) : undefined,
        });
        // Flush staged attachments now that we have an id. The todo is already
        // created; count failures so we can tell the user which files to re-add
        // instead of silently losing them (Gate-2 MED — no silent data loss).
        let failed = 0;
        for (const s of staged) {
          try { await todosService.uploadAttachment(created.id, s.file); } catch { failed += 1; }
        }
        if (failed > 0) {
          setErr(t('ui.ToDoOverlay.errPartialUpload', { count: failed }));
          setBusy(false);
          // Refresh the list (the todo exists) but keep the drawer open so the
          // message is seen; the user closes it manually.
          return;
        }
      }
      onSaved();
    } catch {
      setErr(isEdit ? t('ui.ToDoOverlay.errSave') : t('ui.ToDoOverlay.errCreate'));
      setBusy(false);
    }
  }, [isEdit, initial, title, priority, description, nextStep, staged, onSaved, t]);

  const taClass = 'w-full px-2.5 py-2 rounded-md bg-[var(--color-bg)] border border-[var(--color-border)] text-[var(--color-text)] focus:border-primary/50 outline-none resize-y';

  return (
    <OverlayDrawer widthPx={520} maxWidthPct={80} z={20} testid={isEdit ? 'todo-edit-form' : 'todo-new-form'}>
      <div className="flex items-center gap-2 px-4 py-3 border-b border-[var(--color-border)] shrink-0">
        <span className="flex-1 text-body font-semibold text-[var(--color-text)]">{isEdit ? t('ui.ToDoOverlay.editTodo') : t('ui.ToDoOverlay.newTodo')}</span>
        <button onClick={onCancel} data-testid="todo-form-cancel" className="text-[var(--color-text-muted)] hover:text-[var(--color-text)]">
          <span className="material-symbols-outlined icon-md">close</span>
        </button>
      </div>
      <div className="flex-1 overflow-y-auto px-4 py-3 flex flex-col gap-3.5 text-small">
        <Field label={t('ui.ToDoOverlay.titleRequired')}>
          <textarea
            autoFocus
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            data-testid="todo-form-title"
            rows={2}
            className={taClass}
            placeholder={t('ui.ToDoOverlay.titlePlaceholder')}
          />
        </Field>
        <Field label={t('ui.ToDoOverlay.priorityRequired')}>
          <div className="flex gap-1.5" data-testid="todo-form-priority">
            {(['high', 'medium', 'low'] as Priority[]).map((p) => {
              const active = priority === p;
              const c = PRIORITY_COLOR[p];
              return (
                <button
                  key={p}
                  onClick={() => setPriority(p)}
                  data-testid={`todo-form-pri-${p}`}
                  className={`btn-sm btn-secondary capitalize transition-colors ${
                    active ? 'border-primary/50 bg-primary/10 text-primary' : 'border-[var(--color-border)] text-[var(--color-text-muted)] hover:bg-[var(--color-hover)]'
                  }`}
                >
                  <span className="w-2 h-2 rounded-full shrink-0" style={{ background: c === 'transparent' ? 'var(--color-border)' : c }} />
                  {t(PRIORITY_LABEL_KEY[p])}
                </button>
              );
            })}
          </div>
        </Field>
        <Field label={t('ui.ToDoOverlay.descriptionField')}>
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            data-testid="todo-form-desc"
            rows={8}
            className={taClass}
            placeholder={t('ui.ToDoOverlay.descriptionPlaceholder')}
          />
        </Field>
        <Field label={t('ui.ToDoOverlay.nextStep')}>
          <textarea
            value={nextStep}
            onChange={(e) => setNextStep(e.target.value)}
            data-testid="todo-form-nextstep"
            rows={3}
            className={taClass}
            placeholder={t('ui.ToDoOverlay.nextStepPlaceholder')}
          />
        </Field>

        {/* Attachments — screenshots + any file, no size/type limit */}
        <Field label={t('ui.ToDoOverlay.attachmentsField')}>
          <div className="flex flex-col gap-2" data-testid="todo-form-attachments">
            <input
              ref={fileInputRef}
              type="file"
              multiple
              onChange={(e) => void onPickFiles(e.target.files)}
              className="hidden"
              data-testid="todo-form-file-input"
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={busy}
              data-testid="todo-form-attach-btn"
              className="btn-md btn-secondary self-start transition-colors disabled:opacity-50"
            >
              <span className="material-symbols-outlined icon-sm">upload_file</span>
              {t('ui.ToDoOverlay.addFiles')}
            </button>
            {(attachments.length > 0 || staged.length > 0) && (
              <ul className="flex flex-col gap-1">
                {attachments.map((a) => (
                  <li key={a.id} className="flex items-center gap-2 px-2 py-1 rounded bg-[var(--color-bg)] text-meta" data-testid="todo-form-attachment">
                    <button
                      type="button"
                      onClick={() => openAttachment(a.relPath)}
                      title={t('ui.ToDoOverlay.openFile', { name: a.filename })}
                      data-testid="todo-form-attachment-open"
                      className="flex-1 min-w-0 flex items-center gap-2 hover:text-primary transition-colors text-left"
                    >
                      <span className="material-symbols-outlined icon-xs text-[var(--color-text-muted)]">attach_file</span>
                      <span className="flex-1 truncate text-[var(--color-text)]">{a.filename}</span>
                      <span className=" text-meta text-[var(--color-text-faint)] tabular-nums">{fmtBytes(a.size)}</span>
                    </button>
                    <button onClick={() => void removeExisting(a)} title={t('ui.ToDoOverlay.remove')} className="text-[var(--color-text-muted)] hover:text-[var(--color-status-error)] shrink-0">
                      <span className="material-symbols-outlined icon-sm">close</span>
                    </button>
                  </li>
                ))}
                {staged.map((s) => (
                  <li key={s.key} className="flex items-center gap-2 px-2 py-1 rounded bg-[var(--color-bg)] text-meta" data-testid="todo-form-staged">
                    <span className="material-symbols-outlined icon-xs text-[var(--color-text-faint)]">schedule</span>
                    <span className="flex-1 truncate text-[var(--color-text-muted)]">{s.file.name}</span>
                    <span className=" text-meta text-[var(--color-text-faint)] tabular-nums">{fmtBytes(s.file.size)}</span>
                    <button onClick={() => setStaged((prev) => prev.filter((x) => x.key !== s.key))} title={t('ui.ToDoOverlay.remove')} className="text-[var(--color-text-muted)] hover:text-[var(--color-status-error)]">
                      <span className="material-symbols-outlined icon-sm">close</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {!isEdit && staged.length > 0 && (
              <span className="text-meta text-[var(--color-text-faint)]">{t('ui.ToDoOverlay.filesUploadOnCreate')}</span>
            )}
          </div>
        </Field>

        {err && <div className="text-meta text-[var(--color-status-error)]" data-testid="todo-form-err">{err}</div>}
      </div>
      <div className="flex items-center gap-2 px-4 py-3 border-t border-[var(--color-border)] shrink-0">
        <button
          onClick={submit}
          disabled={busy}
          data-testid="todo-form-submit"
          className="btn-md btn-soft flex-1 disabled:opacity-50 transition-colors"
        >{busy ? (isEdit ? t('ui.ToDoOverlay.saving') : t('ui.ToDoOverlay.creating')) : (isEdit ? t('ui.ToDoOverlay.saveChanges') : t('ui.ToDoOverlay.createTodo'))}</button>
        <button
          onClick={onCancel}
          className="btn-md btn-ghost"
        >{t('common.button.cancel')}</button>
      </div>
    </OverlayDrawer>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-meta uppercase tracking-wider text-[var(--color-text-faint)]">{label}</label>
      {children}
    </div>
  );
}
