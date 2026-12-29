/**
 * Clipboard utility for Tauri webview.
 *
 * `navigator.clipboard.writeText()` silently fails in Tauri's webview because
 * the webview context doesn't have clipboard permissions by default.
 *
 * Strategy (in order):
 *   1. Tauri invoke `copy_to_clipboard` — uses OS-native tools (pbcopy/xclip/PowerShell)
 *   2. navigator.clipboard.writeText (works in standard browsers, fails in Tauri)
 *   3. document.execCommand('copy') via a hidden textarea (legacy fallback)
 */

import { invoke } from '@tauri-apps/api/core';
import { isDesktop } from '../services/tauri';

/**
 * Copy text to the system clipboard.
 * Returns true on success, false on failure.
 * Logs the failing strategy to console.warn for debugging.
 */
export async function copyToClipboard(text: string): Promise<boolean> {
  // Attempt 1: Tauri native command (pbcopy / xclip / PowerShell)
  try {
    await invoke('copy_to_clipboard', { text });
    return true;
  } catch (e) {
    // Not in Tauri context or command failed — fall through
    console.debug('[clipboard] Tauri invoke failed:', e);
  }

  // Attempt 2: Modern Clipboard API (works in regular browsers)
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (e) {
      // Clipboard API denied — fall through to legacy method
      console.debug('[clipboard] navigator.clipboard.writeText failed:', e);
    }
  }

  // Attempt 3: Legacy execCommand fallback
  try {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    // Place off-screen to avoid visual flicker
    textarea.style.position = 'fixed';
    textarea.style.left = '-9999px';
    textarea.style.top = '-9999px';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.focus();
    textarea.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(textarea);
    if (!ok) {
      console.warn('[clipboard] All 3 strategies failed (Tauri invoke, Clipboard API, execCommand)');
    }
    return ok;
  } catch (e) {
    console.warn('[clipboard] All 3 strategies failed:', e);
    return false;
  }
}

/** The two forms of a copy: `html` for a mail, a Word file or a web editor, `text` for a plain field. */
export interface FormattedText { html: string; text: string }

/**
 * HTML longer than this the desktop shell puts on the clipboard. Given to the page's own
 * clipboard, WebKit first makes a page of it to see what is in it, on the page's thread and
 * whichever way it is given: about 0.3 ms for each 1,000 characters, 0.6 s for 2.4 million. (What
 * it looks for is not in ours: it is built from an allowed list.) In a browser there is no other way.
 */
const BY_SHELL_FROM = 200_000;
const goesByShell = (html: string) => html.length > BY_SHELL_FROM && isDesktop();

async function copyByShell({ html, text }: FormattedText): Promise<boolean> {
  try {
    await invoke('copy_rich_to_clipboard', { html, text });
    return true;
  } catch (e) {
    console.warn('[clipboard] formatted copy by the shell failed:', e);
    return false;
  }
}

/**
 * Copy formatted text. Returns whether the formatted copy was made; it never falls back to
 * plain text alone, which would be another thing than what was asked for.
 *
 * Call it while the click is being handled, with nothing awaited before it: WebKit (the
 * packaged app's webview) lets a page write the clipboard only then. The `copy` event is
 * first because it works in that webview, which refuses the Clipboard API, and in a page
 * served over plain http, which has none. What is not made yet: `copyRichWhenReady`.
 */
export async function copyRichToClipboard(html: string, text: string): Promise<boolean> {
  if (goesByShell(html) && await copyByShell({ html, text })) return true;
  if (copyByEvent(html, text)) return true;
  return copyByApi(Promise.resolve({ html, text }));
}

/**
 * The same of something that is still being made, called while the click is being handled too:
 * the shell writes at any time, and the Clipboard API takes a promise. Where there is neither
 * (plain http), the `copy` event is tried at the end; Chromium allows it for a few seconds.
 * Throws what *making* does.
 */
export async function copyRichWhenReady(making: Promise<FormattedText>): Promise<boolean> {
  if (isDesktop()) {
    const made = await making;
    return await copyByShell(made) || copyByEvent(made.html, made.text);
  }
  if (await copyByApi(making)) return true;
  const { html, text } = await making;
  return copyByEvent(html, text);
}

/** Put it on the clipboard of a `copy` event that is being handled. */
export function copyInEvent(data: DataTransfer, made: FormattedText): void {
  data.setData('text/plain', made.text);
  if (!goesByShell(made.html)) data.setData('text/html', made.html);
  // after the event, whose own text would replace it; without the shell that text stays
  else setTimeout(() => { void copyByShell(made); }, 0);
}

async function copyByApi(making: Promise<FormattedText>): Promise<boolean> {
  try {
    const form = (type: string, of: (made: FormattedText) => string) => making.then((made) => new Blob([of(made)], { type }));
    await navigator.clipboard.write([new ClipboardItem({
      'text/html': form('text/html', (made) => made.html),
      'text/plain': form('text/plain', (made) => made.text),
    })]);
    return true;
  } catch (e) {
    console.warn('[clipboard] formatted copy failed:', e);
    return false;
  }
}

function copyByEvent(html: string, text: string): boolean {
  const back = document.activeElement;
  // WebKit fires no copy event when nothing is selected (what is does not matter: the whole text
  // in here would be laid out first, 0.6 s for 2 MB)
  const holder = document.createElement('textarea');
  holder.value = ' ';
  holder.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0';
  document.body.appendChild(holder);
  let set = false;
  const onCopy = (e: ClipboardEvent) => {
    if (!e.clipboardData) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    e.clipboardData.setData('text/html', html);
    e.clipboardData.setData('text/plain', text);
    set = true;
  };
  document.addEventListener('copy', onCopy, true);
  try {
    holder.focus({ preventScroll: true });
    holder.select();
    return document.execCommand('copy') && set;
  } catch {
    return false;
  } finally {
    document.removeEventListener('copy', onCopy, true);
    holder.remove();
    if (back instanceof HTMLElement) back.focus({ preventScroll: true });
  }
}
