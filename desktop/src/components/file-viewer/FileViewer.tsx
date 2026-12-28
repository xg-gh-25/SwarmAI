/**
 * FileViewer — Unified file viewer orchestrator for SwarmAI.
 *
 * Replaces the old FileEditorPanel + BinaryPreviewModal split with a single
 * tabbed surface that routes to the correct renderer based on file type.
 *
 * Architecture:
 *   FileViewer
 *     FileViewerTabBar        — horizontal tab strip (top)
 *     Renderer Area           — flex-1 middle area
 *       text/markdown/svg     -> FileEditorCore (existing, strangler-fig wrap)
 *       image/pdf/html/...    -> lazy-loaded per-type renderers
 *       unsupported           -> UnsupportedRenderer
 *     ViewerBarHost           — the one bar (bottom); the text editor draws the same itself
 *
 * The text/markdown/svg path delegates to the *existing* FileEditorCore —
 * no editor logic is duplicated here.
 */

import {
  memo,
  useState,
  useContext,
  useEffect,
  useCallback,
  useMemo,
  useRef,
  lazy,
  Suspense,
  type ReactNode,
} from 'react';
import { useTranslation } from 'react-i18next';
import type { GitStatus } from '../../types';
import type { FileTreeItem } from '../workspace-explorer/FileTreeNode';
import { isEditableType, isBinaryType } from './utils/fileViewTypes';
import { useFileViewerTabs } from './hooks/useFileViewerTabs';
import type { FileTab } from './hooks/useFileViewerTabs';
import type { CanvasFileViewReport } from '../../utils/uiContext';
import FileViewerTabBar from './FileViewerTabBar';
import { BarButton, ViewerBarHost } from './ViewerBar';
import { SendOut, SendOutView } from './SendOut';
import FileEditorCore from '../common/FileEditorCore';
import SessionCommentsTray from '../common/SessionCommentsTray';
import { SaveConflict } from '../common/saveConflict';
import api from '../../services/api';
import { subscribeFileChanged } from '../../hooks/fileChangedBroker';
import { OPEN_FILE_EVENT } from '../common/MarkdownRenderer';
import { sameFile } from '../../services/canvasComments';
import { CanvasShown } from './CanvasBeside';
import { useCommentSession } from './canvasChat';
import { ReviewContext, useFileReview } from './review/fileReview';
import type { FileVersions } from '../../services/canvasVersions';
import { useEscape } from '../../hooks/useLayer';
import { VersionsMenu } from './review/VersionsMenu';
import { VersionView } from './review/VersionView';

/* ------------------------------------------------------------------ */
/*  Lazy-loaded renderers (code-split per type)                        */
/* ------------------------------------------------------------------ */

const ImageRenderer = lazy(() => import('./renderers/ImageRenderer'));
const PdfRenderer = lazy(() => import('./renderers/PdfRenderer'));
const HtmlRenderer = lazy(() => import('./renderers/HtmlRenderer'));
const VideoRenderer = lazy(() => import('./renderers/VideoRenderer'));
const AudioRenderer = lazy(() => import('./renderers/AudioRenderer'));
const CsvRenderer = lazy(() => import('./renderers/CsvRenderer'));
const UnsupportedRenderer = lazy(() => import('./renderers/UnsupportedRenderer'));
const OfficeRenderer = lazy(() => import('./renderers/OfficeRenderer'));

/* ------------------------------------------------------------------ */
/*  Types                                                              */
/* ------------------------------------------------------------------ */

export interface FileViewerProps {
  /** Initial file to open (e.g. from Explorer double-click). */
  initialFile?: {
    filePath: string;
    fileName: string;
    gitStatus?: GitStatus;
    workspaceId?: string;
    /** Open directly on the diff view (Radar ✍ Changes click). */
    autoDiff?: boolean;
    /** Git ref to diff AGAINST (run_030dc98e): a source-final row's `<sha>^`, so a
     *  just-committed file's diff baseline is its pre-run parent, not HEAD (== working
     *  tree → empty). Passed to /workspace/file/committed?ref=. Absent → HEAD. */
    baseRef?: string;
    /** Owning session id (run_c014a4f3) — passed as session_id to GET /workspace/file
     *  so an EXTERNAL surfaced file renders read-only. Absent for internal files. */
    sessionId?: string;
  };
  onClose: () => void;
  onAttachToChat?: (item: FileTreeItem) => void;
  onSaveWithDiff?: (diffSummary: string, fileName?: string) => void;
  /** Whether this viewer is mounted as a resizable side panel or fullscreen overlay. */
  variant: 'panel' | 'modal';
  /** Toggle between panel and modal mode. */
  onToggleMode?: () => void;
  /** Chat-tab scope identity. When it CHANGES, FileViewer clears its internal
   *  tab list so one chat tab's open files don't bleed into another — WITHOUT a
   *  remount (a `key` remount would replay the panel's width-reveal animation and
   *  discard the content cache on every tab switch, run_0fb40bbc). Undefined =
   *  no scoping (single-instance callers). */
  tabScopeKey?: string;
  /** Panel: each increase asks for the active file's close, through the same
   *  unsaved-changes guard a close button would use. The Canvas has no close button
   *  (its list is the file selector); FileViewerPanel bumps this for "stop browsing"
   *  when there is no output to switch to. */
  closeRequest?: number;
  /** Reports whether the active file has unsaved edits (the Canvas header shows a
   *  dot by the file name while the list is folded). */
  onDirtyChange?: (dirty: boolean) => void;
  /** Reports how the shown text file is displayed (Preview / Edit / Changes +
   *  Review), or whether the shown HTML page failed to load — the agent's Canvas snapshot reads it (canvas-proprioception §3.2). */
  onViewChange?: (v: CanvasFileViewReport | null) => void;
  /** Escape reached the editor's own surface: true when the caller used it (it left the full
   *  row), so the editor does not also close the file. Referentially stable. */
  onEscape?: () => boolean;
  /** A place to look at the file, not to work on it (the Outputs page): no edits, and its
   *  bar has the view's own controls and what sends the file out without a chat. */
  readOnly?: boolean;
  /** No chat belongs to this view: nothing in it writes to one (comments, review, attach). */
  noChat?: boolean;
  /** The owning chat tab runs a turn (FileEditorCore's prop of the same name). */
  turnRunning?: boolean;
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

/** Response shape from GET /workspace/file. */
interface FileResponse {
  content: string;
  encoding?: string;
  mime_type?: string;
  mimeType?: string;
  size?: number;
  name: string;
  path: string;
  readonly?: boolean;
  revision?: string;
}

/* ------------------------------------------------------------------ */
/*  Loading spinner                                                    */
/* ------------------------------------------------------------------ */

function LoadingFallback() {
  const { t } = useTranslation();
  return (
    <div className="flex-1 flex items-center justify-center text-[var(--color-text-secondary)]">
      <span className="material-symbols-outlined icon-md animate-spin mr-2">progress_activity</span>
      <span className="text-sm">{t('common.loading')}</span>
    </div>
  );
}

/** HTTP status of a failed api call. The api-service interceptor throws an
 *  ApiError carrying `.statusCode`; a raw axios error carries `.response.status`. */
function errorStatus(err: unknown): number | undefined {
  return (err as { statusCode?: number })?.statusCode ??
    (err as { response?: { status?: number } })?.response?.status;
}

/** PUT /workspace/file's answer when the file is not the one the edit was made on. */
function isChangedOnDisk(err: unknown): boolean {
  const { detail, message } = err as { detail?: string; message?: string };
  return (detail ?? message) === 'changed_on_disk';
}

/** Shown when the file is gone from its path (404): moved or deleted on disk. */
const FILE_GONE_MESSAGE = 'This file is no longer available — it may have been moved or deleted.';

/* ------------------------------------------------------------------ */
/*  FileViewer                                                         */
/* ------------------------------------------------------------------ */


function FileViewerImpl({
  initialFile,
  onClose,
  onAttachToChat,
  onSaveWithDiff,
  variant,
  onToggleMode,
  tabScopeKey,
  closeRequest,
  onDirtyChange,
  onViewChange,
  onEscape,
  readOnly = false,
  noChat = false,
  turnRunning,
}: FileViewerProps) {
  const { t } = useTranslation();
  const {
    tabs,
    activeTab,
    openTab,
    closeTab,
    closeAllTabs,
    showOnly,
    clearAll,
    switchTab,
    markDirty,
  } = useFileViewerTabs();
  // The panel shows exactly one file — the Canvas slice's — so it keeps exactly
  // one (super-canvas-fixing.md C1); the modal keeps its tab list.
  const single = variant === 'panel';
  const dropAll = single ? clearAll : closeAllTabs;

  /* ---- Per-tab content cache ---- */
  // Keeps fetched content keyed by filePath so we don't re-fetch on tab switch.
  const contentCache = useRef<
    Record<
      string,
      {
        content: string;
        encoding?: string;
        size: number;
        mimeType?: string;
        readonly?: boolean;
        /** Revision of the text the editor holds; a save is refused when the disk moved on. */
        revision?: string;
        /** What was on disk when a save was refused: what "save mine anyway" writes over. */
        conflictRevision?: string;
        /** Shown as the info card although its route has a renderer: a text route
         *  whose file is not text (the server's 415), or an image this system
         *  cannot draw (canvas-file-types.md P0 / P2). */
        asCard?: boolean;
        /** The file was written again: read its size again, and keep showing it. */
        stale?: boolean;
        /** The committed baseline is still loading (it loads after the content). */
        baselinePending?: boolean;
        committedContent?: string;
        /** PHYSICAL absolute path (from /workspace/file/meta, run_405d221c) — what
         *  the OS opener needs for Open-in-System-App / Reveal / Copy-Path. Only
         *  populated for the unsupported-file meta fetch; undefined elsewhere. */
        absolutePath?: string;
      }
    >
  >({}); // React 19 requires initial value

  /* ---- What the bar says about the file: its size, and what its renderer found ---- */
  const [fileInfo, setFileInfo] = useState<{ size: number }>({ size: 0 });
  // Kept with its file: a cached file's renderer reports before the size is set again.
  const [found, setFound] = useState<{ path: string; about?: string } | null>(null);

  /* ---- Content loading state for the active tab ---- */
  const [loadingContent, setLoadingContent] = useState(false);
  const [contentError, setContentError] = useState<string | null>(null);

  /* ---- Refetch nonce (bug #1: cache invalidation on rewrite) ---- */
  // Deleting a contentCache entry (a useRef) is invisible to React's effect deps,
  // so the fetch effect below (deps [filePath, viewType, …]) would NOT re-run on a
  // cache delete. Bumping this nonce is what actually forces the re-fetch.
  const [refetchNonce, setRefetchNonce] = useState(0);
  // A committed baseline that landed after the content (C5): re-render to pass it on.
  const [, setBaselineTick] = useState(0);

  /* ---- Unified close: closeSignal (run_f49d3ff3 R2) ---- */
  // A close request (the panel's closeRequest prop) closes the active file for
  // ALL viewTypes. For editor types (text/md/svg → FileEditorCore) the close MUST go
  // through FileEditorCore's existing unsaved-changes guard (handleCloseAttempt) — so
  // instead of calling handleCloseActive directly (which would silently no-op a dirty
  // tab, useFileViewerTabs:107), we bump this counter, passed to FileEditorCore, whose
  // effect runs its guarded close. For non-editor types (read-only, never dirty) the
  // header calls handleCloseActive directly. Gate-1 amendment 1: FileEditorCore is
  // rendered with key={filePath} (below), so a tab switch REMOUNTS it fresh — a stale
  // counter meant for tab A cannot fire on tab B (the new instance treats the current
  // value as its mount baseline and the >0/skip-mount guard in FileEditorCore ignores it).
  const [closeSignal, setCloseSignal] = useState(0);

  /* ---- workspaceId placeholder (FileEditorCore needs it) ---- */
  // The unified viewer does not depend on workspaceId for routing, but
  // FileEditorCore requires it for attach-to-chat. We pass '' as a
  // default; the parent can enrich initialFile if needed.
  const workspaceIdRef = useRef<string>('');

  /* -------------------------------------------------------------- */
  /*  Open initial file when prop changes                            */
  /* -------------------------------------------------------------- */

  const prevInitialFileRef = useRef<string | undefined>(undefined);

  // Chat-tab scope change → clear the internal tab list so tab A's open files
  // don't linger as tabs in tab B (the bleed the old key={activeTabId} remount
  // guarded). Done WITHOUT a remount, so the panel's width-reveal animation +
  // the content cache survive a tab switch (run_0fb40bbc). Reset
  // prevInitialFileRef too, so the incoming tab's initialFile re-opens even if
  // its path matches what the previous tab last showed. Skip the very first
  // render (prev undefined→first key) so a freshly-opened Canvas isn't wiped.
  const prevScopeRef = useRef<string | undefined>(tabScopeKey);
  useEffect(() => {
    if (prevScopeRef.current !== undefined && tabScopeKey !== prevScopeRef.current) {
      dropAll();
      prevInitialFileRef.current = undefined;
    }
    prevScopeRef.current = tabScopeKey;
  }, [tabScopeKey, dropAll]);

  useEffect(() => {
    if (!initialFile) {
      // initialFile cleared (e.g. Canvas file nulled while the panel stays open
      // because it was manually opened) → close the stale surface instead of
      // leaving the last file rendered (Gate-2 HIGH). Guard on prev so we only
      // clear on the null TRANSITION, not on every render while already empty.
      if (prevInitialFileRef.current !== undefined) {
        prevInitialFileRef.current = undefined;
        dropAll();
      }
      // Read again when it comes back, as after another file: the editor that just went may
      // still be saving into this entry, and a new editor's text would not be the entry's.
      if (single) for (const p of Object.keys(contentCache.current)) delete contentCache.current[p];
      return;
    }
    if (prevInitialFileRef.current === initialFile.filePath) return;
    prevInitialFileRef.current = initialFile.filePath;
    // Capture workspaceId for FileEditorCore's attach-to-chat
    if (initialFile.workspaceId) {
      workspaceIdRef.current = initialFile.workspaceId;
    }
    if (single) {
      // One file shown, one file cached: a file opened again later is re-read
      // (~10 ms), which also picks up an outside edit made meanwhile.
      for (const p of Object.keys(contentCache.current)) {
        if (p !== initialFile.filePath) delete contentCache.current[p];
      }
    }
    (single ? showOnly : openTab)(initialFile.filePath, initialFile.fileName, initialFile.gitStatus);
  }, [initialFile, openTab, showOnly, single, dropAll]);

  /* -------------------------------------------------------------- */
  /*  Fetch content for active tab                                   */
  /* -------------------------------------------------------------- */

  useEffect(() => {
    if (!activeTab) return;

    // Already cached
    const shownNow = contentCache.current[activeTab.filePath];
    if (shownNow && !shownNow.stale) {
      const cached = contentCache.current[activeTab.filePath];
      setFileInfo({ size: cached.size });
      setContentError(null);
      return;
    }

    let cancelled = false;

    async function fetchFileContent(tab: FileTab) {
      // an HTML page or a picture that was written again stays up: it loads itself again, in place
      setLoadingContent(!shownNow);
      setContentError(null);

      try {
        if ((isBinaryType(tab.viewType) && tab.viewType !== 'unsupported') || tab.viewType === 'html-preview') {
          // Media (image/pdf/video/audio) and the HTML page STREAM from /workspace/file/raw inside
          // their renderers (Cycle C, run_b454ce39) — we no longer pull the whole
          // file as base64-in-JSON (+33% over the wire, a decoded copy pinned in
          // this cache until tab close). Fetch metadata ONLY (the size in the bar, a 404 or 413);
          // the renderer builds its own raw URL from filePath. (video/audio already
          // ignored the base64 content — this stops fetching it for them too.)
          try {
            const resp = await api.get<{ size: number; mime_type: string; absolute_path?: string }>(
              '/workspace/file/meta',
              { params: { path: tab.filePath } },
            );
            if (cancelled) return;
            contentCache.current[tab.filePath] = {
              content: '',
              size: resp.data.size ?? 0,
              mimeType: resp.data.mime_type,
              absolutePath: resp.data.absolute_path,
            };
            setFileInfo({ size: resp.data.size ?? 0 });
          } catch (err) {
            if (cancelled) return;
            // /meta 413s an oversized file (>50 MB) — preserve the friendly
            // "too large, open locally" message the base64 path used to show,
            // instead of silently mounting a renderer that fails to stream.
            const status = errorStatus(err);
            if (status === 413) {
              const detail = (err as { detail?: string })?.detail ??
                (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
              setContentError(detail || t('ui.FileViewer.tooLarge'));
              return;
            }
            // 404: the file is gone. Mounting the renderer would only fail to stream,
            // and an image's onError then shows the "type not supported" card — a
            // wrong reason for a file that was moved or deleted.
            if (status === 404) {
              setContentError(FILE_GONE_MESSAGE);
              return;
            }
            // Other metadata errors are best-effort — the renderer still streams via raw URL.
            contentCache.current[tab.filePath] = { content: '', size: 0 };
            setFileInfo({ size: 0 });
          }
        } else if (tab.viewType === 'unsupported') {
          // Unsupported — metadata only
          try {
            const resp = await api.get<{ size: number; mime_type: string; absolute_path?: string }>(
              '/workspace/file/meta',
              { params: { path: tab.filePath } },
            );
            if (cancelled) return;
            contentCache.current[tab.filePath] = {
              content: '',
              size: resp.data.size ?? 0,
              mimeType: resp.data.mime_type,
              absolutePath: resp.data.absolute_path,
            };
            setFileInfo({ size: resp.data.size ?? 0 });
          } catch (err) {
            // Metadata fetch is best-effort for unsupported files, except a 404:
            // the file is gone, so the card's "open it in its app" would mislead.
            if (cancelled) return;
            if (errorStatus(err) === 404) {
              setContentError(FILE_GONE_MESSAGE);
              return;
            }
            contentCache.current[tab.filePath] = { content: '', size: 0 };
            setFileInfo({ size: 0 });
          }
        } else {
          // Text / markdown / svg / csv — text fetch. When THIS tab is the
          // opened file AND it carries a sessionId (run_c014a4f3, an EXTERNAL
          // Canvas-surfaced row), pass session_id so the render gate allows the
          // outside-$HOME path (read-only). Internal files omit it → home-only guard.
          const renderSessionId =
            initialFile && tab.filePath === initialFile.filePath
              ? initialFile.sessionId
              : undefined;
          // The committed baseline (for the diff) and the file load IN PARALLEL
          // (super-canvas-fixing.md C5): `git show` takes ~120 ms against ~10 ms for
          // the file, and the content must not wait for it. When THIS tab is the
          // opened file AND it carries a baseRef (a source-final row's `<sha>^`,
          // run_030dc98e), diff against that pre-run parent instead of HEAD. Only
          // the initialFile's own path uses its baseRef; other tabs keep HEAD.
          const isOpened = !!initialFile && tab.filePath === initialFile.filePath;
          const baseline: Promise<string | undefined> = isEditableType(tab.viewType)
            ? api.get<{ content: string }>('/workspace/file/committed', {
                params: { path: tab.filePath, ...(isOpened && initialFile!.baseRef ? { ref: initialFile!.baseRef } : {}) },
              }).then((r) => r.data.content, () => undefined) // new/untracked: no baseline
            : Promise.resolve(undefined);
          // text_only: this route can only show text, so a file that is not text
          // comes back as 415 after an 8 KB sniff instead of its base64 body
          // (canvas-file-types.md P0) — handled in the catch below.
          const resp = await api.get<FileResponse>('/workspace/file', {
            params: { path: tab.filePath, text_only: 1, ...(renderSessionId ? { session_id: renderSessionId } : {}) },
          });
          if (cancelled) return;

          const d = resp.data;
          // A file opened ON its diff (autoDiff) needs the baseline to show anything,
          // so it waits for it; every other open renders now.
          const waitForBaseline = isOpened && !!initialFile!.autoDiff && isEditableType(tab.viewType);
          const committedContent = waitForBaseline ? await baseline : undefined;
          if (cancelled) return;
          contentCache.current[tab.filePath] = {
            content: d.content,
            encoding: d.encoding ?? 'utf-8',
            size: d.size ?? new TextEncoder().encode(d.content).length,
            readonly: d.readonly,
            revision: d.revision,
            committedContent,
            baselinePending: !waitForBaseline && isEditableType(tab.viewType),
          };
          if (!waitForBaseline && isEditableType(tab.viewType)) {
            const path = tab.filePath;
            void baseline.then((c) => {
              const entry = contentCache.current[path];
              if (cancelled || !entry) return;
              entry.committedContent = c;
              entry.baselinePending = false;
              setBaselineTick((n) => n + 1);
            });
          }
          setFileInfo({ size: d.size ?? new TextEncoder().encode(d.content).length });
        }
      } catch (err) {
        if (cancelled) return;
        // The api-service interceptor throws an ApiError carrying `.statusCode`
        // (NOT `.response.status` — axios's shape is normalized away before it
        // reaches here). Read statusCode so status-specific handling actually
        // fires (the old `.response?.status` was always undefined for an
        // ApiError → the 413 branch below was dead, run_7f6539b5).
        const status = errorStatus(err);
        // #4: the backend stat-gates at 50 MB and returns HTTP 413 BEFORE reading
        // the file (workspace_api.get_workspace_file) — so an oversized binary never
        // streams a huge base64 into memory. Surface that as a helpful "open locally"
        // message rather than a raw axios error string.
        if (status === 413) {
          // ApiError exposes the backend detail via a `.detail` getter
          // (response.detail) — NOT `.response.data.detail` (axios's shape is
          // gone by here, so the old read was always undefined → generic
          // fallback only, run_7f6539b5 Gate-2 MED).
          const detail = (err as { detail?: string })?.detail;
          setContentError(detail || t('ui.FileViewer.tooLarge'));
          return;
        }
        // 404: the file is gone (deleted on disk / moved). A filesystem/CLI delete
        // does NOT emit a swarm:file-changed event, so the friendly deleted-notice
        // (see the swarm:file-changed listener below) never fires — the fetch just
        // 404s and the raw interceptor string ("Resource not found") is useless to
        // the user. Show a friendly, actionable notice locally (NOT by editing the
        // shared api.ts 404 interceptor, which 9 other callers depend on).
        if (status === 404) {
          setContentError(FILE_GONE_MESSAGE);
          return;
        }
        // 415: not text (an unlisted binary). Show the info card, never the editor:
        // the editor would show base64 and Save would overwrite the file (P0 B3).
        if (status === 415) {
          let size = 0;
          let absolutePath: string | undefined;
          try {
            const m = await api.get<{ size: number; absolute_path?: string }>('/workspace/file/meta', { params: { path: tab.filePath } });
            size = m.data.size ?? 0;
            absolutePath = m.data.absolute_path;
          } catch { /* best effort, the card works without it */ }
          if (cancelled) return;
          contentCache.current[tab.filePath] = { content: '', size, asCard: true, absolutePath };
          setFileInfo({ size: size });
          return;
        }
        const msg = err instanceof Error ? err.message : 'Failed to load file';
        setContentError(msg);
      } finally {
        if (!cancelled) setLoadingContent(false);
      }
    }

    fetchFileContent(activeTab);
    return () => {
      cancelled = true;
    };
    // refetchNonce forces a re-run when the open file is rewritten (bug #1) —
    // deleting the cache ref alone is invisible to React's deps.
  }, [activeTab?.filePath, activeTab?.viewType, refetchNonce]); // eslint-disable-line react-hooks/exhaustive-deps

  /** The active HTML page or picture is read again without being taken down; false for another type. */
  const activeType = activeTab?.viewType;
  const markStale = useCallback((path: string): boolean => {
    const entry = contentCache.current[path];
    if ((activeType !== 'html-preview' && activeType !== 'image') || !entry || entry.asCard) return false;
    entry.stale = true;
    return true;
  }, [activeType]);

  /* -------------------------------------------------------------- */
  /*  Auto-refresh on rewrite (bug #1, run_a400d951)                 */
  /* -------------------------------------------------------------- */
  // When the agent RE-WRITES a file already open here, the per-filePath
  // contentCache would otherwise serve STALE content forever (the fetch effect's
  // deps don't change on a re-open, and openTab dedups a same-path re-open). We
  // listen for the unified swarm:file-changed and invalidate the matching cache
  // entr(y|ies), then bump refetchNonce to re-run the fetch for the active tab.
  //
  // Scope (Gate-1): text/markdown/svg delegate to FileEditorCore, which has its
  // OWN swarm:file-changed listener (FileEditorCore.tsx:680) that refetches +
  // highlights changed lines while protecting unsaved edits. Handling those here
  // too would double-fetch and fight that logic — so we SKIP them and only act on
  // FileViewer's own contentCache renderers (image/pdf/video/audio/csv/html/unsupported).
  useEffect(() => {
    const handler = (e: Event) => {
      const detail = (e as CustomEvent<{ path: string; operation?: string }>).detail;
      const changedPath = detail?.path;
      if (!changedPath) return;
      // G1 (run_5a7be540): a DELETE of the file open here → don't keep showing stale
      // content (or spin forever trying to refetch a gone file). Drop its cache and
      // surface a clear "deleted" notice. Anchored match (exact / event-abs endsWith
      // stored-rel), never bare basename. Non-active matches are just cache-dropped.
      if (detail?.operation === 'deleted') {
        const isActiveMatch =
          activeTab != null &&
          (changedPath === activeTab.filePath || changedPath.endsWith(`/${activeTab.filePath}`));
        for (const cp of Object.keys(contentCache.current)) {
          if (cp === changedPath || changedPath.endsWith(`/${cp}`)) delete contentCache.current[cp];
        }
        if (isActiveMatch) {
          setContentError(t('ui.FileViewer.fileDeleted'));
          // Clear the dirty flag: the file is gone from disk, so its unsaved buffer
          // can't be saved anywhere. Without this, closeTab no-ops on the dirty guard
          // and a multi-tab panel leaves the dead tab stuck open (run_7f6539b5 Gate-2
          // LOW; single-tab was masked by the tabs.length<=1 → onClose fallback).
          markDirty(activeTab.id, false);
        }
        return;
      }
      // The ACTIVE tab, if it's a FileEditorCore type (text/md/svg), self-refreshes
      // via FileEditorCore's own listener — AND its cache entry must NOT be deleted
      // here: FileViewer renders <LoadingFallback> on a cache miss (renderActiveContent
      // `if (!cached)`), which would unmount FileEditorCore into a spinner and kill
      // its in-place refresh. So we leave that one entry alone.
      const activeIsEditorCoreType =
        activeTab != null &&
        (activeTab.viewType === 'text' ||
          activeTab.viewType === 'markdown' ||
          activeTab.viewType === 'svg');
      // Match mirrors FileEditorCore:648 EXACTLY (asymmetric): exact, or the
      // event's (absolute) path ends with the cached (workspace-relative) path.
      // Gate-2 HIGH: an earlier bidirectional form also tested
      // `cachedPath.endsWith('/'+changedPath)`, which FALSE-MATCHES a shorter
      // changedPath ('deep/foo.ts') against an unrelated longer cachedPath
      // ('x/deep/foo.ts') — deleting the wrong file's cache. swarm:file-changed
      // emits RESOLVED ABSOLUTE paths (streaming_orchestrator), so the asymmetric
      // form is sufficient and collision-free.
      const matches = (cachedPath: string) =>
        changedPath === cachedPath || changedPath.endsWith(`/${cachedPath}`);
      // Invalidate ALL matching cache entries (not just the active tab) so a
      // background tab is fresh when switched to (the filePath-dep change on switch
      // triggers its own refetch). EXCEPT the active FileEditorCore-type entry (above).
      let activeMatched = false;
      for (const cachedPath of Object.keys(contentCache.current)) {
        if (!matches(cachedPath)) continue;
        const isActive = cachedPath === activeTab?.filePath;
        if (isActive) {
          activeMatched = true;
          if (activeIsEditorCoreType) continue; // keep it — FileEditorCore refreshes in place
          if (markStale(cachedPath)) continue; // HtmlRenderer reloads in place
        }
        delete contentCache.current[cachedPath];
      }
      // Only the ACTIVE tab is mounted, so only its refetch needs forcing — and only
      // for FileViewer's own contentCache renderers (not the FileEditorCore types).
      if (activeMatched && activeTab && !activeIsEditorCoreType) {
        setRefetchNonce((n) => n + 1);
      }
    };
    // D1 (run_5d9178bf): subscribe via the single fileChangedBroker (was a raw
    // window listener). handler signature unchanged — broker forwards the event.
    return subscribeFileChanged(handler);
  }, [activeTab?.filePath, activeTab?.viewType, markStale, t]);

  /* -------------------------------------------------------------- */
  /*  Save handler for text-editable files                           */
  /* -------------------------------------------------------------- */

  // The entry the mounted editor was given, held by its save: an editor that is being taken
  // away saves what is left in it, and by then the cache may hold another file's entry only.
  // Looked up then, the revision would be "no file", which passes for a deleted one.
  const shown = activeTab ? contentCache.current[activeTab.filePath] : undefined;

  /* ---- the chat's versions of the file, and what the last turn did to it ---- */
  const ofChat = useCommentSession();
  const chatSession = noChat ? null : ofChat;
  const shownPath = activeTab?.filePath;
  const review = useFileReview({
    session: chatSession,
    path: shownPath,
    running: !!turnRunning,
    open: (path) => {
      if (shownPath && sameFile(shownPath, path)) return;
      document.dispatchEvent(new CustomEvent(OPEN_FILE_EVENT, { detail: { path, ...(tabScopeKey && { tabId: tabScopeKey }) } }));
    },
  });
  const reread = review?.reread;
  const handleSave = useCallback(
    async (content: string, opts?: { overwrite?: boolean; expected?: string }): Promise<string | undefined> => {
      if (!activeTab) return undefined;
      const cached = shown;
      // a page's words are changed in a text that was read for it, with its own line ends and revision
      const read = opts?.expected ?? cached?.revision;
      const expected = opts?.overwrite ? cached?.conflictRevision ?? read : read;
      let response;
      try {
        response = await api.put<{ revision?: string }>(
          '/workspace/file',
          { content, expected_revision: expected ?? '', ...(opts?.expected !== undefined && { exact: true }) },
          // the chat's: the save is a version of the file, the person's
          { params: { path: activeTab.filePath, ...(chatSession && { session_id: chatSession }) } },
        );
      } catch (error) {
        if (errorStatus(error) !== 409 || !isChangedOnDisk(error)) throw error;
        // `revision` stays: only an explicit "save mine anyway" may write over what is
        // there now, never the next press of Save. "" is the revision of no file.
        let gone = false;
        let found: string | undefined;
        try {
          found = (await api.get<FileResponse>('/workspace/file', {
            params: { path: activeTab.filePath, text_only: 1 },
          })).data.revision;
        } catch (readError) {
          gone = errorStatus(readError) === 404;
          if (gone) found = '';
        }
        if (cached) cached.conflictRevision = found;
        throw new SaveConflict(gone);
      }
      // Update cache with new content and the server-confirmed revision.
      if (cached) {
        // the entry of a page holds no text, and so no revision: it is loaded again instead
        if (opts?.expected === undefined) {
          cached.content = content;
          cached.revision = response.data.revision ?? cached.revision;
        }
        cached.size = new TextEncoder().encode(content).length;
        cached.conflictRevision = undefined;
      }
      markDirty(activeTab.id, false);
      reread?.();
      return response.data.revision;
    },
    [activeTab, shown, markDirty, chatSession, reread],
  );

  const activePath = activeTab?.filePath;
  // Text and revision move together: an entry with one version's text and another's
  // revision would let a later save of the old text pass the check.
  const handleDiskRead = useCallback((content: string, revision: string | undefined) => {
    const cached = activePath ? contentCache.current[activePath] : undefined;
    if (!cached) return;
    cached.content = content;
    cached.size = new TextEncoder().encode(content).length;
    cached.revision = revision;
    cached.conflictRevision = undefined;
  }, [activePath]);

  /* -------------------------------------------------------------- */
  /*  Close handler (called by tab bar and editor)                   */
  /* -------------------------------------------------------------- */

  const handleCloseTab = useCallback(
    (tabId: string) => {
      closeTab(tabId);
      // Remove cached content
      const tab = tabs.find((t) => t.id === tabId);
      if (tab) {
        delete contentCache.current[tab.filePath];
      }
      // If no tabs remain, close the viewer entirely
      if (tabs.length <= 1) {
        onClose();
      }
    },
    [closeTab, tabs, onClose],
  );

  /** Manual refresh (bug #2): re-load the active file from disk. Non-editor
   *  renderers (pdf/html/image/video/audio/csv/unsupported) build their src/file
   *  from the STABLE filePath, so bumping refetchNonce alone only re-runs the /meta
   *  fetch effect — the renderer's URL is unchanged and would NOT re-request. So we
   *  ALSO drop the active tab's contentCache entry and let the reload token (=nonce)
   *  change the renderer's React key, forcing a remount + re-fetch (an HTML page stays
   *  mounted and loads again where it was, HtmlRenderer's `reload`). FileEditorCore
   *  types (text/md/svg) have their own Reload button + self-refresh listener and are
   *  keyed on filePath only (unaffected by the token). */
  const handleRefreshActive = useCallback(() => {
    if (!activeTab) return;
    if (!markStale(activeTab.filePath)) delete contentCache.current[activeTab.filePath];
    setRefetchNonce((n) => n + 1);
  }, [activeTab, markStale]);

  const shownPathRef = useRef(shownPath);
  shownPathRef.current = shownPath;
  /** Words changed in a page (HtmlRenderer): saved with the line ends they were read with, then the page loads again where it was. */
  const savePage = useCallback(async (content: string, opts: { expected: string; overwrite?: boolean }) => {
    const revision = await handleSave(content, opts);
    if (activeTab && shownPathRef.current === activeTab.filePath) handleRefreshActive();
    return revision;
  }, [handleSave, activeTab, handleRefreshActive]);

  // A turn can write the file without a word to the app (a program it ran): what is shown is
  // read again when the turn's version is another one than that. Text knows its revision; of
  // the other types it is only known whether they were loaded again since the turn began.
  const loads = useRef({ running: !!turnRunning, nonce: refetchNonce, newest: '' });
  const newest = review?.fresh ? review.file?.versions[0]?.id : undefined;
  useEffect(() => {
    const was = loads.current;
    if (turnRunning && !was.running) loads.current = { ...was, running: true, nonce: refetchNonce };
    if (!shownPath || newest === undefined) return;
    const of = `${shownPath} ${newest}`;
    const moved = was.running && was.newest.startsWith(`${shownPath} `) && was.newest !== of;
    loads.current = { running: false, nonce: refetchNonce, newest: of };
    const entry = contentCache.current[shownPath];
    if (!entry || entry.revision !== undefined || !moved || was.nonce !== refetchNonce) return;
    handleRefreshActive();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- when the turn's list came, not on a reload
  }, [turnRunning, newest, shownPath]);
  // Text is compared once with each list, when both are there: what it is read again as may be
  // newer than the list, and comparing that again would read it for good.
  const [behind, setBehind] = useState<{ path: string } | null>(null);
  const compared = useRef<FileVersions | null>(null);
  const list = review?.fresh ? review.file : null;
  useEffect(() => {
    if (!list || !shownPath || !activeTab || compared.current === list || shown?.revision === undefined) return;
    compared.current = list;
    if (!list.revision || shown.revision === list.revision || activeTab.isDirty) return;
    if (activeTab.viewType === 'csv') handleRefreshActive();
    else setBehind({ path: shownPath });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per list
  }, [list, shownPath, shown]);

  /* ---- Escape: what is open in the file's own place first ---- */
  const reviewRef = useRef(review);
  reviewRef.current = review;
  const leaveVersion = useCallback((): boolean => {
    const r = reviewRef.current;
    if (!r?.seeing) return false;
    r.focusMenu.current = true;
    r.see(null);
    return true;
  }, []);
  // the editor asks here before it closes the file; for the rest see useReviewEscape
  const escapeHere = useCallback(() => leaveVersion() || (reviewRef.current?.escape.current?.() ?? false) || (onEscape?.() ?? false), [leaveVersion, onEscape]);

  /** Attach a file to the chat: the caller's handler when given (modal / single-
   *  instance), else the decoupled swarm:attach-file window event ChatPage listens
   *  to (the Canvas passes no handler). One builder for the editor, the bar
   *  and the unsupported renderer (super-canvas-fixing.md C3). */
  const attachFile = useCallback((path: string, name: string) => {
    const item: FileTreeItem = {
      id: path,
      name,
      type: 'file',
      path,
      workspaceId: workspaceIdRef.current,
      workspaceName: '',
    };
    if (onAttachToChat) onAttachToChat(item);
    else window.dispatchEvent(new CustomEvent('swarm:attach-file', { detail: item }));
  }, [onAttachToChat]);
  const attachForEditor = useCallback(
    (item: FileTreeItem) => attachFile(item.path, item.name),
    [attachFile],
  );

  /** Close the active tab (used by FileEditorCore's onClose). */
  const handleCloseActive = useCallback(() => {
    if (activeTab) {
      handleCloseTab(activeTab.id);
    } else {
      onClose();
    }
  }, [activeTab, handleCloseTab, onClose]);

  /* -------------------------------------------------------------- */
  /*  Dirty tracking: the editor reports it (marks tab dirty)        */
  /* -------------------------------------------------------------- */

  // The editor decides dirtiness against its own saved baseline, which a save or a
  // reload from disk moves. Comparing against contentCache here instead would turn
  // every agent rewrite of an open file into an "unsaved edit".
  const handleEditorDirty = useCallback(
    (dirty: boolean) => {
      if (!activeTab) return;
      markDirty(activeTab.id, dirty);
    },
    [activeTab, markDirty],
  );

  /* -------------------------------------------------------------- */
  /*  What a renderer found out about its file                       */
  /* -------------------------------------------------------------- */

  const handleStatusInfo = useCallback((info: { dimensions?: string; rowColCount?: string }) => {
    if (activePath) setFound({ path: activePath, about: info.dimensions ?? info.rowColCount });
  }, [activePath]);

  /* -------------------------------------------------------------- */
  /*  Render the appropriate component for the active tab            */
  /* -------------------------------------------------------------- */

  const canvasShown = useContext(CanvasShown);
  const seeing = review?.seeing;
  useEscape(!!seeing && canvasShown, leaveVersion, review?.area, { lasting: true, fromPage: () => true });
  const versionView = seeing && activeTab && review ? (
    <VersionView
      key={seeing.id}
      review={review}
      version={seeing}
      viewType={contentCache.current[activeTab.filePath]?.asCard ? 'unsupported' : activeTab.viewType}
      fileName={activeTab.fileName}
      unsaved={!!activeTab.isDirty}
      readOnly={readOnly || !!shown?.readonly}
      onRestored={() => { review.see(null); review.endRound(); handleRefreshActive(); review.reread(); }}
    />
  ) : null;

  function renderActiveContent() {
    if (!activeTab) {
      return (
        <div className="flex-1 flex items-center justify-center text-[var(--color-text-secondary)] text-sm">
          {t('ui.FileViewer.noFileOpen')}
        </div>
      );
    }

    if (loadingContent) {
      return <LoadingFallback />;
    }

    if (contentError) {
      return (
        <div className="flex-1 flex flex-col items-center justify-center gap-3 text-[var(--color-text-secondary)]">
          <span className="material-symbols-outlined icon-lg text-red-400">error</span>
          <span className="text-sm">{contentError}</span>
        </div>
      );
    }

    const cached = contentCache.current[activeTab.filePath];
    if (!cached) return <LoadingFallback />;

    const { filePath, fileName, gitStatus } = activeTab;
    // A file whose renderer cannot show it (binary behind a text route, an image
    // this system cannot decode) is shown as the info card.
    const viewType = cached.asCard ? 'unsupported' : activeTab.viewType;

    // --- Text / Markdown / SVG: delegate to existing FileEditorCore ---
    if (viewType === 'text' || viewType === 'markdown' || viewType === 'svg') {
      return (
        <FileEditorCore
          key={filePath}
          filePath={filePath}
          fileName={fileName}
          workspaceId={workspaceIdRef.current}
          initialContent={cached.content}
          committedContent={cached.committedContent}
          baselinePending={cached.baselinePending}
          onSave={handleSave}
          onDiskRead={handleDiskRead}
          onClose={handleCloseActive}
          gitStatus={gitStatus}
          onAttachToChat={noChat ? undefined : attachForEditor}
          noChat={noChat}
          readonly={cached.readonly || readOnly}
          // Auto-show the diff on open ONLY when we actually have a committed
          // (HEAD) baseline to diff against. Without one — an untracked file, or
          // a path git couldn't resolve — forcing the diff view would render an
          // empty/misleading "no changes" panel (originalContent === content).
          // Fail-soft to the normal edit view instead. (#6 fix)
          initialShowDiff={
            !!initialFile?.autoDiff &&
            initialFile.filePath === filePath &&
            !!cached.committedContent
          }
          variant={variant}
          onToggleMode={onToggleMode}
          onSaveWithDiff={onSaveWithDiff}
          onDirtyChange={handleEditorDirty}
          // R2: the unified file-chrome header (panel) owns close. In panel variant
          // FileEditorCore suppresses its OWN filename+close (keeps its control cluster),
          // and the header's close bumps closeSignal → FileEditorCore runs its existing
          // guarded close (handleCloseAttempt), so the unsaved-changes dialog is preserved.
          closeSignal={closeSignal}
          onViewChange={onViewChange}
          onEscape={escapeHere}
          turnRunning={turnRunning}
          behind={behind?.path === filePath ? behind : null}
          bar={<VersionsMenu />}
          over={versionView}
        />
      );
    }

    // --- Non-text types: lazy-loaded renderers ---
    const rendererProps = {
      filePath,
      fileName,
      content: cached.content,
      encoding: (cached.encoding ?? 'base64') as 'utf-8' | 'base64',
      mimeType: cached.mimeType ?? 'application/octet-stream',
      fileSize: cached.size,
      onStatusInfo: handleStatusInfo,
      // Physical absolute path for OS-level actions (open/reveal/copy). Common to
      // ALL renderers (run_405d221c) — Unsupported uses it today; any future
      // renderer that adds an "open locally" action inherits it for free.
      absolutePath: cached.absolutePath,
    };

    // Reload token (bug #2): a manual refresh bumps refetchNonce, which we fold into
    // each non-editor renderer's key so the subtree REMOUNTS and re-requests its raw
    // URL (the URL is built from the stable filePath, so without a key change a nonce
    // bump would be a no-op refresh for pdf/html/image/video/audio). Keyed per-file so
    // a tab switch still remounts cleanly; the `:${refetchNonce}` suffix adds refresh.
    const rKey = `${filePath}:${refetchNonce}`;
    return (
      <Suspense fallback={<LoadingFallback />}>
        {viewType === 'image' && (
          <ImageRenderer
            // as the HTML page: a rewrite keeps its zoom, its comment mode and an open box
            key={`${tabScopeKey ?? ''}:${filePath}`}
            reload={refetchNonce}
            {...rendererProps}
            // Capability, not platform guessing (P2): heic/tiff draw on macOS
            // WebKit; where the image cannot be decoded, show the info card.
            onUnsupported={() => {
              const entry = contentCache.current[filePath];
              if (entry && !entry.asCard) { entry.asCard = true; setBaselineTick((n) => n + 1); }
            }}
          />
        )}
        {viewType === 'pdf' && <PdfRenderer key={rKey} {...rendererProps} />}
        {viewType === 'html-preview' && (
          <HtmlRenderer
            // not rKey: a rewrite must not take its place, its comment mode or an open box;
            // but another chat's view of the same page has its own
            key={`${tabScopeKey ?? ''}:${filePath}`}
            reload={refetchNonce}
            onEscape={escapeHere}
            onViewChange={onViewChange}
            onSave={readOnly || noChat ? undefined : savePage}
            turnRunning={turnRunning}
            {...rendererProps}
            sessionId={initialFile && initialFile.filePath === filePath ? initialFile.sessionId : undefined}
          />
        )}
        {viewType === 'video' && <VideoRenderer key={rKey} {...rendererProps} />}
        {viewType === 'audio' && <AudioRenderer key={rKey} {...rendererProps} />}
        {viewType === 'csv' && <CsvRenderer key={rKey} {...rendererProps} />}
        {viewType === 'office' && (
          <OfficeRenderer
            key={rKey}
            filePath={filePath}
            fileName={fileName}
            fileSize={cached.size}
            absolutePath={cached.absolutePath}
            sessionId={initialFile && initialFile.filePath === filePath ? initialFile.sessionId : undefined}
            onAttachToChat={(path: string) => attachFile(path, fileName)}
          />
        )}
        {viewType === 'unsupported' && (
          <UnsupportedRenderer
            key={rKey}
            {...rendererProps}
            onAttachToChat={(path: string) => attachFile(path, fileName)}
          />
        )}
      </Suspense>
    );
  }

  /* -------------------------------------------------------------- */
  /*  Layout                                                         */
  /* -------------------------------------------------------------- */

  // The types FileEditorCore shows (exactly those of renderActiveContent, not
  // isEditableType: csv has its own renderer).
  // The type actually shown: a text route whose file turned out binary (415) is the
  // info card, so it has no editor (no own bar, no guarded editor close).
  const shownType = activeTab == null ? null
    : contentCache.current[activeTab.filePath]?.asCard ? 'unsupported' : activeTab.viewType;
  const hasOwnBar = shownType === 'text' || shownType === 'markdown' || shownType === 'svg';

  // Editor types (FileEditorCore) are the ONLY ones that can be dirty; their close
  // must run FileEditorCore's unsaved-guard. Non-editor renderers are read-only.
  const isEditorType = hasOwnBar;

  // The ONE close affordance (run_f49d3ff3 R2, panel variant). Editor type → delegate
  // to FileEditorCore's guarded close via closeSignal; non-editor → close directly.
  const handleUnifiedClose = useCallback(() => {
    // Editor types delegate to FileEditorCore's guarded close via closeSignal —
    // BUT only when FileEditorCore is actually mounted. In the contentError state
    // renderActiveContent() returns an error placeholder and does NOT mount
    // FileEditorCore, so the sole closeSignal consumer is absent and the bump is a
    // no-op → the dead tab could never be closed (run_7f6539b5). A tab in
    // contentError has no live editor and thus no unsaved edits to guard, so close
    // it DIRECTLY. Non-error editor tab → keep the guarded path (unsaved dialog).
    if (isEditorType && !contentError) setCloseSignal((n) => n + 1);
    else handleCloseActive();
  }, [isEditorType, contentError, handleCloseActive]);

  // A close request from the panel: a change of the counter after mount runs the
  // same close (the mount value is the baseline, so a remount never closes).
  const closeRequestRef = useRef(closeRequest);
  useEffect(() => {
    if (closeRequest === undefined || closeRequest === closeRequestRef.current) return;
    closeRequestRef.current = closeRequest;
    handleUnifiedClose();
  }, [closeRequest, handleUnifiedClose]);

  const activeDirty = !!activeTab?.isDirty;
  useEffect(() => { onDirtyChange?.(activeDirty); }, [activeDirty, onDirtyChange]);

  // The Outputs page is no chat either: its message box is behind it.
  const sentFrom = initialFile?.filePath === activePath ? initialFile?.sessionId : undefined;
  const sendOutView = useMemo(() => ({ sessionId: sentFrom, noChat: noChat || readOnly, attach: attachFile }), [sentFrom, noChat, readOnly, attachFile]);

  // Every type has the one bar; the text editor draws it itself (its Save, its comments).
  const withBar = (content: ReactNode) => {
    if (!activeTab || loadingContent || contentError || hasOwnBar) return content;
    const { filePath, fileName } = activeTab;
    return (
      <ViewerBarHost
        info={versionView ? '' : [found?.path === activePath && found?.about, fileInfo.size > 0 && formatFileSize(fileInfo.size)].filter(Boolean).join(' · ')}
        comments={readOnly || noChat ? undefined : <SessionCommentsTray className="canvas-bar-comments editor-float-group" />}
        common={
          <>
            {/* a renderer reloads on an agent write, not on an edit made elsewhere */}
            {!readOnly && !versionView && <BarButton icon="refresh" title={t('ui.FileEditorCore.reloadFromDisk')} onClick={handleRefreshActive} testId="bar-refresh" />}
            <VersionsMenu />
            {!versionView && <SendOut key={filePath} filePath={filePath} fileName={fileName} />}
          </>
        }
        over={versionView}
      >
        <CanvasShown.Provider value={canvasShown && !versionView}>{content}</CanvasShown.Provider>
      </ViewerBarHost>
    );
  };

  return (
    <div className="flex flex-col h-full bg-[var(--color-bg)] text-[var(--color-text)]">
      {/* Tab bar — the Canvas OUTPUTS list is the file selector in panel variant,
          so the redundant horizontal tab strip is only for the modal variant.
          (v6 Canvas redesign, run_09431085.) */}
      {variant === 'modal' && (
        <FileViewerTabBar
          tabs={tabs}
          activeTabId={activeTab?.id ?? null}
          onSwitch={switchTab}
          onClose={handleCloseTab}
        />
      )}

      {/* Panel: no file header (Super Canvas, docs/design/super-canvas.md). The
          Canvas list says which file is shown, the editor's own controls float at
          its bottom, and a non-editor file's refresh / send out are in its bar. */}

      {/* Renderer area */}
      <div
        ref={review?.area}
        className="flex-1 min-h-0 overflow-hidden"
      >
        <ReviewContext.Provider value={review}>
          <SendOutView.Provider value={sendOutView}>{withBar(renderActiveContent())}</SendOutView.Provider>
        </ReviewContext.Provider>
      </div>

    </div>
  );
}

// LOAD-BEARING memo (run_4b67c510): during a Canvas resize DRAG, the parent
// FileViewerPanel calls setWidth once per animation frame (rAF-throttled). Without
// this memo, each of those re-renders reconciles the entire FileViewer subtree
// (FileEditorCore ~1847 lines + xterm + HTML iframe renderers) every frame, causing
// visible drag jank with a large file / HTML artifact open. All props from the
// FileViewerPanel call site are referentially stable across a width-only re-render
// (initialFile = useCanvasHost slice.file — a stable ref during a drag, only patch()
// mutates it; onClose = useCallback; tabScopeKey primitive; variant literal), so the
// default shallow compare correctly skips the subtree. Do NOT remove without
// eliminating the per-frame width re-render at its source.
export default memo(FileViewerImpl);
