/**
 * HtmlRenderer -- HTML viewer: inline sandboxed iframe (rendered) + source view.
 *
 * Modes:
 *   - Rendered (default): inline via <iframe sandbox="allow-scripts allow-popups"
 *     src={rawUrl}> — real navigation to the raw endpoint (srcDoc renders BLANK in
 *     packaged WKWebView, falsified twice, commit 496bbd7c). scripts RUN
 *     (charts/tabs work) but the frame is a null/opaque origin that cannot reach the
 *     parent (never combine allow-scripts WITH allow-same-origin). An
 *     "Open in browser" FALLBACK (opens the file on the daemon's read-only content
 *     origin in the system browser, contentFileUrl) covers reports that fetch files
 *     next to them (blocked by the sandbox).
 *   - Source: raw HTML in a syntax-highlighted <pre><code> block. The text is read when
 *     Source is first shown: the page itself comes from the raw endpoint, so reading it
 *     on open would load every file twice.
 *   - The controls (Source / Rendered, Fit / Actual, Open in browser, Comment, a deck's
 *     pages) are in the file's bar (ViewerBar).
 *
 * COMMENTS (docs/design/2026-12-27-canvas-review-in-place.md §3): the page comes with a
 * small script of ours (canvasPageUrl), and the two talk by messages only (../htmlPage, which
 * says how far the page is trusted). A selection gets the editor's own toolbar; in comment
 * mode a click picks a block. Both open the one comment box, and only its buttons put a
 * comment into the chat session's list (services/canvasComments). A page that never answers
 * takes a comment on the whole file.
 *
 * A PAGE THAT FAILED TO LOAD (§3): one line above it says that it may not show fully here, with
 * "Open in browser" and, behind Details, the error's own words. The agent is told with its next
 * message (`onViewChange`). The sandbox stays as it is: most pages that fail here ask for what it
 * refuses, and the browser is the place for them.
 *
 * A rewrite of the file (`reload`) loads the page again under the same component: the scroll
 * position, the #hash and a deck's page go back, and an open comment box keeps its text.
 *
 * WORDS CHANGED IN PLACE (§5): a double click on a text, or Edit in the selection's bar or in
 * the file's, opens the app's own box over it with what the file says there, and saves only
 * those words (../pageEdit/usePageEdit). Text the page's scripts made gets the comment box,
 * which says why. While the box is open the page stands still and takes no press.
 *
 * CHANGES (§4): after a turn that changed the file, "Changes · 5" outlines what it changed in
 * the page and steps through it (../review/usePageRound); what is gone is said in the list of
 * comments. With `src` it shows an older version: the same frame, nothing else of the above.
 *
 * FIT-WIDTH (run_732236aa): agent HTML reports use fixed-width containers
 * (width:1140/1180/1200px, wide tables) that force a HORIZONTAL scrollbar inside
 * the narrow Canvas panel (~320-900px). The rendered view has a Fit/Actual toggle
 * (default Fit):
 *   - FIT: the iframe sits in a SIZER div laid out at layoutW = max(LOGICAL_WIDTH,
 *     wrapperClientWidth) and transform:scale(s) where s = W / layoutW (= min(1, W/1200)).
 *     A panel narrower than 1200 scales a 1200px layout down; a panel wider than 1200
 *     lays the iframe out at the panel's own width at scale 1, so it fills the panel
 *     (a fixed 1200px sizer left a blank strip on the right of a widened Canvas). The
 *     sizer is position:absolute (out of flow, so its transform cannot feed back into
 *     the wrapper size — no ResizeObserver thrash) with an EXPLICIT height = H/s (H =
 *     wrapperClientHeight), so after scaling the visible box is exactly W × H and fills
 *     the panel; the iframe document lays out at layoutW and scrolls VERTICALLY inside
 *     (normal). Content wider than layoutW still scrolls horizontally → widen the
 *     panel, or use Open-in-browser.
 *   - ACTUAL: no transform, iframe width:100% height:100% (prior behavior — responsive
 *     reports reflow; fixed-width ones scroll as before). The same elements in both, so
 *     switching does not load the page again.
 *
 * ⚠️ Measurement uses clientWidth/clientHeight (LAYOUT px), NEVER getBoundingClientRect:
 * the app applies a CSS zoom on <html> (useZoom.ts), and gBCR returns POST-zoom px →
 * scaling by a ratio of gBCR values double-counts the zoom (IMPROVEMENT.md:1596).
 * clientWidth is zoom-independent, so s is correct and the whole subtree then zooms
 * uniformly with the app. We transform a plain DIV (WKWebView-proven, MarkdownRenderer),
 * never the <iframe> element itself.
 */
import { useState, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import api from '../../../services/api';
import { BarButton, BarControls, BarRule } from '../ViewerBar';
import { CanvasShown } from '../CanvasBeside';
import { ToastContext } from '../../../contexts/ToastContext';
import { CanvasChat, useCommentList } from '../canvasChat';
import { pageNonce, useHtmlPage, type PageAct, type PageFailure, type PageRect, type PageSpot } from '../htmlPage';
import type { CanvasFileViewReport } from '../../../utils/uiContext';
import { CommentBox, GAP, type PopoverTarget } from '../../common/CommentPopover';
import SelectionToolbar from '../../common/SelectionToolbar';
import { useSendComments } from '../../common/SessionCommentsTray';
import { usePressGuard } from '../../../hooks/usePressGuard';
import { pressEscape, useDialogLayer, useEscape } from '../../../hooks/useLayer';
import { dispatchInjectChatInput } from '../../../pages/chat/injectChatInput';
import {
  addCanvasComment, canvasComment, onPage, removeCanvasComment, sameFile, updateCanvasComment, useCanvasComments, type CommentAnchor,
} from '../../../services/canvasComments';
import { openExternal } from '../../../utils/openExternal';
import { quoted } from '../../../utils/reviewMessage';
import { rectToCssScale, layoutViewportWidth } from '../../../utils/layoutViewport';
import { ChangesStep, SHOWS_CHANGES } from '../../common/changes/ChangeParts';
import { usePageRound } from '../review/usePageRound';
import { useReview } from '../review/fileReview';
import { PageEditBox } from '../pageEdit/PageEditBox';
import { usePageEdit, type PageFile, type SavePage } from '../pageEdit/usePageEdit';
import { BlockEditBar } from '../../common/blockEdit/BlockEditBar';
import SaveQuestion from '../../common/SaveQuestion';
import { canvasPageUrl, contentFileUrl } from '../utils/rawFileUrl';

/** Minimum layout width the Fit mode lays the iframe out at, before scaling down to a
 *  narrower panel. 1200 covers the observed report containers (1140/1180/1200). A wider
 *  panel lays the iframe out at the panel's own width (scale 1). */
const LOGICAL_WIDTH = 1200;

interface RendererProps {
  filePath: string;
  fileName: string;
  /** Opens the page by address when it is outside the home folder (rawFileUrl). */
  ticket?: string;
  /** The chat session a file outside home was surfaced in (it is readable through it). */
  sessionId?: string;
  /** Changes when the file was written again: the page is loaded again, and stays in place. */
  reload?: number;
  /** Escape in the page that the page made no use of: true when the caller used it. */
  onEscape?: () => boolean;
  /** Save the file with other words in it (usePageEdit); none where it may not be written. */
  onSave?: SavePage;
  /** The chat runs a turn, so Swarm may be writing the file: no edits until it is done. */
  turnRunning?: boolean;
  /** Another address than the file's: an older version, only to look at. */
  src?: string;
  /** Whether the page failed to load, for the agent's snapshot of the Canvas. */
  onViewChange?: (v: CanvasFileViewReport | null) => void;
}

/** What the comment box is open on: something in the page, or the whole file; with an id,
 *  the comment being changed. `n`: one box after another. `why`: the words there were to be
 *  changed in place, and cannot be. */
interface OpenBox { n: number; spot: PageSpot | null; kind: 'text' | 'block' | 'file'; id?: string; text?: string; why?: string }

/** The page may not show fully: in the app's words, the error's own on request. In the flow
 *  above the page, so it covers nothing of it. */
function PageFailed({ failure, onBrowser }: { failure: PageFailure; onBrowser: () => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  // the page says when this comes: not under a press that was meant for it
  const { press } = usePressGuard(true, 'here');
  return (
    <div className="border-b border-[var(--color-border)] px-3 py-1 text-[12px] leading-[18px] text-[var(--color-text-secondary)]" data-testid="page-failed">
      <div className="flex flex-wrap items-center gap-x-2">
        <span className="material-symbols-outlined icon-xs shrink-0" aria-hidden="true">info</span>
        <span className="min-w-0 flex-1 basis-[180px]">{t(failure.why === 'refused' ? 'ui.HtmlRenderer.failedRefused' : 'ui.HtmlRenderer.failedScript')}</span>
        {/* together, so a narrow Canvas puts both under the words */}
        <span className="ml-auto flex items-center gap-1">
          {failure.text && (
            <button type="button" className="btn-sm btn-ghost" aria-expanded={open} onClick={press(() => setOpen(!open))} data-testid="page-failed-details">
              {t('ui.HtmlRenderer.failedDetails')}
            </button>
          )}
          <button type="button" className="btn-sm btn-ghost" title={t('ui.HtmlRenderer.openInBrowserTitle')} onClick={press(onBrowser)} data-testid="page-failed-browser">
            <span className="material-symbols-outlined icon-xs" aria-hidden="true">open_in_new</span>
            {t('ui.HtmlRenderer.openInBrowser')}
          </button>
        </span>
      </div>
      {open && <p className="pb-1 pl-[22px] font-mono text-[11px] leading-4 text-[var(--color-text-muted)] break-words" dir="ltr" data-testid="page-failed-text">{failure.text}</p>}
    </div>
  );
}

/** A deck's pages: back, on, and a number to jump to. */
function DeckPages({ page, pages, onGo }: { page: number; pages: number; onGo: (page: number) => void }) {
  const { t } = useTranslation();
  const [typed, setTyped] = useState<string | null>(null);
  const cancelled = useRef(false);
  const jump = () => {
    const n = Math.round(Number(typed));
    if (!cancelled.current && typed?.trim() && Number.isFinite(n)) onGo(Math.min(pages, Math.max(1, n)));
    setTyped(null);
  };
  return (
    <>
      <BarRule />
      <BarButton icon="chevron_left" title={t('ui.HtmlRenderer.previousPage')} onClick={() => onGo(page - 1)} disabled={page <= 1} testId="deck-prev" />
      <span className="canvas-bar-num inline-flex items-center gap-1" data-testid="deck-pages">
        <input
          value={typed ?? String(page || '')}
          onChange={(e) => setTyped(e.target.value.replace(/\D/g, '').slice(0, 5))}
          onFocus={(e) => { cancelled.current = false; e.target.select(); }}
          onKeyDown={(e) => {
            if (e.key === 'Enter') jump();
            if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cancelled.current = true; e.currentTarget.blur(); }
          }}
          onBlur={jump}
          inputMode="numeric"
          aria-label={t('ui.HtmlRenderer.goToPage', { total: pages })}
          title={t('ui.HtmlRenderer.goToPage', { total: pages })}
          className="h-[18px] rounded bg-[var(--color-hover)] text-center text-[var(--color-text)] outline-none focus:ring-1 focus:ring-[var(--color-border)]"
          style={{ width: `${Math.max(2, String(pages).length) + 1}ch` }}
          data-testid="deck-page"
        />
        / {pages}
      </span>
      <BarButton icon="chevron_right" title={t('ui.HtmlRenderer.nextPage')} onClick={() => onGo(page + 1)} disabled={page >= pages} testId="deck-next" />
    </>
  );
}

/**
 * Minimal HTML syntax highlighting for source view.
 * Wraps tags, attributes, strings, and comments with <span> for styling.
 */
function highlightHtml(html: string): string {
  return html
    // HTML comments
    .replace(
      /(&lt;!--[\s\S]*?--&gt;|<!--[\s\S]*?-->)/g,
      '<span style="color: var(--color-text-dim); font-style: italic;">$1</span>',
    )
    // Tags
    .replace(
      /(&lt;\/?)([\w-]+)/g,
      '<span style="color: #c678dd;">$1</span><span style="color: #e06c75;">$2</span>',
    )
    // Closing bracket
    .replace(
      /(\/?&gt;)/g,
      '<span style="color: #c678dd;">$1</span>',
    )
    // Attribute values (quoted strings)
    .replace(
      /("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')/g,
      '<span style="color: #98c379;">$1</span>',
    )
    // Attribute names (word followed by =)
    .replace(
      /\b([\w-]+)(=)/g,
      '<span style="color: #d19a66;">$1</span><span style="color: var(--color-text-muted);">$2</span>',
    );
}

export default function HtmlRenderer({
  filePath,
  fileName,
  sessionId,
  ticket,
  reload = 0,
  onEscape,
  onSave,
  turnRunning = false,
  src,
  onViewChange,
}: RendererProps) {
  const { t } = useTranslation();
  const [mode, setMode] = useState<'rendered' | 'source'>('rendered');
  const [source, setSource] = useState<{ text?: string; failed?: boolean }>({});
  // Fit-width: default ON. Fit scales a sizer down to the panel width; Actual = 100%.
  const [fitMode, setFitMode] = useState(true);
  // Wrapper (measured) + the computed scale and the explicit sizer height (H/s).
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const [fit, setFit] = useState<{ scale: number; frameW: number; frameH: number }>({
    scale: 1,
    frameW: LOGICAL_WIDTH,
    frameH: 0,
  });

  // Measure the wrapper (LAYOUT px, zoom-safe — see file docstring) and derive the
  // fit scale + sizer height. Runs synchronously (useLayoutEffect = no flash) and on
  // every panel resize via ResizeObserver.
  // Keyed on [mode]: the measured wrapper only mounts in RENDERED mode, so a
  // source→rendered re-entry remounts the wrapper — the effect must re-run to
  // re-measure + RE-ATTACH the observer (a [] dep would leave the re-entered view
  // with no resize tracking). In source mode wrapperRef is null → early return, no
  // observer (correct — nothing to measure).
  useLayoutEffect(() => {
    const el = wrapperRef.current;
    if (!el) return;
    const measure = () => {
      const W = el.clientWidth;
      const H = el.clientHeight;
      // 0-width trap (mid width-reveal animation / pre-layout): keep the last good
      // scale rather than collapsing to scale(0) which would vanish the iframe.
      if (W < 1) return;
      // Lay out at least LOGICAL_WIDTH wide; a wider panel uses its own width at
      // scale 1 so the frame fills it (no blank strip on the right).
      const frameW = Math.max(LOGICAL_WIDTH, W);
      const s = W / frameW; // = min(1, W/1200); W>=1 ⇒ s ≥ 1/1200 > 0 (never 0)
      // Explicit sizer height = H/s so that after scale(s) the visible box is exactly
      // W × H and fills the panel; the iframe document scrolls vertically inside.
      const frameH = H / s;
      // Change-detecting: the observer keeps firing on resize in BOTH modes (kept
      // alive so `fit` is already-correct on an Actual→Fit toggle-back — no observer
      // teardown per toggle). Bail on an unchanged measurement so a same-size resize
      // event (or an Actual-mode resize the sizer doesn't consume) does NOT rerender.
      setFit((prev) =>
        prev.scale === s && prev.frameW === frameW && prev.frameH === frameH
          ? prev
          : { scale: s, frameW, frameH },
      );
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [mode]);

  /* ---- the page, its place and its comments ---- */
  const frameRef = useRef<HTMLIFrameElement | null>(null);
  const [load, setLoad] = useState(() => ({ reload, nonce: pageNonce(), hash: '' }));
  const session = useCommentList();
  const chat = useContext(CanvasChat);
  const toast = useContext(ToastContext);
  const shown = useContext(CanvasShown);
  const send = useSendComments(session);
  const { pending } = useCanvasComments(session);
  const [commenting, setCommenting] = useState(false);
  const [picked, setPicked] = useState<(PageSpot & { one?: boolean }) | null>(null);
  const [box, setBox] = useState<OpenBox | null>(null);
  const boxes = useRef(0);
  const openBox = (b: Omit<OpenBox, 'n'>) => setBox({ ...b, n: ++boxes.current });
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // What the page says the person did. Untrusted (../htmlPage): it counts only while the keys
  // are in the page, as after a real click or key there (its script can take them too, so what
  // it opens, moves or closes never sends, deletes or drops the person's words); a box with typed words in it stays as
  // it is; and what the page names must be a comment of this file.
  const onAct = (m: PageAct): boolean => {
    if (m.t === 'select' && !m.spot) { setPicked(null); return false; }
    if (!shown) return false;
    // the one answer to a press on the app's own Edit comes while the keys are still there
    const answer = m.t === 'edit' && edit.wasAsked();
    if (!answer && document.activeElement !== frameRef.current) return false;
    const typed = !!box && (inputRef.current?.value ?? '') !== (box.text ?? '');
    if (m.t === 'esc') {
      // the first one goes back to the words, the next one drops them
      if (typed) inputRef.current?.focus();
      else if (!pressEscape()) onEscape?.();
      return false;
    }
    if (!session || edit.box) return false;
    if (m.t === 'select') { if (!box) setPicked(m.spot && { ...m.spot, one: m.one }); return !box; }
    if (typed) { inputRef.current?.focus(); return false; }
    if (m.t === 'block') {
      if (!commenting) return false;
      if (box) closeBox(false);
      openBox({ spot: m.spot, kind: 'block' });
      return true;
    }
    if (m.t === 'edit') {
      if (commenting && !answer) return false;
      if (!m.spot) { if (answer) edit.nothingChosen(); return false; }
      if (box) closeBox(false);
      setPicked(null);
      void edit.begin(m.spot, m.node, m.word, !answer);
      return true;
    }
    const c = canvasComment(session, m.id);
    if (!c || !sameFile(c.path, filePath) || c.anchor.kind === 'file') return false;
    if (box) closeBox(false);
    openBox({
      id: c.id, text: c.text, kind: c.anchor.kind === 'text' ? 'text' : 'block',
      spot: { text: c.anchor.quote ?? '', path: c.anchor.element_path ?? '', rect: m.rect, page: c.anchor.page },
    });
    return true;
  };
  const page = useHtmlPage(frameRef, load.nonce, onAct);
  const { link, greeted, say, failed } = page;
  useEffect(() => { if (!src) onViewChange?.({ path: filePath, ...(failed && { failed }) }); }, [src, onViewChange, filePath, failed]);

  // Written again: load it again where it was. The hash is part of the address, so the page's
  // own scripts find it as they did; the rest is given back once the page greets.
  const again = () => setLoad({ reload, nonce: pageNonce(), hash: page.place.current?.hash ?? '' });
  if (load.reload !== reload) { again(); setSource({}); }
  const changes = usePageRound(page, {
    toPage: () => {
      if (mode === 'rendered') return false;
      again();
      setMode('rendered');
      return true;
    },
    onLost: () => toast?.addToast({ severity: 'info', message: t('ui.CanvasReview.placeGone'), autoDismiss: true, id: 'canvas-place' }),
  });

  /* ---- words changed in place ---- */
  const readFile = useCallback(async () => (await api.get<PageFile>('/workspace/file', {
    params: { path: filePath, text_only: 1, exact: 1, ...(sessionId ? { session_id: sessionId } : {}) },
  })).data, [filePath, sessionId]);
  const review = useReview();
  const edit = usePageEdit({
    on: shown && mode === 'rendered' && !!session,
    save: onSave,
    running: turnRunning,
    fileName,
    read: readFile,
    instead: (spot, why) => openBox({ spot, kind: 'block', why }),
    stay: (spot, word) => { if (word) setPicked({ ...spot, text: word }); },
    onChanged: () => review?.endRound(),
    reload: again,
    toPage: () => frameRef.current?.focus(),
  });
  const editing = edit.box;
  useEffect(() => { if (editing) setCommenting(false); }, [editing]);
  /** The page is asked what is selected or outlined; its answer opens the box (`onAct`). */
  const editChosen = () => { if (edit.ask()) say({ t: 'edit' }); };
  const commentInstead = () => {
    const was = edit.giveOver();
    if (was) openBox(was.word ? { spot: { ...was.spot, text: was.word }, kind: 'text' } : { spot: was.spot, kind: 'block' });
  };
  const questionRef = useRef<HTMLDivElement>(null);
  const question = edit.question;
  useDialogLayer(!!question, questionRef, () => question?.goOn(), { first: true, fallback: () => edit.inputRef.current ?? frameRef.current });

  // A selection belongs to the page that is gone. An open box stays: it holds typed words.
  useEffect(() => { setPicked(null); }, [load.nonce, mode, link, greeted]);
  useEffect(() => { if (mode !== 'rendered' || link === 'mute' || !session) setCommenting(false); }, [mode, link, session]);
  useEscape(commenting && shown, () => setCommenting(false), undefined, { fromPage: () => true });

  const marks = useMemo(() => onPage(pending.filter((c) => sameFile(c.path, filePath)))
    .map((c) => ({ id: c.id, path: c.anchor.element_path!, quote: c.anchor.quote ?? '', block: c.anchor.kind === 'block' })), [pending, filePath]);
  const scale = fitMode ? fit.scale : 1;
  useEffect(() => {
    if (greeted) say({ t: 'marks', items: marks, scale, label: t('ui.HtmlRenderer.openComment') });
  }, [greeted, say, marks, scale, t]);
  useEffect(() => { if (greeted) say({ t: 'mode', on: commenting }); }, [greeted, say, commenting]);
  // which spot of the page the open box is about: it is outlined, and followed as it moves
  const about = editing?.spot ?? box?.spot;
  useEffect(() => { if (greeted && about) say({ t: 'box', on: true, path: about.path }); }, [greeted, say, about]);
  const wasEditing = useRef(false);
  useEffect(() => {
    if (wasEditing.current && !editing && !box) say({ t: 'box', on: false });
    wasEditing.current = !!editing;
  }, [editing, box, say]);

  /** Where a spot of the page is on screen, layout CSS px, never outside the frame. The
   *  fractions carry neither the Fit scale nor the app zoom: the frame's own box has both. */
  const onScreen = useCallback((rect: PageRect) => {
    const f = frameRef.current?.getBoundingClientRect();
    if (!f) return null;
    const s = rectToCssScale();
    const x = (v: number) => Math.min(Math.max(f.left + v * f.width, f.left), f.right) * s;
    const y = (v: number) => Math.min(Math.max(f.top + v * f.height, f.top), f.bottom) * s;
    return { top: y(rect[1]), bottom: y(rect[1] + rect[3]), left: x(rect[0]), right: x(rect[0] + rect[2]), frameBottom: f.bottom * s };
  }, []);
  const boxRect = page.rect ?? about?.rect ?? null;
  // over the words: its own text begins about where theirs does (its padding and its edges)
  const getEditTarget = useCallback(() => {
    const at = boxRect && onScreen(boxRect);
    return at && { top: at.bottom + GAP, bottom: at.top - GAP - 8, left: at.left - 16, width: at.right - at.left + 32 };
  }, [boxRect, onScreen]);
  const getTarget = useCallback((): PopoverTarget | null => {
    if (box?.spot && boxRect) return onScreen(boxRect);
    const w = wrapperRef.current?.getBoundingClientRect();
    if (!w) return null;
    const s = rectToCssScale();
    return { top: w.bottom * s, bottom: w.bottom * s, left: w.left * s + 10, prefer: 'above' };
  }, [box, boxRect, onScreen]);

  const closeBox = (added: boolean) => {
    say({ t: 'box', on: false, added });
    setBox(null);
    setPicked(null);
    // the keys go back to the page, unless the person put them elsewhere (Send now: the chat)
    if (document.activeElement?.closest('[role="dialog"]') || document.activeElement === document.body) frameRef.current?.focus();
  };
  /** The box's text into the list: a new comment, or the change of one. Its id. */
  const save = (text: string): string | null => {
    if (!session || !box) return null;
    if (box.id) {
      const id = updateCanvasComment(session, box.id, text);
      // changed words of a comment that is gone meanwhile are a new comment
      if (id || text === box.text) return id;
    }
    const { spot, kind } = box;
    const anchor: CommentAnchor = spot
      ? { kind, quote: spot.text, ...(spot.path && { element_path: spot.path }), ...(spot.page && { page: spot.page }) }
      : { kind: 'file' };
    changes.close();
    return addCanvasComment(session, filePath, text, anchor).id;
  };
  const attach = () => {
    if (!picked) return;
    dispatchInjectChatInput({ text: `From \`${filePath}\`:${quoted(picked.text)}\n`, focus: true, append: true });
    closeBox(true);
  };
  const dropPicked = useCallback(() => setPicked(null), []);
  const pickedRect = page.rect ?? picked?.rect;
  const inView = !!pickedRect && [0, 1].every((i) => pickedRect[i] < 1 && pickedRect[i] + pickedRect[i + 2] > 0);
  const toolbarAt = picked && inView && !box && !editing && !commenting && shown && mode === 'rendered' ? onScreen(pickedRect) : null;
  const boxLabel = [
    t(!box?.spot ? 'ui.HtmlRenderer.commentOnFile' : box.kind === 'text' ? 'ui.FileEditorCore.commentOnSelection' : 'ui.HtmlRenderer.commentOnElement'),
    box?.spot?.page && t('ui.ReviewCommentsTray.page', { page: box.spot.page }),
  ].filter(Boolean).join(' · ');

  const wantSource = mode === 'source' && source.text === undefined && !source.failed;
  useEffect(() => {
    if (!wantSource) return undefined;
    let live = true;
    api.get<{ content: string }>('/workspace/file', {
      params: { path: filePath, text_only: 1, ...(sessionId ? { session_id: sessionId } : {}) },
    }).then(
      (r) => { if (live) setSource({ text: r.data.content }); },
      () => { if (live) setSource({ failed: true }); },
    );
    return () => { live = false; };
  }, [wantSource, filePath, sessionId, reload]);

  // The backend raw endpoint URL for this file. Serves Content-Type: text/html
  // with NO Content-Disposition:attachment (verified live) → a browser/WebView
  // navigates + renders it as a normal document. Reuse the dynamic api base
  // (dev=8000 / desktop=dynamic / Hive=same-origin) — never hardcode host/port —
  // and encode the path (paths contain spaces/CJK). The open-in-browser fallback uses
  // the same endpoint without the page's script.
  const rawUrl = src ?? canvasPageUrl(filePath, load.nonce, load.hash, ticket);

  // Open the system browser (escape hatch for a report that fetches files next to
  // it, which the opaque-origin iframe sandbox blocks). It opens on the read-only
  // content origin, never the daemon's: a page there reaches its own directory and
  // no API route (contentFileUrl).
  const openInBrowser = () => {
    void contentFileUrl(filePath).then(openExternal);
  };

  return (
    // `contain: paint` (run_2daacd0f, 6th-recurrence Canvas-open chat-input lag) gives
    // WebKit paint/composite isolation for THIS surface — the composite-heavy part of an
    // open Canvas: an opaque-origin iframe rendering an agent HTML report + a
    // transform:scale sizer (FIT mode). On WKWebView (this app is Tauri, not Electron) a
    // keystroke repaint in the sibling chat column could otherwise force re-compositing
    // this enlarged surface. `paint` lets the compositor skip this subtree on an
    // ancestor/sibling repaint. Scoped HERE (not the whole Canvas content column) on
    // purpose: paint containment makes the box a containing block for `position:fixed`
    // descendants, and the column also hosts FileEditorCore's fixed popover/modal — so
    // column-level paint would re-anchor + clip those (a REVIEW finding). This renderer
    // has NO fixed descendants (its controls, the selection toolbar and the comment box
    // are drawn outside it), and
    // its root is already `h-full w-full relative` + the iframe fills it → paint's clip
    // is visually inert. UNVERIFIED by profiling (both documented lag mechanisms are
    // already closed on modern WebKit — user chose to act on the composite hypothesis);
    // trivially revertible. If lag persists, PROFILE before attempt #7.
    <div className="flex flex-col h-full w-full relative" style={{ contain: 'paint' }} data-testid="html-renderer-root">
      <BarControls>
        {!src && <BarButton icon={mode === 'rendered' ? 'code' : 'visibility'}
          label={mode === 'rendered' ? t('ui.HtmlRenderer.source') : t('ui.HtmlRenderer.rendered')}
          title={mode === 'rendered' ? t('ui.HtmlRenderer.showSourceTitle') : t('ui.HtmlRenderer.showRenderedTitle')}
          onClick={() => {
            if (source.failed) setSource({}); // opening Source again tries again
            if (mode === 'source') again(); // the frame is a new one: its page goes back to its place
            setMode((prev) => (prev === 'rendered' ? 'source' : 'rendered'));
          }} />}
        {mode === 'rendered' && (
          <BarButton icon={fitMode ? 'width_normal' : 'fit_screen'}
            label={fitMode ? t('ui.HtmlRenderer.actual') : t('ui.HtmlRenderer.fit')}
            title={fitMode ? t('ui.HtmlRenderer.actualSizeTitle') : t('ui.HtmlRenderer.fitWidthTitle')}
            onClick={() => setFitMode((f) => !f)} />
        )}
        {!src && <BarButton icon="open_in_new" label={t('ui.HtmlRenderer.openInBrowser')}
          title={t('ui.HtmlRenderer.openInBrowserTitle')} onClick={openInBrowser} />}
        {mode === 'rendered' && changes.count + changes.gone > 0 && link === 'alive' && (
          <>
            <BarRule />
            {changes.count > 0 && (
              <BarButton {...SHOWS_CHANGES} icon="difference" label={t('ui.CanvasReview.changesN', { count: changes.count })} count={changes.count} on={changes.on}
                title={t('ui.CanvasReview.changesTitle')} onClick={changes.toggle} testId="page-changes" />
            )}
            {changes.on && changes.count > 0 && <ChangesStep at={changes.at} count={changes.count} onStep={changes.step} onClose={changes.close} />}
            {/* with nothing to outline, this is all there is to see */}
            {(changes.on || !changes.count) && changes.gone > 0 && (
              <BarButton label={t('ui.CanvasReview.goneN', { count: changes.gone })} title={t('ui.CanvasReview.goneTitle')} onClick={changes.openGone} testId="page-gone" />
            )}
          </>
        )}
        {mode === 'rendered' && page.pages > 0 && (
          <DeckPages page={page.page} pages={page.pages} onGo={(n) => say({ t: 'page', page: n })} />
        )}
        {mode === 'rendered' && chat && (
          <>
            <BarRule />
            {session && link !== 'mute' && (
              <BarButton icon="edit" label={t('common.button.edit')} title={t('ui.PageEdit.barTitle')} disabled={link === 'waiting'} onClick={editChosen} testId="html-edit" />
            )}
            {/* it stays when the line that says "Changed" is gone: the page has the keys, so there is none for it */}
            {edit.bar.canUndo && !editing && <BarButton icon="undo" title={t('ui.PageEdit.undoTitle')} onClick={edit.bar.onUndo} testId="html-undo" />}
            {!session ? (
              <BarButton icon="add_comment" label={t('ui.FileEditorCore.comment')} disabled onClick={() => {}} testId="html-comment-off"
                title={t('ui.HtmlRenderer.noCommentHiveTitle')} />
            ) : link === 'mute' ? (
              <BarButton icon="add_comment" label={t('ui.FileEditorCore.comment')} title={t('ui.HtmlRenderer.commentOnFileTitle')}
                onClick={() => openBox({ spot: null, kind: 'file' })} testId="html-comment-file" />
            ) : (
              <BarButton icon="add_comment" label={t('ui.FileEditorCore.comment')} on={commenting} disabled={link === 'waiting'}
                title={t(commenting ? 'ui.HtmlRenderer.leaveCommentTitle' : 'ui.HtmlRenderer.commentTitle')}
                // the keys go to the page: its blocks can be picked with them too
                onClick={() => { if (!commenting) frameRef.current?.focus(); setCommenting(!commenting); }} testId="html-comment-mode" />
            )}
          </>
        )}
      </BarControls>
      {toolbarAt && (
        <SelectionToolbar
          top={Math.min(toolbarAt.bottom + 4, toolbarAt.frameBottom - 40)}
          left={Math.max(8, Math.min(toolbarAt.left, layoutViewportWidth() - 240))}
          onComment={() => openBox({ spot: picked, kind: 'text' })}
          onEdit={edit.may && picked?.one ? editChosen : undefined}
          onAttach={attach}
          onAway={dropPicked}
          pageText={picked?.text ?? ''}
        />
      )}
      {box && session && (
        <CommentBox
          key={box.n}
          getTarget={getTarget}
          label={boxLabel}
          quote={box.spot?.text}
          why={box.why}
          initialText={box.text}
          placeholder={t('ui.CommentPopover.placeholder')}
          primaryLabel={box.id ? t('ui.CommentPopover.update') : t('common.button.add')}
          onPrimary={(text) => { save(text); closeBox(true); }}
          onSendNow={(text) => { const id = save(text); closeBox(true); if (id) send([id]); }}
          onDelete={box.id ? () => { removeCanvasComment(session, box.id!); closeBox(true); } : undefined}
          onCancel={() => closeBox(false)}
          hint={t(box.id ? 'ui.CommentPopover.keyHint' : 'ui.FileEditorCore.addHint')}
          inputRef={inputRef}
          placedByPage={!!box.spot}
          testIds={{ root: 'html-comment-box', input: 'html-comment-input', primary: 'html-comment-add', sendNow: 'html-comment-send', delete: 'html-comment-delete' }}
        />
      )}

      {editing && (
        <PageEditBox
          key={editing.n}
          getTarget={getEditTarget}
          text={editing.found.shown}
          select={editing.select}
          lines={editing.found.lines}
          byPage={editing.byPage}
          busy={edit.busy}
          away={!!question}
          inputRef={edit.inputRef}
          isOpen={edit.isOpen}
          onTyped={edit.typed}
          onLeave={edit.leave}
          onGiveUp={edit.giveUp}
          onComment={commentInstead}
        />
      )}
      {question && createPortal(
        <SaveQuestion about={question.about} fileName={fileName} dialogRef={questionRef} onContinue={question.goOn} onOverwrite={question.overwrite} onDiscard={question.takeDisk} />,
        document.body,
      )}
      <BlockEditBar page open={false} hintId="" {...edit.bar} />

      {/* always there: a status region is read out only when its text changes under it */}
      <div role="status" className="shrink-0">
        {mode === 'rendered' && failed && <PageFailed key={load.nonce} failure={failed} onBrowser={openInBrowser} />}
      </div>

      {/* Content area */}
      {mode === 'rendered' ? (
        /* Inline render via REAL NAVIGATION: the iframe loads src={rawUrl} (the
           backend raw endpoint, Content-Type: text/html). srcDoc={content} rendered a
           BLANK frame in the packaged Tauri WKWebView (two prior fixes falsified,
           commit 496bbd7c). An 'Open in browser' fallback is in the bar.

           FIT mode wraps the iframe in a SIZER div laid out at max(LOGICAL_WIDTH, panel
           width) and transform:scale(s)-ed to the measured panel width (see file docstring).
           The wrapper (measured, overflow-hidden) clips the scaled box; the sizer is
           position:absolute so its transform can't feed back into the wrapper size. */
        <div
          ref={wrapperRef}
          className="flex-1 relative min-h-0 overflow-hidden"
          data-testid="html-fit-wrapper"
        >
          {/* sandbox="allow-scripts" WITHOUT allow-same-origin: agent HTML reports
              rely on inline <script> (Chart.js/Plotly/D3, tabs) — scripts must run.
              Omitting allow-same-origin forces a null/OPAQUE origin EVEN THOUGH
              src is same-origin as the app (MDN-verified) → the frame CANNOT reach
              the parent DOM/cookies/storage or make same-origin requests. The
              dangerous combo is allow-scripts + allow-same-origin together (lets the
              frame drop its own sandbox). Anything needing real network → the
              "Open in browser" fallback (fully-isolated system browser). */}
          <div
            data-testid={fitMode ? 'html-fit-sizer' : undefined}
            className="absolute top-0 left-0"
            style={fitMode ? {
              width: `${fit.frameW}px`,
              height: `${fit.frameH}px`,
              transform: `scale(${fit.scale})`,
              transformOrigin: 'top left',
            } : { width: '100%', height: '100%' }}
          >
            <iframe
              ref={frameRef}
              sandbox="allow-scripts allow-popups"
              src={rawUrl}
              onLoad={page.onLoad}
              className="w-full h-full border-0 bg-white"
              title={fileName}
              data-testid="html-preview-iframe"
            />
          </div>
          {/* the page stands still under the box: a press here leaves it, and is not the page's */}
          {editing && <div className="absolute inset-0 z-[3]" onMouseDown={(e) => e.preventDefault()} data-testid="page-edit-cover" />}
        </div>
      ) : !source.text ? (
        <div className="flex-1 flex items-center justify-center text-sm text-[var(--color-text-muted)]">
          {source.failed ? t('ui.HtmlRenderer.sourceFailed')
            : source.text === '' ? t('ui.HtmlRenderer.noContent') : t('common.loading')}
        </div>
      ) : (
        <div className="flex-1 overflow-auto min-h-0 p-4">
          <pre
            className="text-xs leading-relaxed font-mono whitespace-pre-wrap break-words"
            style={{ color: 'var(--color-text)', tabSize: 2 }}
          >
            <code
              className="language-html hljs"
              dangerouslySetInnerHTML={{
                __html: highlightHtml(
                  source.text
                    .replace(/&/g, '&amp;')
                    .replace(/</g, '&lt;')
                    .replace(/>/g, '&gt;'),
                ),
              }}
            />
          </pre>
        </div>
      )}
    </div>
  );
}
