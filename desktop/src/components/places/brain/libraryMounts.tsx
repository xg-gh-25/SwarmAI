/**
 * libraryMounts — the folders the person added to the library: what each is, whether a search
 * reaches it, when it was last read; and adding one (the system's folder picker, POST
 * /library/mounts). All of it is quiet: an old reading is a date (the file itself is read when
 * it is found), and a folder that is gone has nothing to decide here.
 *
 * @exports LibraryMounts, mountPollMs, MOUNT_WATCH_MS
 */
import { useState } from 'react';
import { useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import api from '../../../services/api';
import { overlayQuery } from '../../layout/overlayQueries';
import { Act, Icon } from '../../look';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { pad } from '../../layout/libraryRecent';
import { errorText, toast } from './betterParts';
import type { MountRow, MountsList } from './libraryData';

const MOUNT_POLL_MS = 3000;
export const MOUNT_WATCH_MS = 10 * 60 * 1000;

/** How often the folders are asked for again: only while one was just added and is not read yet. */
export function mountPollMs(data: MountsList | undefined, watchUntil: number, now: number): number | false {
  if (now >= watchUntil || !data) return false;
  const waiting = data.mounts.some((m) => (m.kind === 'code' || m.kind === 'docs') && m.enabled && !m.last_synced && m.health !== 'missing');
  return waiting ? MOUNT_POLL_MS : false;
}

export function LibraryMounts({ mounts, onReading }: { mounts: UseQueryResult<MountsList>; onReading: () => void }) {
  const { t } = useTranslation();
  const rows = mounts.data?.mounts;
  return (
    <div data-testid="library-mounts">
      {rows ? rows.map((m) => <Mount key={m.id} m={m} />) : mounts.isError
        ? <OverlayError compact className="m-2" testid="library-mounts-error" retryTestid="library-mounts-retry" message={t('ui.LibraryView.mountsFailed')} onRetry={() => { void mounts.refetch(); }} />
        : <OverlayLoading testid="library-mounts-loading" />}
      {rows?.length === 0 && <p className="bv-none bv-pad" data-testid="library-mounts-none">{t('ui.LibraryView.mountsNone')}</p>}
      <AddFolder onReading={onReading} />
    </div>
  );
}

/** A UTC stamp without a zone as a Date (null when absent or unreadable). */
function utc(s: string | null | undefined): Date | null {
  if (!s) return null;
  const d = new Date(`${s.replace(' ', 'T')}${/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? '' : 'Z'}`);
  return Number.isNaN(d.getTime()) ? null : d;
}

function nameOf(m: MountRow): string {
  if (m.kind === 'url') { try { return new URL(m.path).hostname || m.path; } catch { /* no address: its last part */ } }
  return m.path.split('/').filter(Boolean).pop() ?? m.path;
}

function Mount({ m }: { m: MountRow }) {
  const { t } = useTranslation();
  const missing = m.health === 'missing';
  const read = utc(m.last_synced);
  const state = missing ? t('ui.LibraryView.mountMissing') : m.last_synced ? t('ui.LibraryView.mountRead')
    : m.kind === 'docs' ? t('ui.LibraryView.mountNoText') : t('ui.LibraryView.mountNotRead');
  let when = '';
  if (read) {
    const days = Math.floor((Date.now() - read.getTime()) / 86_400_000);
    when = m.health !== 'stale' ? t('ui.LibraryView.readOn', { date: `${pad(read.getMonth() + 1)}-${pad(read.getDate())}` })
      : days < 1 ? t('ui.LibraryView.readToday') : t('ui.LibraryView.readAgo', { count: days });
  }
  return (
    <div className="lk-row bv-mount" data-testid={`library-mount-${m.id}`} data-indexed={!!m.last_synced} data-health={m.health}>
      <span className="lk-mark" data-hue={!missing && m.last_synced && m.health === 'fresh' ? 1 : 5}><Icon n={m.kind === 'code' ? 'code' : m.kind === 'url' ? 'language' : 'folder'} size="xs" /></span>
      <span className="lk-say"><span>{nameOf(m)}</span><small className="lk-cut" title={m.path}>{m.path}</small></span>
      <p><span data-testid={`library-mount-state-${m.id}`}>{t(`ui.LibraryView.mountKind_${m.kind}`)} · {state}</span>
        {when && <span data-testid={`library-mount-sync-${m.id}`}>{when}</span>}</p>
    </div>
  );
}

function AddFolder({ onReading }: { onReading: () => void }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient();
  const add = async (path: string) => {
    try {
      const { data: d } = await api.post<{ kind: string; status?: string; symbols?: number; chunks?: number }>(`/library/mounts?path=${encodeURIComponent(path)}`);
      const code = d.kind === 'code', n = (code ? d.symbols : d.chunks) ?? 0;
      if (d.status === 'indexing') onReading();
      // a folder with nothing to read is not found by any search: said
      toast(d.status === 'indexing' ? t(code ? 'ui.LibraryView.addedCodeReading' : 'ui.LibraryView.addedDocsReading')
        : n === 0 ? t(code ? 'ui.LibraryView.addedCodeEmpty' : 'ui.LibraryView.addedDocsEmpty')
          : t(code ? 'ui.LibraryView.addedCode' : 'ui.LibraryView.addedDocs', { count: n }));
      void qc.invalidateQueries({ queryKey: overlayQuery.libraryMounts().queryKey });
    } catch (e) {
      toast(errorText(e) || t('ui.LibraryView.addFailed'), 'warning');
    }
  };
  const pick = async () => {
    setBusy(true);
    try {
      const { open } = await import('@tauri-apps/plugin-dialog');
      const picked = await open({ directory: true, multiple: false, title: t('ui.LibraryView.addTitle') });
      if (typeof picked === 'string') await add(picked);
    } catch {
      toast(t('ui.LibraryView.addInChat'));   // no folder picker here (a browser): how it is done in a chat
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="bv-pad"><Act small icon="create_new_folder" disabled={busy} onClick={() => { void pick(); }} data-testid="library-add-folder">{t('ui.LibraryView.addFolder')}</Act></div>
  );
}
