/**
 * Non-blocking banner that reflects background daemon upgrade status.
 *
 * Subscribes to three Tauri events dispatched by the Rust-side
 * `sync_daemon_version_background` helper (see `desktop/src-tauri/src/lib.rs`):
 *   - `backend-upgrading`      — shows "Upgrading backend…" toast
 *   - `backend-upgraded`       — briefly shows "Backend upgraded" then hides (4s)
 *   - `backend-upgrade-failed` — shows "Upgrade failed" with the error,
 *                                 auto-dismisses after 8s
 *   - `backend-newer-than-app` — the app is older than its backend, which it
 *                                 therefore keeps (`note_backend_newer`): a
 *                                 notice naming both versions that stays until
 *                                 dismissed. Also read once on mount from the
 *                                 `backend_newer_than_app` command, because the
 *                                 decision can come before this listens.
 *
 * Renders OUTSIDE the `BackendStartupOverlay` — the overlay's dismissal is
 * based solely on `/health` readiness, completely independent of whether
 * a background upgrade is in flight. This decoupling is load-bearing for
 * the daemon-startup-timeout-regression fix (v1.9.1): it guarantees that
 * a drifted-but-healthy daemon never causes the overlay to time out.
 *
 * Key exports:
 * - ``BackendUpgradeBanner`` — default export, the banner React component
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { listen, UnlistenFn } from '@tauri-apps/api/event';
import { invoke } from '@tauri-apps/api/core';
import { isDesktop } from '../../services/tauri';

type BannerState =
  | { kind: 'idle' }
  | { kind: 'upgrading'; from: string; to: string }
  | { kind: 'upgraded'; version: string }
  | { kind: 'failed'; error: string };

interface UpgradingPayload { from: string; to: string }
interface UpgradedPayload  { version: string }
interface AppOlderPayload { app: string; backend: string }

export default function BackendUpgradeBanner() {
  const { t } = useTranslation();
  const [state, setState] = useState<BannerState>({ kind: 'idle' });
  const [appOlder, setAppOlder] = useState<AppOlderPayload | null>(null);
  const [appOlderDismissed, setAppOlderDismissed] = useState(false);

  useEffect(() => {
    if (!isDesktop()) return;

    const unlisteners: UnlistenFn[] = [];
    let autoHideTimer: ReturnType<typeof setTimeout> | undefined;
    let disposed = false;

    // a listener registered after unmount is removed at once, never leaked
    const keep = (un: UnlistenFn) => { if (disposed) un(); else unlisteners.push(un); };

    (async () => {
      keep(await listen<AppOlderPayload>('backend-newer-than-app', (e) => {
        setAppOlder(e.payload);
      }));
      keep(await listen<UpgradingPayload>('backend-upgrading', (e) => {
        if (autoHideTimer) clearTimeout(autoHideTimer);
        setState({ kind: 'upgrading', from: e.payload.from, to: e.payload.to });
      }));
      keep(await listen<UpgradedPayload>('backend-upgraded', (e) => {
        if (autoHideTimer) clearTimeout(autoHideTimer);
        setState({ kind: 'upgraded', version: e.payload.version });
        autoHideTimer = setTimeout(() => setState({ kind: 'idle' }), 4000);
      }));
      keep(await listen<string>('backend-upgrade-failed', (e) => {
        if (autoHideTimer) clearTimeout(autoHideTimer);
        setState({ kind: 'failed', error: String(e.payload) });
        autoHideTimer = setTimeout(() => setState({ kind: 'idle' }), 8000);
      }));
      // after the listeners: a notice raised before this mounted
      try {
        const known = await invoke<AppOlderPayload | null>('backend_newer_than_app');
        if (known && !disposed) setAppOlder((cur) => cur ?? known);
      } catch {
        // an app without the command: only the event can tell
      }
    })();

    return () => {
      disposed = true;
      unlisteners.forEach((un) => un());
      if (autoHideTimer) clearTimeout(autoHideTimer);
    };
  }, []);

  const showAppOlder = appOlder !== null && !appOlderDismissed;
  if (state.kind === 'idle' && !showAppOlder) return null;

  if (showAppOlder) {
    return (
      <div
        className="fixed top-3 right-3 z-40 max-w-sm px-4 py-2 rounded-lg shadow-lg bg-[var(--color-card)] border border-[var(--color-border)] text-sm"
        role="status"
        aria-live="polite"
        data-testid="app-older-notice"
      >
        <p className="text-[var(--color-text)]">
          {t('ui.BackendUpgradeBanner.appOlder', { app: appOlder.app, backend: appOlder.backend })}
        </p>
        <button
          type="button"
          className="mt-1 text-xs text-[var(--color-text-muted)] hover:text-[var(--color-text)] underline"
          onClick={() => setAppOlderDismissed(true)}
        >
          {t('ui.BackendUpgradeBanner.dismiss')}
        </button>
      </div>
    );
  }

  return (
    <div
      className="fixed top-3 right-3 z-40 max-w-sm px-4 py-2 rounded-lg shadow-lg bg-[var(--color-card)] border border-[var(--color-border)] text-sm"
      role="status"
      aria-live="polite"
    >
      {state.kind === 'upgrading' && (
        <span className="text-[var(--color-text-muted)]">
          {state.from === state.to
            ? t('ui.BackendUpgradeBanner.updatingBuild', { version: state.to })
            : t('ui.BackendUpgradeBanner.upgrading', { from: state.from, to: state.to })}
        </span>
      )}
      {state.kind === 'upgraded' && (
        <span className="text-[var(--color-success,#22c55e)]">
          {t('ui.BackendUpgradeBanner.upgraded', { version: state.version })}
        </span>
      )}
      {state.kind === 'failed' && (
        <span className="text-[var(--color-error,#ef4444)]">
          {t('ui.BackendUpgradeBanner.failed', { error: state.error })}
        </span>
      )}
    </div>
  );
}
