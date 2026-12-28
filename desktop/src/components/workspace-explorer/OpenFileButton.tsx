/**
 * OpenFileButton — Opens a native file picker dialog to select any file on disk.
 *
 * Uses @tauri-apps/plugin-dialog (already registered in Rust capabilities).
 * Falls back gracefully in non-Tauri environments (dev mode with browser).
 * The file opens beside the page. `useOpenFileKey` is Cmd/Ctrl+O for the page: it works at every
 * location, the button stands only at one.
 *
 * @exports OpenFileButton, useOpenFileKey
 */

import { useEffect } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { Act } from '../look';
import { pageFiles } from '../places/pageFiles';
import { pathToOpen } from './openPath';

const show = (path: string) => pageFiles.open('outputs', { path });

async function pickFile(t: TFunction) {
  try {
    // Dynamic import — only loads in Tauri runtime
    const { open } = await import('@tauri-apps/plugin-dialog');
    const selected = await open({
      multiple: false,
      title: t('explorer.openFileDialogTitle'),
    });
    if (selected && typeof selected === 'string') {
      show(await pathToOpen(selected));
    }
  } catch (err) {
    // Non-Tauri environment (dev mode) — fall back to browser file input
    console.warn('[OpenFileButton] Tauri dialog unavailable:', err);
    const input = document.createElement('input');
    input.type = 'file';
    input.onchange = () => {
      const file = input.files?.[0];
      if (file) {
        // a browser gives no path: a workspace file is found by its name
        void pathToOpen(file.name).then(show);
      }
    };
    input.click();
  }
}

export function useOpenFileKey(): void {
  const { t } = useTranslation();
  useEffect(() => {
    const on = () => { void pickFile(t); };
    document.addEventListener('swarm:open-file-dialog', on);
    return () => document.removeEventListener('swarm:open-file-dialog', on);
  }, [t]);
}

export function OpenFileButton() {
  const { t } = useTranslation();
  return (
    <Act icon="folder_open" onClick={() => { void pickFile(t); }} title={t('explorer.openFileShortcut')} aria-label={t('explorer.openFile')} data-testid="open-file-button" />
  );
}
