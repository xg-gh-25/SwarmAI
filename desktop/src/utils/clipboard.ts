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

/**
 * Copy formatted text: `html` for a mail, a Word file or a web editor, `text` for a plain
 * field. Returns whether the formatted copy was made; it never falls back to plain text
 * alone, which would be another thing than what was asked for.
 *
 * Call it while the click is being handled, with nothing awaited before it: WebKit (the
 * packaged app's webview) lets a page write the clipboard only then. The `copy` event is
 * first because it works in that webview, which refuses the Clipboard API, and in a page
 * served over plain http, which has none.
 */
export async function copyRichToClipboard(html: string, text: string): Promise<boolean> {
  if (copyByEvent(html, text)) return true;
  try {
    await navigator.clipboard.write([new ClipboardItem({
      'text/html': new Blob([html], { type: 'text/html' }),
      'text/plain': new Blob([text], { type: 'text/plain' }),
    })]);
    return true;
  } catch (e) {
    console.warn('[clipboard] formatted copy failed:', e);
    return false;
  }
}

function copyByEvent(html: string, text: string): boolean {
  const back = document.activeElement;
  // WebKit fires no copy event when nothing is selected
  const holder = document.createElement('textarea');
  holder.value = text || ' ';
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
