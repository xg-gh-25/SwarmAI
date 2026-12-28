/**
 * settingsData — what the settings pages and the list beside them read, each once: the app's
 * settings (`useConfig`), the AWS account (`accountQuery`), the app's version
 * (`useAppVersion`), whether a newer one is out (`useUpdateCheck`) and how far it is
 * (`useUpdateInstall`).
 *
 * `useConfig().put` writes one or more settings and keeps the answer, which holds them all.
 * Writes go out one after another, so an older answer never replaces a newer one.
 *
 * @exports configQuery, accountQuery, worktreeQuery, useConfig, useAppVersion, useUpdateCheck,
 *   useUpdateInstall
 */
import { useCallback, useSyncExternalStore } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getVersion } from '@tauri-apps/api/app';
import { awsAccountService } from '../../services/awsAccount';
import { settingsService, type SettingsConfig } from '../../services/settings';
import { worktreeBaseService } from '../../services/worktreeBase';
import { isDesktop } from '../../services/tauri';
import { currentInstall, lastUpdateCheck, onUpdateChange } from '../../services/updater';

const often = { staleTime: 20_000, retry: false } as const;
export const configQuery = { queryKey: ['settings-config'], queryFn: () => settingsService.getAPIConfiguration(), ...often };
export const accountQuery = { queryKey: ['settings-account'], queryFn: () => awsAccountService.get(), ...often };
export const worktreeQuery = { queryKey: ['settings-worktree-base'], queryFn: () => worktreeBaseService.status(), ...often };

let last: Promise<unknown> = Promise.resolve();
/** Runs `write` after the ones before it, whatever became of them. */
function inTurn<T>(write: () => Promise<T>): Promise<T> {
  const mine = last.then(write, write);
  last = mine.catch(() => undefined);
  return mine;
}

export interface Config {
  config: SettingsConfig | undefined;
  /** it could not be read, and nothing is shown for it */
  failed: boolean;
  reload: () => void;
  put: (update: Record<string, unknown>) => Promise<SettingsConfig>;
  /** the update is made from what is stored now, not from what this page last saw */
  change: (make: (now: SettingsConfig) => Record<string, unknown> | null) => Promise<void>;
}

/** Read again whenever a page is opened: another window or the agent may have changed it. */
export function useConfig(): Config {
  const qc = useQueryClient();
  const { data, isError, refetch } = useQuery({ ...configQuery, refetchOnMount: 'always' });
  const keep = useCallback((next: SettingsConfig) => {
    // a read that began before this write ended would bring the old values back
    void qc.cancelQueries({ queryKey: configQuery.queryKey });
    qc.setQueryData<SettingsConfig>(configQuery.queryKey, (was) => ({ ...was, ...next }));
    return next;
  }, [qc]);
  const put = useCallback((update: Record<string, unknown>) =>
    inTurn(async () => keep(await settingsService.updateAPIConfiguration(update))), [keep]);
  const change = useCallback<Config['change']>((make) => inTurn(async () => {
    const update = make(await settingsService.getAPIConfiguration());
    if (update) keep(await settingsService.updateAPIConfiguration(update));
  }), [keep]);
  return { config: data, failed: isError && !data, reload: () => { void refetch(); }, put, change };
}

const DEV = import.meta.env.DEV;

async function readVersion(): Promise<string> {
  if (DEV) return 'dev';
  if (isDesktop()) return getVersion();
  // a Hive in the browser: the backend's own
  const answer = await fetch('/health', { signal: AbortSignal.timeout(2000) });
  return ((await answer.json()) as { version?: string }).version ?? '';
}

/** '' while it is not known. */
export function useAppVersion(): string {
  return useQuery({ queryKey: ['app-version'], queryFn: readVersion, staleTime: Infinity, retry: false }).data ?? '';
}

/** What the last look for a newer version found, whoever looked (the app does at its start). */
export const useUpdateCheck = () => useSyncExternalStore(onUpdateChange, lastUpdateCheck);
/** The newer version being got or already installed, whoever started it. */
export const useUpdateInstall = () => useSyncExternalStore(onUpdateChange, currentInstall);
