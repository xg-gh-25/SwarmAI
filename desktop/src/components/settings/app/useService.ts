/**
 * useService — the background service as this app sees it, and what it needs from the machine.
 *
 * The desktop shell knows it best (and whether it runs on when the app is closed); without the
 * shell (a Hive's web UI, a dev build) the health route is asked. Node.js and Python are
 * checked by the shell, only in the installed desktop app.
 *
 * @exports useService, useTools
 */
import { useCallback, useEffect, useState } from 'react';
import { getApiBaseUrl, getBackendPort, isDesktop, tauriService, type BackendStatus } from '../../../services/tauri';

const DEV = import.meta.env.DEV;
export const hasTools = () => !DEV && isDesktop();

async function read(): Promise<BackendStatus> {
  try { return await tauriService.getBackendStatus(); } catch { /* no shell: asked below */ }
  const port = getBackendPort();
  try {
    const answer = await fetch(`${getApiBaseUrl()}/health`, { signal: AbortSignal.timeout(2000) });
    if (!answer.ok) return { running: false, port, is_daemon_mode: false };
    const mode = ((await answer.json()) as { mode?: string }).mode || 'daemon';
    return { running: true, port, is_daemon_mode: mode === 'daemon' || mode === 'hive' };
  } catch { return { running: false, port, is_daemon_mode: false }; }
}

/** null until it is known. */
export function useService(): { service: BackendStatus | null; again: () => void } {
  const [service, setService] = useState<BackendStatus | null>(null);
  const again = useCallback(() => { void read().then(setService); }, []);
  useEffect(() => { again(); }, [again]);
  return { service, again };
}

/** A version, null when it is not installed, undefined while it is checked. */
export interface Tools { node?: string | null; python?: string | null }

export function useTools(): { tools: Tools; checking: boolean; again: () => void } {
  const [tools, setTools] = useState<Tools>({});
  const [checking, setChecking] = useState(false);
  const again = useCallback(() => {
    if (!hasTools()) return;
    setChecking(true);
    void Promise.all([tauriService.checkNodejsVersion().catch(() => null), tauriService.checkPythonVersion().catch(() => null)])
      .then(([node, python]) => { setTools({ node, python }); setChecking(false); });
  }, []);
  useEffect(() => { again(); }, [again]);
  return { tools, checking, again };
}
