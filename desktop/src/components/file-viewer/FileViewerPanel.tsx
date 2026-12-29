/**
 * FileViewerPanel — the chat's Canvas: its header (Outputs · Changes · Hive Runs), the list
 * and the file, inside `CanvasBeside`, which owns the grip, the width and the two strips.
 *
 * What it adds to them is the chat tab's own state (useCanvasHost's slice): whether the
 * Canvas is open at all, folded to its strip or has the row, and which tab it shows.
 *
 * Key exports:
 * - `FileViewerPanel`  — the panel (default export)
 * - `canvasCountTitle` — "2 new, 1 modified"
 */

import { memo, useState, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef } from 'react';
import FileViewer from './FileViewer';
import type { FileViewerProps } from './FileViewer';
import { SeesGiven, SeesStrip } from '../sees/SeesCanvas';
import type { SeesView } from '../sees/seesView';
import { CanvasOutputRail, hoverText } from './CanvasOutputRail';
import { FileTypeIcon } from '../common/FileTypeIcon';
import { outputRowOpenDetail, railOrder } from '../../hooks/railSsot';
import { OPEN_FILE_EVENT } from '../common/MarkdownRenderer';
import { ChangesCount, ChangesDetail, ChangesNav, ChangesRefresh, type ChangesSelection } from './CanvasChanges';
import type { GroupedReferencedFiles } from '../../hooks/useReferencedFiles';
import type { CanvasCollapse, CanvasTabId } from '../../hooks/useCanvasHost';
import { CanvasRuns, CanvasRunsTab } from './CanvasRuns';
import { CanvasBeside, CanvasShown, type LeftState } from './CanvasBeside';
import { CanvasChat } from './canvasChat';
import { adoptTabList, loadCanvasComments, tabList } from '../../services/canvasComments';
import { isRemote } from '../../services/remoteSession';
import type { CanvasSide } from './canvasSplit';
import { useCanvasSearch } from './useCanvasSearch';
import { useQuestionNames, useShownFileName } from './useOutputNames';
import { useTranslation } from 'react-i18next';
// the app's i18next instance (initialised in src/i18n, imported by main.tsx)
import i18n from 'i18next';

/**
 * Build the count tooltip / expanded-count words from the new/modified split.
 * Pure — unit-tested. Omits a zero part; returns "" when both are 0 so an
 * unbadged batch (total>0, neu=upd=0) shows no misleading "0 new, 0 modified".
 * Single source for BOTH the shell-bar header count tooltip AND the collapsed
 * rail count, so the two never drift (Gate-1 F1).
 */
export function canvasCountTitle(neu: number, upd: number): string {
  const parts: string[] = [];
  if (neu > 0) parts.push(i18n.t('ui.FileViewerPanel.countNew', { count: neu }));
  if (upd > 0) parts.push(i18n.t('ui.FileViewerPanel.countModified', { count: upd }));
  return parts.join(i18n.t('ui.FileViewerPanel.listSeparator'));
}

type FileViewerPanelProps = Omit<FileViewerProps, 'onEscape' | 'initialFile'> & {
  /** `sees`: opened from "What Swarm sees in this chat"; with `given`, a text that is no file. */
  initialFile?: NonNullable<FileViewerProps['initialFile']> & { sees?: SeesView };
  /** What the chat is doing, for its strip while the Canvas has the row. */
  chatState?: LeftState;
  /** The least width of what is left of the Canvas, when it is more than a chat. */
  leftMin?: number;
  // Canvas output rail scope = props.tabScopeKey (the owning tab id, inherited
  // from FileViewerProps). The former `sessionId` prop is REMOVED (run_26aa6caa) —
  // the rail keys on the stable tabId now, not the volatile session id.
  /** Pin: the Canvas does not change by itself (no auto-surface, no tab switch). */
  pinned?: boolean;
  onTogglePin?: () => void;
  /** The owning chat tab's Canvas tab (useCanvasHost slice). Controlled when set
   *  together with onCanvasTabChange; otherwise the panel keeps its own. */
  canvasTab?: CanvasTabId;
  onCanvasTabChange?: (t: CanvasTabId) => void;
  /** The owning chat tab's session id: the Runs tab lists the runs it dispatched
   *  (CanvasRuns) and shows only while there are any. A primitive (the memo holds). */
  runsSessionId?: string | null;
  /** The shown file's unsaved state, owned by the slice (useCanvasHost). Controlled
   *  when set with onFileDirtyChange; otherwise the panel keeps its own. */
  fileDirty?: boolean;
  onFileDirtyChange?: (dirty: boolean) => void;
  /** A user open held back by unsaved edits, and its answer (useCanvasHost). */
  pendingOpen?: { filePath: string; fileName: string } | null;
  onResolvePending?: (discard: boolean) => void;
  /** The referenced-files (rail rows), owned by the RESIDENT useCanvasHost
   *  (run_9e42c066) and passed down. The rail is now pure presentational — the
   *  panel no longer hosts the swarm:file-changed listener, so a write that lands
   *  while this panel is unmounted (Canvas closed) is still captured upstream. */
  referencedFiles: GroupedReferencedFiles;
  /** Per-tab collapse view-state (Bug 2): railed / full / outputsCollapsed, owned by the
   *  per-tab CanvasTabState slice in useCanvasHost. Was panel-local useState + global
   *  localStorage → bled across tabs (the panel never remounts on tab switch). */
  collapse: CanvasCollapse;
  /** Patch the active tab's collapse state (Bug 2). Must be referentially stable —
   *  this component is memo'd on stable props (see the memo note at the bottom). */
  setCollapse: (p: Partial<CanvasCollapse>) => void;
  /** Whether Canvas is OPEN on the active tab (= slice.file || slice.manuallyOpen,
   *  useCanvasHost.ts). The panel is now ALWAYS mounted by ChatPage (the former
   *  `{canvas.isOpen && …}` gate is gone) so an EMPTY tab still shows a resident
   *  entry rail instead of a vanished column. isOpen=false → resident rail;
   *  isOpen=true → the existing railed/full behavior. This does NOT change isOpen's
   *  SEMANTICS (ChatHeader pill + agent SENSE still read file||manuallyOpen) — it
   *  only selects which of the three render branches shows. */
  isOpen: boolean;
  /** Reveal (manually open) Canvas on the active tab — fired by clicking the
   *  resident empty-state rail. Wired to useCanvasHost.reveal (= manuallyOpen:true
   *  via the same per-tab patch() chokepoint as swarm:open-canvas). Must be
   *  referentially stable (memo). */
  onRevealCanvas: () => void;
};

function FileViewerPanelImpl({
  pinned,
  onTogglePin,
  referencedFiles,
  collapse,
  setCollapse,
  isOpen,
  onRevealCanvas,
  chatState,
  leftMin,
  ...props
}: FileViewerPanelProps) {
  // Rail scope key = the owning TAB id (run_26aa6caa). props.tabScopeKey (the same
  // activeTabId ChatPage already passes to drop FileViewer's file) is
  // stable from tab creation — it has NO unresolved window — so the former
  // `lastDefinedSessionIdRef` stable-hack (which existed ONLY to paper over
  // sessionId's undefined flicker, BUG1/run_26981f66) is now dead code and DELETED.
  // A stable key means the rail neither flashes empty on the flicker NOR bleeds.
  const railTabId = props.tabScopeKey;
  const { t } = useTranslation();
  const rowShown = useContext(CanvasShown);
  // Canvas tabs: Artifacts (this session's written files, the existing rail + file
  // viewer), Changes (each code repo's local state, CanvasChanges) and Runs (the runs
  // this session dispatched to Hives, CanvasRuns; only while there are any). The file
  // viewer stays MOUNTED while Changes or Runs shows: it holds open files and unsaved edits.
  // The tab lives in the owning chat tab's Canvas slice (useCanvasHost), because
  // this panel never remounts on a chat-tab switch; every file open brings
  // Artifacts forward there. Uncontrolled fallback only when no host wires it.
  const [localCanvasTab, setLocalCanvasTab] = useState<CanvasTabId>('artifacts');
  // Controlled only as a pair: a value without its setter (or the reverse) would
  // show one state and write another.
  const controlledTab = props.canvasTab !== undefined && props.onCanvasTabChange !== undefined;
  const canvasTab = controlledTab ? props.canvasTab! : localCanvasTab;
  const setCanvasTab = controlledTab ? props.onCanvasTabChange! : setLocalCanvasTab;
  const [changesSel, setChangesSel] = useState<ChangesSelection>(null);
  const showRuns = useCallback(() => setCanvasTab('runs'), [setCanvasTab]);
  const showArtifacts = useCallback(() => setCanvasTab('artifacts'), [setCanvasTab]);
  const openedFile = props.initialFile;
  // Uncontrolled only: bring Artifacts forward when a file opens. Controlled, the
  // host's swarm:open-file handler writes canvasTab with the file (one writer).
  useEffect(() => {
    if (openedFile && !controlledTab) setLocalCanvasTab('artifacts');
  }, [openedFile, controlledTab]);

  // The chat its files belong to: their comments are kept with its session, and with its tab
  // before the first message.
  const chatSession = props.runsSessionId ?? null;
  const chat = useMemo(() => (chatSession || railTabId ? { sessionId: chatSession, tabId: railTabId } : null), [chatSession, railTabId]);
  useEffect(() => {
    if (chatSession ? isRemote(chatSession) : !railTabId) return;
    void loadCanvasComments(chatSession ?? tabList(railTabId!));
    if (chatSession && railTabId) adoptTabList(chatSession, railTabId);
  }, [chatSession, railTabId]);
  // What the turn that read them made of its comments: asked once, when it is over (a session
  // shown later is read above).
  const running = !!props.turnRunning;
  const ran = useRef({ session: chatSession, running });
  useEffect(() => {
    const was = ran.current;
    ran.current = { session: chatSession, running };
    if (chatSession && !isRemote(chatSession) && was.session === chatSession && was.running && !running) void loadCanvasComments(chatSession);
  }, [chatSession, running]);

  // One state for the three shapes of the row. Not open at all is the strip too: a tab with
  // no Canvas keeps its way in.
  const { railed, full, outputsCollapsed } = collapse;
  const side: CanvasSide = !isOpen || railed ? 'folded' : full ? 'full' : 'split';
  const setSide = useCallback((next: CanvasSide) => {
    if (!isOpen) {
      if (next === 'folded') return;
      onRevealCanvas();
    }
    setCollapse({ railed: next === 'folded', full: next === 'full' });
  }, [isOpen, onRevealCanvas, setCollapse]);
  const sideRef = useRef(side);
  sideRef.current = side;
  const setSideRef = useRef(setSide);
  setSideRef.current = setSide;
  // Escape in the editor leaves the full row first (stable: FileViewer is memo'd).
  const leaveFullRow = useCallback(() => {
    if (sideRef.current !== 'full') return false;
    setSideRef.current('split');
    return true;
  }, []);

  // ── Tab switch: no width ease ──
  // The ease is for opening / closing the Canvas on THIS tab. A chat-tab switch that changes
  // the Canvas (tab A open, tab B closed) must land at once: easing the width for 220ms
  // re-lays out the chat column's message list every frame and reads as jitter.
  const scopeRef = useRef(props.tabScopeKey);
  const tabSwitched = scopeRef.current !== props.tabScopeKey;
  // Held off until two frames have painted: a render that follows the switch in
  // the same frame must not put the ease back before the browser applied the width.
  const noEaseRef = useRef(false);
  if (tabSwitched) noEaseRef.current = true;
  useLayoutEffect(() => { scopeRef.current = props.tabScopeKey; });
  useLayoutEffect(() => {
    if (!tabSwitched) return undefined;
    let id2 = 0;
    const id1 = requestAnimationFrame(() => {
      id2 = requestAnimationFrame(() => { noEaseRef.current = false; });
    });
    return () => { cancelAnimationFrame(id1); cancelAnimationFrame(id2); };
    // keyed on the tab only: a later render on the same tab must not cancel the release
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.tabScopeKey]);
  const toggleOutputs = useCallback(() => setCollapse({ outputsCollapsed: !outputsCollapsed }), [setCollapse, outputsCollapsed]);

  // ── Default selection (XG 2026-10-23, docs/design/super-canvas.md L3) ──
  // When the Artifacts view BECOMES visible on the SAME tab (a manual open, an
  // expand from the rail, Changes → Artifacts) with no open file and a non-empty
  // list, open the list's first row with the same detail a click builds, plus
  // `auto: true` so auto-surface treats it as Canvas's own choice (a later output
  // may still replace it). Keyed to that transition, not to "no file": on a tab
  // switch the rows can still be the previous tab's for one commit, so a same-key
  // check keeps tab A's file from landing on tab B. Stamped with the tab id so a
  // switch during the resolve cannot move it either. The first mount counts as a
  // transition (prev visible = false). A pinned Canvas never selects by itself.
  const artifactsVisible = isOpen && !railed && canvasTab === 'artifacts';
  const firstOutputRef = useRef<ReturnType<typeof railOrder>[number] | undefined>(undefined);
  firstOutputRef.current = railTabId !== undefined ? railOrder(referencedFiles)[0] : undefined;
  const openedFileRef = useRef(openedFile);
  openedFileRef.current = openedFile;
  const pinnedRef = useRef(pinned);
  pinnedRef.current = pinned;
  const prevVisibleRef = useRef({ key: railTabId, visible: false });
  useEffect(() => {
    const prev = prevVisibleRef.current;
    prevVisibleRef.current = { key: railTabId, visible: artifactsVisible };
    if (prev.key !== railTabId || prev.visible || !artifactsVisible) return;
    const f = firstOutputRef.current;
    if (!f || openedFileRef.current || pinnedRef.current) return;
    document.dispatchEvent(new CustomEvent(OPEN_FILE_EVENT, {
      detail: {
        ...outputRowOpenDetail(f.path, f.absolutePath, f.baseRef, f.sessionId),
        auto: true,
        ...(railTabId ? { tabId: railTabId } : {}),
      },
    }));
  }, [railTabId, artifactsVisible]);

  // The file shown in Region B — drives the accent left-bar on its output row.
  const sees = props.initialFile?.sees;
  const given = sees?.given ? props.initialFile!.fileName : undefined;
  const selectedPath = props.initialFile?.filePath || undefined;

  // What the folded header calls it: the name of its row in the list.
  const fileName = useShownFileName(referencedFiles, selectedPath);
  const shownName = given ?? fileName;
  const [unsavedName, pendingFile] = useQuestionNames(referencedFiles, selectedPath, props.pendingOpen?.filePath || undefined);
  const pendingName = props.pendingOpen && !props.pendingOpen.filePath ? props.pendingOpen.fileName : pendingFile;
  // The header's search over this session's outputs and the earlier ones.
  const search = useCanvasSearch({ files: referencedFiles, tabId: railTabId, canvasTab,
    visible: isOpen && !railed, sessionId: props.runsSessionId });

  // Whether that file has unsaved edits (FileViewer reports it): the folded header
  // shows a dot by its name.
  const [localDirty, setLocalDirty] = useState(false);
  const fileDirty = props.onFileDirtyChange ? !!props.fileDirty : localDirty;
  const reportDirty = props.onFileDirtyChange ?? setLocalDirty;
  // "Stop browsing" (the × on the Browsing row): show the first output instead, the
  // same open a click on that row does; with no output, ask FileViewer to close the
  // file through its unsaved-edits guard (closeRequest), which ends in canvas.close.
  const [closeRequest, setCloseRequest] = useState(0);
  const stopBrowsing = useCallback(() => {
    const f = firstOutputRef.current;
    if (!f) { setCloseRequest((n) => n + 1); return; }
    document.dispatchEvent(new CustomEvent(OPEN_FILE_EVENT, {
      detail: {
        ...outputRowOpenDetail(f.path, f.absolutePath, f.baseRef, f.sessionId),
        ...(railTabId ? { tabId: railTabId } : {}),
      },
    }));
  }, [railTabId]);

  // ── Un-rail on new file arrival — MOVED to the write side (Bug 2 root fix, run_5f5e7675) ──
  // A new file reaching Canvas is the "I want to see this" intent → a railed Canvas
  // must reveal. This USED to be a panel render effect keyed on [selectedPath, railTabId],
  // but once `railed` became per-tab that was render-timing-fragile: on a tab switch,
  // railTabId (=activeTabId, immediate) and selectedPath (=slice.file, restored one
  // commit later) diverge across two commits, so a switch-back to a railed tab
  // false-fired the un-rail and popped it open (adversarial HIGH, run_5f5e7675).
  // The invariant now lives at the SINGLE per-tab WRITE chokepoint — useCanvasHost's
  // swarm:open-file handler sets `railed:false` on the owning tab's slice IN THE SAME
  // write that sets the file, only when the path actually changes. A tab SWITCH never
  // runs that handler, so a restored railed tab is never disturbed. No panel effect,
  // no prevFileRef/prevRailTabRef, no cross-commit race. (Capstone lesson: move an
  // invariant to the point where the entity is PRODUCED, don't guard read-side entrances.)

  // Panel-local output counts (neu/upd BREAKDOWN) published by the rail — drives the
  // header summary line + the collapsed-rail "N files · M new" display. This is
  // DISTINCT from the resident outputCount (useCanvasHost, SSOT): that single total
  // feeds proprioception + the ChatHeader pill; this carries the new-vs-modified
  // split for in-panel display only. The onCanvasMeta→outputCount round-trip was
  // REMOVED (run_9e42c066): outputCount now derives from the resident store, so the
  // panel no longer feeds the count up (that was Gate-1 Defect 3, a second writer).
  const [counts, setCounts] = useState<{ total: number; neu: number; upd: number }>({ total: 0, neu: 0, upd: 0 });

  const railNote = counts.total > 0 && (
    <span
      className="canvas-rail-text text-[11px] text-[var(--color-text-muted)]"
      title={canvasCountTitle(counts.neu, counts.upd) || undefined}
    >
      {t('ui.FileViewerPanel.filesCount', { count: counts.total })}
      {counts.neu > 0 && <span className="text-[var(--color-git-added)]"> · {t('ui.FileViewerPanel.railNew', { count: counts.neu })}</span>}
      {counts.upd > 0 && <span className="text-[var(--color-git-modified)]"> · {t('ui.FileViewerPanel.railMod', { count: counts.upd })}</span>}
    </span>
  );

  return (
    <CanvasBeside
      side={side}
      onSide={setSide}
      leftLabel={t('ui.FileViewerPanel.chatStrip')}
      leftState={chatState}
      leftKey={props.tabScopeKey}
      leftMin={leftMin}
      railLabel={t('ui.FileViewerPanel.railTitle')}
      railNote={railNote}
      railTestId={isOpen ? 'canvas-rail' : 'canvas-resident-rail'}
      still={noEaseRef.current}
    >
      {/* Not opened: no file viewer (it is heavy), only the list, hidden: it is where the
          strip's count comes from, and a file written now must show there. */}
      {!isOpen ? railTabId !== undefined && (
        <CanvasOutputRail files={referencedFiles} onCounts={setCounts} selectedPath={selectedPath} />
      ) : (
      <>
        {/* Canvas header — output stream + gentle auto-surface controls.
            Rendered only when Canvas props are wired (tabScopeKey provided).
            Layout: a min-w-0 truncating title/summary on the left + a
            flex-shrink-0 action cluster on the right, so buttons never get
            occluded on narrow widths (item 3). */}
        {railTabId !== undefined && (
          <div
            className="flex-shrink-0 canvas-outputs-navbar"
            data-testid="canvas-region-outputs"
          >
            <div className="flex items-center gap-2 px-2 h-[34px] text-[11px] text-[var(--color-text-muted)]">
              {/* Caret — folds ONLY the output list (panel keeps full width). */}
              <button
                // the search stands in the list's place: the arrow ends it and does what it says
                onClick={() => { search.dismiss(); toggleOutputs(); }}
                className="icon-btn shrink-0 hover:bg-[var(--color-hover)] text-[var(--color-text-muted)] hover:text-[var(--color-text)] transition-colors"
                title={outputsCollapsed ? t('ui.FileViewerPanel.showList') : t('ui.FileViewerPanel.hideList')}
                aria-label={outputsCollapsed ? t('ui.FileViewerPanel.showList') : t('ui.FileViewerPanel.hideList')}
                aria-expanded={!outputsCollapsed}
                data-testid="canvas-outputs-caret"
              >
                <span className={`material-symbols-outlined icon-sm block transition-transform duration-200 ${outputsCollapsed ? '-rotate-90' : ''}`}>expand_more</span>
              </button>
              {/* Tabs: Artifacts (this session's files) | Changes (code repos' local state)
                  | Runs (the runs this session dispatched, while it has any). */}
              {/* Narrow, this part gives way (it scrolls): nothing is drawn over the buttons. */}
              <div className="flex items-center min-w-0 flex-1 overflow-x-auto [scrollbar-width:none]">
                <div role="tablist" aria-label={t('ui.FileViewerPanel.canvasTabs')} className="inline-flex shrink-0 whitespace-nowrap p-[2px] rounded-lg bg-[color-mix(in_srgb,var(--color-text)_6%,transparent)]">
                  {([
                    ['artifacts', t('ui.FileViewerPanel.tabArtifacts')],
                    ['changes', t('ui.FileViewerPanel.tabChanges')],
                  ] as const).map(([id, label]) => (
                    <button
                      key={id}
                      type="button"
                      role="tab"
                      aria-selected={canvasTab === id}
                      data-testid={`canvas-tab-${id}`}
                      onClick={() => setCanvasTab(id)}
                      title={id === 'artifacts' ? (canvasCountTitle(counts.neu, counts.upd) || undefined) : undefined}
                      className={`inline-flex items-center gap-1.5 px-2.5 py-[2px] rounded-md text-[12px] transition-colors ${canvasTab === id ? 'bg-[var(--color-card)] text-[var(--color-text)] shadow-[0_0_0_1px_var(--color-border)]' : 'text-[var(--color-text-muted)] hover:text-[var(--color-text)]'}`}
                    >
                      {label}
                      {id === 'artifacts'
                        ? counts.total > 0 && <span className="text-[10.5px] px-1.5 rounded-full tabular-nums bg-[color-mix(in_srgb,var(--color-text)_10%,transparent)]">{counts.total}</span>
                        : <ChangesCount />}
                    </button>
                  ))}
                  {/* Runs: only while this tab's session dispatched a listed run */}
                  <CanvasRunsTab sessionId={props.runsSessionId} selected={canvasTab === 'runs'} onSelect={showRuns} onGone={showArtifacts} />
                </div>
                {canvasTab === 'changes' && <ChangesRefresh />}
                {/* List folded: the header says which file the card shows. */}
                {outputsCollapsed && canvasTab === 'artifacts' && props.initialFile && (
                  <span className="ml-2 inline-flex items-center gap-1.5 min-w-0 overflow-hidden text-[12px] font-semibold text-[var(--color-text)]"
                    title={hoverText(shownName, props.initialFile.filePath).trim()} data-testid="canvas-current-file">
                    {given ? <span className="material-symbols-outlined icon-xs" aria-hidden="true">layers</span> : <FileTypeIcon name={props.initialFile.fileName} />}
                    <span className="truncate">{shownName}</span>
                  </span>
                )}
              </div>
              {/* outside the part that gives way: it shows however narrow the Canvas is */}
              {outputsCollapsed && canvasTab === 'artifacts' && props.initialFile && fileDirty && (
                <span className="w-1.5 h-1.5 rounded-full bg-[var(--color-warning)] shrink-0"
                  title={t('ui.FileViewerPanel.unsavedChanges')} aria-label={t('ui.FileViewerPanel.unsavedChanges')} data-testid="canvas-current-dirty" />
              )}
              {/* Pin — acts on the whole Canvas (both tabs): pinned, it does not
                  change by itself (no auto-surface, no tab switch). It replaced the
                  separate mute, which suppressed exactly the same thing. */}
              <div className="flex items-center gap-0.5 shrink-0" data-testid="canvas-content-controls">
                {search.button}
                <button
                  onClick={onTogglePin}
                  // Idle vs active are MUTUALLY EXCLUSIVE in one color slot (NOT two
                  // stacked text-* utilities): Tailwind resolves same-property utility
                  // conflicts by generated-CSS source order, not className string order,
                  // so a trailing `${pinned ? 'text-primary'}` would LOSE to a leading
                  // idle color and the active accent would never show (Gate-2 CRITICAL).
                  // --color-text-muted is the one idle colour of every Canvas header icon.
                  className={`icon-btn hover:bg-[var(--color-hover)] hover:text-[var(--color-text)] transition-colors ${pinned ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-muted)]'}`}
                  title={pinned ? t('ui.FileViewerPanel.pinnedTitle') : t('ui.FileViewerPanel.pinTitle')}
                  aria-label={t('ui.FileViewerPanel.togglePin')}
                  aria-pressed={!!pinned}
                >
                  <span className="material-symbols-outlined icon-sm">keep</span>
                </button>
              </div>
              {/* Divider between the two semantic groups (content | window). */}
              <div className="w-px h-4 bg-[var(--color-border)] shrink-0" data-testid="canvas-controls-divider" aria-hidden="true" />
              {/* What the row looks like: full row, and fold. Neither unmounts the Canvas; the
                  file is closed only from the list ("stop browsing"). */}
              <div className="flex items-center gap-0.5 shrink-0" data-testid="canvas-window-controls">
                <button
                  onClick={() => setSide(full ? 'split' : 'full')}
                  className="icon-btn hover:bg-[var(--color-hover)] transition-colors"
                  title={full ? t('ui.FileViewerPanel.restoreWidth') : t('ui.FileViewerPanel.expandTitle')}
                  aria-label={full ? t('ui.FileViewerPanel.restoreCanvasWidth') : t('ui.FileViewerPanel.expandForReview')}
                  aria-pressed={full}
                  data-testid="canvas-full-row-btn"
                >
                  <span className="material-symbols-outlined icon-sm">{full ? 'close_fullscreen' : 'open_in_full'}</span>
                </button>
                <button
                  onClick={() => setSide('folded')}
                  className="icon-btn hover:bg-[var(--color-hover)] transition-colors"
                  title={t('ui.FileViewerPanel.collapseToRail')}
                  aria-label={t('ui.FileViewerPanel.collapseToRail')}
                  data-testid="canvas-collapse-rail-btn"
                >
                  <span className="material-symbols-outlined icon-sm">right_panel_close</span>
                </button>
              </div>
            </div>
            {/* The search stands in the list's place while it is open. */}
            {search.panel}
            {/* Output list — the caret folds ONLY the list (panel keeps full
                width; space goes to the Region-B file). Kept MOUNTED-but-hidden
                when collapsed (not unmounted) so the panel-local counts (onCounts→
                setCounts) stay live — the bar's "N files · M new" summary keeps
                updating while folded. */}
            <div
              className={outputsCollapsed || search.panel || canvasTab !== 'artifacts' ? 'hidden' : 'max-h-[140px] overflow-y-auto px-2 pb-1.5'}
              data-testid="canvas-outputs-list"
            >
              <CanvasOutputRail files={referencedFiles} onCounts={setCounts} selectedPath={selectedPath} given={given} onStopBrowsing={stopBrowsing} />
            </div>
            {canvasTab === 'changes' && !outputsCollapsed && !search.panel && (
              <div className="max-h-[140px] overflow-y-auto px-2 pb-1.5" data-testid="canvas-changes-list">
                <ChangesNav selected={changesSel} onSelect={setChangesSel} />
              </div>
            )}
          </div>
        )}
        {/* A user open held back by unsaved edits (super-canvas-fixing.md C1). */}
        {railTabId !== undefined && props.pendingOpen && props.onResolvePending && (
          <div
            className="mx-2 mb-1.5 flex flex-wrap items-center gap-2 px-2.5 py-1.5 rounded-lg text-[12px] border border-[color-mix(in_srgb,var(--color-warning)_45%,var(--color-border))] bg-[color-mix(in_srgb,var(--color-warning)_10%,var(--color-card))] text-[var(--color-text)]"
            role="alert"
            data-testid="canvas-pending-open"
          >
            <span className="material-symbols-outlined icon-sm text-[var(--color-warning)] shrink-0" aria-hidden="true">warning</span>
            <span className="min-w-0 flex-[1_1_180px] truncate" title={hoverText(unsavedName, props.initialFile?.filePath ?? '')}>
              {t('ui.FileViewerPanel.unsavedIn')}<b>{unsavedName}</b>
            </span>
            <button type="button" className="btn-sm btn-ghost shrink-0" onClick={() => props.onResolvePending!(false)}
              data-testid="canvas-pending-keep">{t('ui.FileViewerPanel.keepEditing')}</button>
            <button type="button" className="btn-sm btn-warning min-w-0 max-w-full" onClick={() => props.onResolvePending!(true)}
              title={hoverText(pendingName, props.pendingOpen.filePath).trim()} data-testid="canvas-pending-discard">
              <span className="truncate">{t('ui.FileViewerPanel.discardAndOpen', { name: pendingName })}</span>
            </button>
          </div>
        )}
        {/* Content layer: a raised card below the navigation layer (the header and
            its list sit on the recessed canvas surface). */}
        <div className={`flex-1 min-w-0 overflow-hidden ${railTabId !== undefined ? 'canvas-content-card' : ''}`}>
          <div className={canvasTab !== 'artifacts' ? 'hidden' : 'h-full'}>
            <CanvasShown.Provider value={rowShown && side !== 'folded' && canvasTab === 'artifacts'}>
            <CanvasChat.Provider value={chat}>
            <div className="flex flex-col h-full">
              {sees && <SeesStrip key={sees.sessionId} view={sees} dirty={fileDirty} />}
              <div className="flex-1 min-h-0">
                {sees?.given
                  ? <SeesGiven view={sees} onClose={props.onClose} onEscape={leaveFullRow} closeRequest={closeRequest} />
                  : <FileViewer
                    {...props}
                    closeRequest={closeRequest}
                    onDirtyChange={reportDirty}
                    onEscape={leaveFullRow}
                  />}
              </div>
            </div>
            </CanvasChat.Provider>
            </CanvasShown.Provider>
          </div>
          {canvasTab === 'changes' && <CanvasChat.Provider value={chat}><ChangesDetail selected={changesSel} /></CanvasChat.Provider>}
          {canvasTab === 'runs' && <CanvasRuns sessionId={props.runsSessionId} />}
        </div>
      </>
      )}
    </CanvasBeside>
  );
}

// LOAD-BEARING memo (run_24f98f06, root cause A). ChatPage holds `inputValue` in
// useState and the chat textarea is controlled (value={inputValue}), so EVERY
// keystroke re-renders ChatPage — which would re-render this whole heavy Canvas
// subtree (FileViewer + FileEditorCore ~1780L + CanvasOutputRail) on each key,
// freezing input whenever Canvas is open. All props from the ChatPage call site
// are referentially stable across a keystroke render (useCanvasHost callbacks are
// useCallback dep-[patch]/[patch,activeTabId]; file/pinned/isOpen from slice
// state; sessionId/tabScopeKey primitive; the always-mounted-panel props isOpen
// (primitive bool) + onRevealCanvas (useCallback dep-[patch]) are likewise stable),
// chatState is a string that changes with the turn, not with a key;
// so the default shallow compare blocks
// the re-render. Do NOT remove without eliminating the ChatPage keystroke
// re-render at its source (the deferred lift-input-state-down refactor).
export default memo(FileViewerPanelImpl);
