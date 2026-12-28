import { check, Update } from '@tauri-apps/plugin-updater';
import { relaunch } from '@tauri-apps/plugin-process';
import { invoke } from '@tauri-apps/api/core';

export interface UpdateProgress {
  downloaded: number;
  total: number | null;
  percentage: number;
}

export interface UpdateInfo {
  version: string;
  date: string | null;
  body: string | null;
}

/** The last check that got an answer: the newer version, or null when this is the newest.
 *  Undefined before one did. */
let found: { update: Update | null } | undefined;

/** The download and installing of it: one for the whole app, whoever started it (the pop-up at
 *  the start or the settings page), so it is never started twice and never offered again. */
export interface UpdateInstall {
  phase: 'downloading' | 'ready' | 'failed';
  progress: UpdateProgress | null;
  error?: unknown;
}
let install: UpdateInstall | undefined;
let running: Promise<void> | null = null;

const listeners = new Set<() => void>();
const tell = () => listeners.forEach((l) => l());

export const lastUpdateCheck = () => found;
export const currentInstall = () => install;
/** Called when either changes. */
export function onUpdateChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/**
 * Check for available updates
 * Returns null if no update available
 * Throws error if check fails
 */
export async function checkForUpdates(): Promise<Update | null> {
  console.log('[Updater] Checking for updates...');
  const update = await check();
  found = { update };
  if (install?.phase === 'failed') install = undefined;
  tell();
  console.log('[Updater] Check result:', update ? `Update available: ${update.version}` : 'No update available');
  return update;
}

/**
 * Get update info in a friendly format
 */
export function getUpdateInfo(update: Update): UpdateInfo {
  return {
    version: update.version,
    date: update.date ?? null,
    body: update.body ?? null,
  };
}

const watching = new Set<(progress: UpdateProgress) => void>();

/**
 * Download and install an update with progress tracking. Asked for while it is under way, it
 * follows that one; once installed there is nothing left to do but restart.
 */
export async function downloadAndInstallUpdate(
  update: Update,
  onProgress?: (progress: UpdateProgress) => void
): Promise<void> {
  if (install?.phase === 'ready') return;
  if (onProgress) watching.add(onProgress);
  try {
    running ??= getAndInstall(update);
    await running;
  } finally {
    if (onProgress) watching.delete(onProgress);
  }
}

async function getAndInstall(update: Update): Promise<void> {
  const say = (next: UpdateInstall) => { install = next; tell(); };
  say({ phase: 'downloading', progress: null });
  try {
    await download(update, (progress) => {
      say({ phase: 'downloading', progress });
      watching.forEach((w) => w(progress));
    });
    say({ phase: 'ready', progress: null });
  } catch (error) {
    say({ phase: 'failed', progress: null, error });
    throw error;
  } finally {
    running = null;
  }
}

async function download(update: Update, onProgress: (progress: UpdateProgress) => void): Promise<void> {
  let downloaded = 0;
  let contentLength: number | null = null;

  await update.downloadAndInstall((event) => {
    switch (event.event) {
      case 'Started':
        contentLength = event.data.contentLength ?? null;
        onProgress({
          downloaded: 0,
          total: contentLength,
          percentage: 0,
        });
        break;
      case 'Progress': {
        downloaded += event.data.chunkLength;
        const percentage = contentLength
          ? Math.round((downloaded / contentLength) * 100)
          : 0;
        onProgress({
          downloaded,
          total: contentLength,
          percentage,
        });
        break;
      }
      case 'Finished':
        onProgress({
          downloaded,
          total: downloaded,
          percentage: 100,
        });
        break;
    }
  });
}

/**
 * Restart the application to apply the update
 * On Windows, this first stops the backend process to release file handles
 */
export async function restartApp(): Promise<void> {
  // Stop the backend first to release file handles (important for Windows updates)
  try {
    console.log('[Updater] Stopping backend before restart...');
    await invoke('stop_backend');
    console.log('[Updater] Backend stopped, proceeding with relaunch');
  } catch (err) {
    console.warn('[Updater] Failed to stop backend, proceeding anyway:', err);
  }

  await relaunch();
}

/**
 * Format bytes to human readable string
 */
export function formatBytes(bytes: number): string {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(1))} ${sizes[i]}`;
}
