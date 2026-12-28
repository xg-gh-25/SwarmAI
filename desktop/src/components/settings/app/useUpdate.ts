/**
 * useUpdate — a newer version of the app: look for one, download and install it, restart into
 * it. What the last look found and how far the download is are kept for the whole app
 * (services/updater): one the app found at its start waits here too, and leaving the page
 * loses neither.
 *
 * @exports useUpdate, UpdateFlow
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { checkForUpdates, downloadAndInstallUpdate, type UpdateProgress } from '../../../services/updater';
import { useUpdateCheck, useUpdateInstall } from '../settingsData';

export interface UpdateFlow {
  state: 'idle' | 'checking' | 'available' | 'downloading' | 'ready' | 'error';
  /** the newer version, once one is known */
  version: string | null;
  /** the last look said this is the newest */
  newest: boolean;
  progress: UpdateProgress | null;
  error: string;
  check: () => Promise<void>;
  download: () => Promise<void>;
}

export function useUpdate(): UpdateFlow {
  const { t } = useTranslation();
  const found = useUpdateCheck();
  const install = useUpdateInstall();
  const update = found?.update ?? null;
  const [looking, setLooking] = useState(false);
  const [lookFailed, setLookFailed] = useState<unknown>(null);
  const failed = lookFailed ?? (install?.phase === 'failed' ? install.error ?? true : null);

  const state: UpdateFlow['state'] = install && install.phase !== 'failed' ? install.phase
    : looking ? 'checking' : failed ? 'error' : update ? 'available' : 'idle';
  const check = async () => {
    setLooking(true);
    setLookFailed(null);
    try { await checkForUpdates(); } catch (e) { setLookFailed(e ?? true); } finally { setLooking(false); }
  };
  // how it ended is in `install`, for whoever shows it
  const download = async () => {
    setLookFailed(null);
    if (update) await downloadAndInstallUpdate(update).catch(() => undefined);
  };
  return {
    state, version: update?.version ?? null, newest: !!found && !update && state !== 'error', progress: install?.progress ?? null,
    error: failed instanceof Error ? failed.message : t('ui.Settings.updateFailed'), check, download,
  };
}
