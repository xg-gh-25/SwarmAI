/**
 * ShipConfirmPanel — the person confirms a repository's new push rules (design
 * docs/design/2026-12-01-ship-loop.md §5.1, part D's guard). A landing that changes
 * ``[ship]`` in ``.swarmai/pipeline.toml``, a file it guards or a line switching a scan off
 * is held (``hold.by == "ship_change"``) and is one Needs You item; its row opens this panel
 * in place (NeedsYouRow ``opensShipConfirm``).
 *
 * The decision: "do these rules hold for every later push?". It shows what the hold says
 * changed (the engine's own words: data), opens the pipeline file in the Canvas, gives the
 * git command that shows the whole change, and Confirm (POST /ship/confirm-settings, the
 * person only, from that click). Refusing is not a button: the change stays held until its
 * owner lands a fix, and the item stays.
 *
 * Exports: ShipConfirmPanel, ShipConfirmTarget
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { extractErrorResponse } from '../../services/api';
import { shipService } from '../../services/ship';
import { repoName } from './shipState';

const muted = 'text-[var(--color-text-muted)]';

export interface ShipConfirmTarget { repo: string; branch: string | null; landing: string }

function quote(s: string): string {
  return /^[A-Za-z0-9_./@:+-]+$/.test(s) ? s : `'${s.replace(/'/g, `'\\''`)}'`;
}

export function ShipConfirmPanel({ target, why, onLeave }: {
  target: ShipConfirmTarget; why: string | null;
  /** the file opened in the Canvas: the surface the panel is in steps aside */
  onLeave?: () => void;
}) {
  const { t } = useTranslation();
  const [sha, setSha] = useState<string | null>(null);
  const [branch, setBranch] = useState<string | null>(target.branch);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    let alive = true;
    // the landing's commit, for the diff command (the item names the landing by its id)
    shipService.status(target.repo).then((s) => {
      if (!alive) return;
      setSha(s.unshipped.find((u) => u.id === target.landing)?.new ?? null);
      setBranch((b) => b ?? s.branch);
    }).catch(() => { /* the command falls back to the landing id */ });
    return () => { alive = false; };
  }, [target.repo, target.landing]);

  const confirm = async () => {
    setBusy(true); setError(null);
    try {
      await shipService.confirmSettings(target.repo, target.landing);
      setDone(true);
    } catch (e) {
      setError(extractErrorResponse(e).message);
    } finally { setBusy(false); }
  };

  const file = `${target.repo.replace(/[\\/]+$/, '')}/.swarmai/pipeline.toml`;
  // every part quoted: the branch and the landing come from the ledger, and the person
  // may paste this into a shell
  const diff = `git -C ${quote(target.repo)} diff ${quote(`origin/${branch ?? 'main'}`)} ${quote(sha ? sha.slice(0, 12) : `<${target.landing}>`)}`;
  return (
    <div className="mx-4 mb-2 mt-0.5 rounded-md border border-[var(--color-border)] p-3" data-testid="ship-confirm">
      <div className="text-small font-semibold">{t('ship.confirm.title', { name: repoName(target.repo) })}</div>
      {why && <div className="mt-1 text-meta whitespace-pre-wrap break-words" data-testid="ship-confirm-why">{why}</div>}
      <div className="mt-2 flex flex-wrap items-center gap-2 text-meta">
        <button type="button" className="text-[var(--color-primary)] hover:underline" data-testid="ship-confirm-open"
          onClick={() => { document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path: file } })); onLeave?.(); }}>
          {t('ship.confirm.openFile')}
        </button>
        <span className={muted}>{t('ship.confirm.diff')}</span>
        <span className="font-mono select-all break-all" data-testid="ship-confirm-diff">{diff}</span>
      </div>
      {done ? (
        <div className="mt-2 text-meta text-[var(--color-status-success)]" data-testid="ship-confirm-done">{t('ship.confirm.done')}</div>
      ) : (
        <div className="mt-2">
          <button type="button" className="btn-sm btn-primary disabled:opacity-50" disabled={busy}
            onClick={() => { void confirm(); }} data-testid="ship-confirm-button">{t('ship.confirm.button')}</button>
        </div>
      )}
      {error && <div className="mt-1 text-meta text-[var(--color-status-warning)]" data-testid="ship-confirm-error">{error}</div>}
    </div>
  );
}
