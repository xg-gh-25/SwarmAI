/**
 * The hourly backup on this machine (backend core/store_restore, `/system/store-backup`):
 * whether it runs, the ones there are, one folder of one of them, and putting a file or
 * folder back. The person's only, reads too: they carry the caller key.
 *
 * @exports storeBackupService, StoreBackup, BackupEntry, BackupFolder, GotBack, backupRefusal
 */
import api, { isApiError } from './api';

export interface StoreBackup {
  /** this SwarmAI takes one every hour */
  enabled: boolean;
  last_at: string | null;
  /** the last run left one; null while one runs and before the first */
  last_ok: boolean | null;
  last_error: 'low_disk' | 'failed' | null;
  count: number;
  oldest_at: string | null;
  /** the folder they are in */
  path: string;
  /** newest first */
  snapshots: Array<{ name: string; at: string }>;
}

export interface BackupEntry {
  name: string;
  /** what to ask for: relative to the workspace */
  path: string;
  kind: 'folder' | 'file' | 'link';
  size: number | null;
  /** something of that name is in the workspace now */
  exists: boolean;
}

export interface BackupFolder {
  snapshot: string; path: string; entries: BackupEntry[];
  total: number;
  /** more are in it than were sent */
  cut: boolean;
}

export interface GotBack {
  snapshot: string; restored: string;
  /** what was there, under its new name */
  kept_as: string[];
}

export const storeBackupService = {
  async overview(): Promise<StoreBackup> {
    return (await api.get<StoreBackup>('/system/store-backup', { callerKeyOnRead: true })).data;
  },
  async files(snapshot: string, path: string): Promise<BackupFolder> {
    return (await api.get<BackupFolder>('/system/store-backup/files', { params: { snapshot, path }, callerKeyOnRead: true })).data;
  },
  async restore(snapshot: string, path: string): Promise<GotBack> {
    return (await api.post<GotBack>('/system/store-backup/restore', { snapshot, path })).data;
  },
};

/** Why it was refused (the backend's `BackupRefused.code`), or null for any other failure. */
export function backupRefusal(e: unknown): string | null {
  const detail = isApiError(e) ? (e.response.data as { detail?: { code?: unknown } } | undefined)?.detail : undefined;
  return typeof detail?.code === 'string' ? detail.code : null;
}
