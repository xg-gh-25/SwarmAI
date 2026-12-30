/**
 * The backups on this machine (backend core/store_restore, `/system/store-backup`): whether they
 * run, the ones there are of the files and of the databases, their size and what is in none, one
 * folder of one of them, putting a file or folder back, and going back to a copy of a database.
 * The person's only, reads too: they carry the caller key.
 *
 * @exports storeBackupService, StoreBackup, DatabaseBackup, GoingBack, BackupEntry, BackupFolder, GotBack, backupRefusal
 */
import api, { isApiError } from './api';

/** `data.db`: chats, sessions, ToDos; `ingestion.db`: what was learned. */
export type Database = 'data.db' | 'ingestion.db';

export interface DatabaseBackup {
  store: Database;
  last_at: string | null;
  /** why the last try made none */
  last_error: 'low_disk' | 'failed' | null;
  count: number;
  oldest_at: string | null;
  /** newest first; `why`: the change it was made before, empty for the daily one */
  copies: Array<{ name: string; at: string; why: string; bytes: number }>;
}

/** A copy of a database on its way back: it is put in place at the backend's next start. */
export interface GoingBack {
  store: Database;
  copy: string;
  at: string | null;
  state: 'preparing' | 'waiting' | 'failed';
  code: 'no_space' | 'failed' | 'not_placed' | null;
}

export interface StoreBackup {
  /** this SwarmAI takes one every hour */
  enabled: boolean;
  last_at: string | null;
  /** why the last run left none, or (`low_disk_part`) not a full one; null when it left one, runs now or never ran */
  last_error: 'low_disk' | 'low_disk_part' | 'failed' | null;
  count: number;
  oldest_at: string | null;
  /** the folder they are in */
  path: string;
  /** of the files, newest first */
  snapshots: Array<{ name: string; at: string }>;
  databases: DatabaseBackup[];
  /** all backups on the disk, measured once a day; null before that */
  used_bytes: number | null;
  /** folders of the workspace in no backup; `media`: left out for their size */
  not_covered: Array<{ path: string; media: boolean }>;
  going_back: GoingBack | null;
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
  /** Gets the copy ready for the next start; how far it is: `overview().going_back`. */
  async goBack(store: Database, copy: string): Promise<GoingBack> {
    return (await api.post<GoingBack>('/system/store-backup/databases/go-back', { store, copy_name: copy })).data;
  },
  /** Takes that choice back. */
  async stay(store: Database): Promise<void> {
    await api.post('/system/store-backup/databases/stay', { store });
  },
};

/** Why it was refused (the backend's `BackupRefused.code`), or null for any other failure. */
export function backupRefusal(e: unknown): string | null {
  const detail = isApiError(e) ? (e.response.data as { detail?: { code?: unknown } } | undefined)?.detail : undefined;
  return typeof detail?.code === 'string' ? detail.code : null;
}
