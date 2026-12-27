/**
 * SendOut — the last button of a file's own group in the bar: one menu with every way out of
 * the Canvas for a finished file, the same for every file type
 * (docs/design/2026-12-27-canvas-review-in-place.md §7).
 *
 * - **Done here, at once**, from the file as it is on disk: copy with its formatting (Markdown,
 *   HTML), copy its path, attach it to the next message, save a copy into a folder (a browser
 *   downloads it), open it in the browser or its default app. Each says once what it did
 *   (attaching shows at the message box itself).
 * - **Handed to Swarm**: Word, a mail draft, and the destinations the person added. Each writes
 *   a request in the message box, after what is typed there, and never sends it. A
 *   destination is the person's own name and sentence, put there as text.
 *
 * Where a view has no chat (`SendOutView.noChat`: a file beside a page, the Outputs page) only
 * the first part is there. The menu is a layer (hooks/useLayer) placed like every popover of
 * the Canvas (`usePopoverPlacement`), above the bar.
 *
 * @exports SendOut, SendOutView
 */
/* eslint-disable react-refresh/only-export-components */
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react';
import { createPortal, flushSync } from 'react-dom';
import clsx from 'clsx';
import { useTranslation } from 'react-i18next';
import api from '../../services/api';
import { isDesktop } from '../../services/tauri';
import { ToastContext } from '../../contexts/ToastContext';
import type { ToastOptions } from '../../types';
import { useEscape, useLayerFocus } from '../../hooks/useLayer';
import { dispatchInjectChatInput } from '../../pages/chat/injectChatInput';
import { copyRichToClipboard } from '../../utils/clipboard';
import { clientToCssScale } from '../../utils/layoutViewport';
import { menuItems, moveInMenu } from '../../utils/menuKeys';
import { openExternal, openInSystemApp, revealInFolder } from '../../utils/openExternal';
import { fileManagerName } from '../../utils/platform';
import { placedStyle, usePopoverPlacement, type PopoverTarget } from '../common/CommentPopover';
import { absolutePathOf, copyPathNow } from '../common/CopyPathButton';
import { previewKindOf } from '../common/filePreviews';
import { CanvasShown } from './CanvasBeside';
import { classifyFileForViewer } from './utils/fileViewTypes';
import { markdownCopy, pageCopy } from './utils/formattedCopy';
import { contentFileUrl } from './utils/rawFileUrl';
import { downloadCopy, FileTooLarge, lastFolder, saveCopyToFolder } from './utils/saveCopy';
import { addDestination, DESTINATION_HOW_MAX, DESTINATION_NAME_MAX, DESTINATIONS_MAX, knownDestinations, loadDestinations, removeDestination, type Destination } from './utils/sendOutDestinations';

/** What the viewer knows about the view its bars are in. */
export const SendOutView = createContext<{
  /** The session a file outside home was surfaced in (it is readable through it). */
  sessionId?: string;
  /** No chat belongs to this view: nothing in it writes to one. */
  noChat?: boolean;
  /** Puts a file on the next message. */
  attach?: (path: string, name: string) => void;
}>({});

const ITEM = 'flex w-full min-w-0 items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-small text-[var(--color-text)] outline-none hover:bg-[var(--color-hover)] focus:bg-[var(--color-hover)]';
const FIELD = 'block w-full rounded-md border border-[var(--color-border)] bg-[var(--color-background)] px-2.5 py-1.5 text-small text-[var(--color-text)] outline-none focus:border-[var(--color-primary)] placeholder:text-[var(--color-text-dim)]';
const baseName = (path: string) => path.split(/[\\/]/).pop() ?? path;

function Item({ ref, icon, label, hint, onPick, testId }: { ref?: RefObject<HTMLButtonElement | null>; icon: string; label: string; hint?: string; onPick: () => void; testId: string }) {
  return (
    <button ref={ref} type="button" role="menuitem" tabIndex={-1} className={ITEM} onClick={onPick} data-testid={testId}>
      <span className="material-symbols-outlined icon-sm text-[var(--color-text-muted)]" aria-hidden>{icon}</span>
      <span className="flex min-w-0 flex-col">
        <span className="truncate">{label}</span>
        {hint && <span className="truncate text-meta text-[var(--color-text-muted)]">{hint}</span>}
      </span>
    </button>
  );
}

/** The frame, placed above the button. It takes no part in the focus or Escape: those need
 *  to outlive it (they give the focus back once it is gone). */
function Popover({ boxRef, buttonRef, menu, label, noteId, onKeyDown, children }: {
  boxRef: RefObject<HTMLDivElement | null>; buttonRef: RefObject<HTMLButtonElement | null>;
  menu: boolean; label: string; noteId?: string; onKeyDown: (e: KeyboardEvent) => void; children: ReactNode;
}) {
  const getTarget = useCallback((): PopoverTarget | null => {
    const r = buttonRef.current?.getBoundingClientRect();
    const s = clientToCssScale();
    return r ? { top: r.top * s, bottom: r.bottom * s, left: r.left * s, prefer: 'above' } : null;
  }, [buttonRef]);
  const placement = usePopoverPlacement(boxRef, getTarget);
  return createPortal(
    <div
      ref={boxRef}
      tabIndex={-1}
      role={menu ? 'menu' : 'dialog'}
      aria-label={label}
      aria-describedby={noteId}
      onKeyDown={onKeyDown}
      className="fixed z-[1000] w-72 max-w-[calc(100vw-16px)] rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-1 shadow-2xl outline-none"
      // transparent, not hidden, until it is placed: a hidden element takes no focus
      style={placement ? placedStyle(placement) : { top: 0, left: 0, opacity: 0 }}
      data-testid="send-out-menu"
    >
      {children}
    </div>,
    document.body,
  );
}

export function SendOut({ filePath, fileName, unsaved }: {
  filePath: string;
  fileName: string;
  /** The editor holds text that is not on disk: what goes out is what is on disk. */
  unsaved?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const toast = useContext(ToastContext);
  const { sessionId, noChat, attach } = useContext(SendOutView);
  const shown = useContext(CanvasShown);
  const [view, setView] = useState<'closed' | 'menu' | 'add'>('closed');
  const [destinations, setDestinations] = useState<Destination[]>(knownDestinations);
  const [unread, setUnread] = useState(false);
  const [saving, setSaving] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const ids = useId();
  const open = view !== 'closed' && shown;
  const close = useCallback(() => setView('closed'), []);

  // Folded away with the Canvas, it does not come back by itself.
  useEffect(() => { if (!shown) close(); }, [shown, close]);
  // Back from the form: to where it was opened from, not to the top of the menu.
  const was = useRef(view);
  useEffect(() => {
    if (was.current === 'add' && view === 'menu') addRef.current?.focus();
    was.current = view;
  }, [view]);
  // Tab closes the menu (onKeyDown); in the form it goes round its fields.
  useLayerFocus(open, boxRef, { first: true, resetKey: view, trap: view === 'add', fallback: () => buttonRef.current });
  useEscape(open, () => setView(view === 'add' ? 'menu' : 'closed'), boxRef);
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e: MouseEvent) => {
      const at = e.target as Node;
      if (!boxRef.current?.contains(at) && !buttonRef.current?.contains(at)) close();
    };
    // a click in a framed page reaches this window only as the frame taking the focus
    const onBlur = () => {
      const page = document.activeElement;
      if (!(page instanceof HTMLIFrameElement)) return;
      flushSync(close);
      page.focus(); // where the person clicked, not back on the button
    };
    // in the capture phase: the editor keeps its clicks from reaching the document
    document.addEventListener('mousedown', onDown, true);
    window.addEventListener('blur', onBlur);
    return () => {
      document.removeEventListener('mousedown', onDown, true);
      window.removeEventListener('blur', onBlur);
    };
  }, [open, close]);

  const isPage = classifyFileForViewer(fileName) === 'html-preview';
  const asFormatted = isPage ? pageCopy : previewKindOf(fileName) === 'markdown' ? markdownCopy : null;

  const say = (severity: ToastOptions['severity'], message: string, action?: ToastOptions['action']) =>
    toast?.addToast({ severity, message, action, id: 'send-out', autoDismiss: true });
  /** Closed first, with the focus back on the button: what the entry does may move it on. */
  const pick = (run: () => void) => () => { flushSync(close); run(); };

  // Read when the menu opens, so that the copy itself awaits nothing (copyRichToClipboard).
  const source = useRef<{ text?: string; wait: Promise<string> } | null>(null);
  const toggle = () => {
    // WebKit gives a clicked button no focus, and the menu gives it back to what had it
    buttonRef.current?.focus({ preventScroll: true });
    if (open) { close(); return; }
    setView('menu');
    if (asFormatted) {
      const read: { text?: string; wait: Promise<string> } = {
        wait: api.get<{ content: string }>('/workspace/file', {
          params: { path: filePath, text_only: 1, ...(sessionId ? { session_id: sessionId } : {}) },
        }).then((r) => { read.text = r.data.content; return r.data.content; }),
      };
      read.wait.catch(() => { /* said when the entry is chosen */ });
      source.current = read;
    }
    if (!noChat) loadDestinations().then((list) => { setDestinations(list); setUnread(false); }, () => setUnread(true));
  };

  const copyFormatted = async () => {
    try {
      const read = source.current!;
      const { html, text } = asFormatted!(read.text ?? await read.wait);
      if (!await copyRichToClipboard(html, text)) throw new Error('the clipboard was not written');
      say('success', t('ui.SendOut.copied'));
    } catch (e) {
      console.error('[send out] copy with formatting:', e);
      say('error', t('ui.SendOut.copyFailed'));
    }
  };
  const save = async () => {
    try {
      if (!isDesktop()) {
        say('info', t('ui.SendOut.downloading', { name: baseName(filePath) }));
        await downloadCopy(filePath, baseName(filePath), sessionId);
        return;
      }
      const saved = await saveCopyToFolder(filePath, baseName(filePath), { lang: i18n.language, sessionId });
      if (!saved) return;
      say('success', t('ui.SendOut.saved', { path: saved }), {
        label: t('ui.SendOut.reveal', { fileManager: fileManagerName() }),
        onClick: () => { void revealInFolder(saved).catch(() => copyPathNow(saved)); },
      });
    } catch (e) {
      console.error('[send out] save a copy:', e);
      say('error', t(e instanceof FileTooLarge ? 'ui.SendOut.tooLarge' : 'ui.SendOut.saveFailed'));
    }
  };
  const openOutside = async () => {
    try {
      if (isPage) await openExternal(await contentFileUrl(filePath, sessionId));
      else await openInSystemApp(await absolutePathOf(filePath) ?? filePath);
    } catch {
      if (await copyPathNow(filePath)) say('warning', t('ui.SendOut.openFailed'));
    }
  };
  /** Into the message box, after what is typed there. Never sent. */
  const ask = (text: string) => {
    const landed = dispatchInjectChatInput({ text, focus: true, append: true }) !== 'none';
    say(landed ? 'success' : 'warning', t(landed ? 'ui.SendOut.asked' : 'ui.SendOut.noBox'));
  };
  const change = async (next: Promise<Destination[]>) => {
    try { setDestinations(await next); return true; } catch (e) {
      console.error('[send out] destinations:', e);
      say('error', t('ui.SendOut.notKept'));
      return false;
    }
  };
  const remove = (d: Destination) => {
    // the button that had the focus goes away with its row
    menuItems(boxRef.current)[0]?.focus();
    void change(removeDestination(d)).then((done) => {
      if (!done) return;
      let undone = false; // the toast stays until it is answered: a second click adds no second one
      say('success', t('ui.SendOut.removed', { name: d.name }), {
        label: t('ui.SendOut.undo'),
        onClick: () => {
          if (undone) return;
          undone = true;
          void change(addDestination(d)).then((back) => { if (back) say('success', t('ui.SendOut.restored', { name: d.name })); });
        },
      });
    });
  };

  const onKeyDown = (e: KeyboardEvent) => {
    if (view !== 'menu') return;
    if (e.key === 'Tab') { e.preventDefault(); close(); return; }
    // A destination's row holds two: the arrows down and up go by rows, right reaches its remove
    const row = (document.activeElement as HTMLElement | null)?.closest('[data-row]');
    const [main, aside] = row ? menuItems(row as HTMLElement) : [];
    if (row && (e.key === 'ArrowRight' || e.key === 'ArrowLeft')) {
      e.preventDefault();
      (e.key === 'ArrowRight' ? aside : main)?.focus();
      return;
    }
    if (document.activeElement === aside && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) main.focus();
    moveInMenu(e, menuItems(boxRef.current).filter((el) => !el.hasAttribute('data-aside')));
  };

  const rule = <div className="my-1 border-t border-[var(--color-border)]" role="separator" />;
  const canOpen = isPage || isDesktop();
  const last = lastFolder();
  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        className={clsx('canvas-bar-btn', open && 'editor-view-on')}
        onClick={toggle}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={t('ui.SendOut.title')}
        title={t('ui.SendOut.title')}
        data-testid="send-out"
      >
        <span className="material-symbols-outlined icon-sm" aria-hidden>ios_share</span>
      </button>
      {open && (
        <Popover boxRef={boxRef} buttonRef={buttonRef} menu={view === 'menu'} onKeyDown={onKeyDown}
          label={view === 'menu' ? t('ui.SendOut.title') : t('ui.SendOut.addTitle')} noteId={unsaved && view === 'menu' ? `${ids}-unsaved` : undefined}>
          {view === 'menu' ? (
            <>
              {unsaved && (
                <p id={`${ids}-unsaved`} className="flex items-start gap-1.5 px-2.5 py-1.5 text-meta text-[var(--color-text)]" data-testid="send-out-unsaved">
                  <span className="material-symbols-outlined icon-xs text-[var(--color-status-warning)]" aria-hidden>warning</span>
                  <span>{t('ui.SendOut.unsaved')}</span>
                </p>
              )}
              {asFormatted && <Item icon="content_copy" label={t('ui.SendOut.copyFormatted')} onPick={pick(() => { void copyFormatted(); })} testId="send-out-copy" />}
              <Item icon="link" label={t('ui.SendOut.copyPath')} testId="send-out-path"
                onPick={pick(() => { void copyPathNow(filePath).then((ok) => { if (ok) say('success', t('ui.SendOut.pathCopied')); }); })} />
              {!noChat && attach && <Item icon="attach_file" label={t('ui.SendOut.attach')} testId="send-out-attach"
                // its own answer shows at the message box: the file's chip, or why it was refused
                onPick={pick(() => attach(filePath, fileName))} />}
              {rule}
              {isDesktop()
                ? <Item icon="drive_file_move" label={t('ui.SendOut.saveCopy')} hint={last ? t('ui.SendOut.lastFolder', { folder: baseName(last) }) : undefined} onPick={pick(() => { void save(); })} testId="send-out-save" />
                : <Item icon="download" label={t('ui.SendOut.download')} onPick={pick(() => { void save(); })} testId="send-out-download" />}
              {canOpen && <Item icon="open_in_new" label={isPage ? t('ui.SendOut.openBrowser') : t('ui.SendOut.openApp')} onPick={pick(() => { void openOutside(); })} testId="send-out-open" />}
              {!noChat && (
                <>
                  {rule}
                  <div role="group" aria-labelledby={`${ids}-swarm`}>
                    <p id={`${ids}-swarm`} className="px-2.5 pb-1 pt-1.5 text-meta text-[var(--color-text-muted)]">{t('ui.SendOut.bySwarm')}</p>
                    {!/\.docx?$/i.test(fileName) && <Item icon="description" label={t('ui.SendOut.word')} onPick={pick(() => ask(t('ui.SendOut.wordRequest', { path: filePath })))} testId="send-out-word" />}
                    <Item icon="mail" label={t('ui.SendOut.mail')} onPick={pick(() => ask(t('ui.SendOut.mailRequest', { path: filePath })))} testId="send-out-mail" />
                    {destinations.map((d, i) => (
                      <div key={`${i}:${d.name}`} className="flex items-center" data-row role="none">
                        <Item icon="outbox" label={d.name} testId="send-out-destination"
                          onPick={pick(() => ask(t('ui.SendOut.destinationRequest', { path: filePath, name: d.name, how: d.how })))} />
                        <button type="button" role="menuitem" tabIndex={-1} data-aside className="icon-btn shrink-0 text-[var(--color-text-muted)] outline-none hover:text-[var(--color-text)] focus:bg-[var(--color-hover)] focus:text-[var(--color-text)]"
                          onClick={() => remove(d)} title={t('ui.SendOut.remove', { name: d.name })} aria-label={t('ui.SendOut.remove', { name: d.name })} data-testid="send-out-remove">
                          <span className="material-symbols-outlined icon-sm" aria-hidden>close</span>
                        </button>
                      </div>
                    ))}
                    {unread && <p className="px-2.5 py-1.5 text-meta text-[var(--color-text-muted)]" data-testid="send-out-unread">{t('ui.SendOut.unread')}</p>}
                    {destinations.length < DESTINATIONS_MAX
                      ? <Item ref={addRef} icon="add" label={t('ui.SendOut.add')} onPick={() => setView('add')} testId="send-out-add" />
                      : <p className="px-2.5 py-1.5 text-meta text-[var(--color-text-muted)]">{t('ui.SendOut.full', { max: DESTINATIONS_MAX })}</p>}
                  </div>
                </>
              )}
            </>
          ) : (
            <form
              className="flex flex-col gap-2 p-2"
              onSubmit={(e) => {
                e.preventDefault();
                const form = new FormData(e.currentTarget);
                const d = { name: String(form.get('name')).trim(), how: String(form.get('how')).trim() };
                if (!d.name || !d.how || saving) return;
                setSaving(true);
                void change(addDestination(d)).then((done) => { setSaving(false); if (done) setView((v) => (v === 'add' ? 'menu' : v)); });
              }}
            >
              <label className="text-meta text-[var(--color-text-muted)]">{t('ui.SendOut.name')}
                <input name="name" required pattern=".*\S.*" maxLength={DESTINATION_NAME_MAX} autoComplete="off" className={`${FIELD} mt-1`} placeholder={t('ui.SendOut.namePlaceholder')} data-testid="send-out-name" />
              </label>
              <label className="text-meta text-[var(--color-text-muted)]">{t('ui.SendOut.how')}
                <input name="how" required pattern=".*\S.*" maxLength={DESTINATION_HOW_MAX} autoComplete="off" className={`${FIELD} mt-1`} placeholder={t('ui.SendOut.howPlaceholder')} data-testid="send-out-how" />
              </label>
              <div className="flex justify-end gap-1.5">
                <button type="button" className="btn-sm btn-ghost" onClick={() => setView('menu')}>{t('common.button.cancel')}</button>
                <button type="submit" className="btn-sm btn-primary" disabled={saving} data-testid="send-out-keep">{t('common.button.save')}</button>
              </div>
            </form>
          )}
        </Popover>
      )}
    </>
  );
}
