/**
 * RepoShip — one bound repository's shipping, under its row on the Brain Hub's Local
 * repositories card (design docs/design/2026-12-01-ship-loop.md §5.1, part E).
 *
 * The decision: "may SwarmAI push this repository on its own when a change lands?". Once,
 * when the repository has a push remote and the person has not answered yet, that is a
 * question with "Yes, ship automatically" as its default; after that it is the switch.
 * Beside it: one line of where shipping stands (the last SHIP pass, the landings not
 * pushed yet), the CI reader command behind a small link (empty: GitHub Actions; shown
 * only when the daemon stores one, part E4), and a
 * warning when the scan programs SHIP needs are missing (it holds every push until they
 * are there). A repository the ship routes do not know (not bound, an older daemon) shows
 * nothing.
 *
 * The grant and the CI command are the person's: they are written only from these clicks
 * (services/ship.ts), never on load.
 *
 * Exports: RepoShip
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { extractErrorResponse } from '../../services/api';
import { shipService, type CiRepo, type ShipGrant, type ShipStatus } from '../../services/ship';
import { agoParts, isAnswered, markAnswered, needsQuestion, repoName } from './shipState';

const muted = 'text-[var(--color-text-muted)]';

function errMessage(e: unknown): string {
  return extractErrorResponse(e).message;
}

export function RepoShip({ path, now = Date.now() }: { path: string; now?: number }) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<ShipStatus | null>(null);
  const [ci, setCi] = useState<CiRepo | null>(null);
  const [answered, setAnswered] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [command, setCommand] = useState('');

  useEffect(() => {
    let alive = true;
    setStatus(null); setCi(null);
    shipService.status(path).then((s) => {
      if (!alive) return;
      setStatus(s);
      const done = isAnswered(s.repo);
      setAnswered(done);
      // the question needs to know the repository has a push remote
      if (s.ship === 'off' && !done) {
        shipService.ciStatus(s.repo)
          .then((c) => { if (alive) setCi(c.repos.find((r) => r.repo === s.repo) ?? null); })
          .catch(() => { if (alive) setCi(null); });
      }
    }).catch(() => { if (alive) setStatus(null); });
    return () => { alive = false; };
  }, [path]);

  if (!status) return null;
  const auto = status.ship === 'auto';

  // every grant the person writes here is their answer: the question never comes back
  const grant = async (ship: ShipGrant) => {
    setBusy(true); setError(null);
    try {
      const got = await shipService.setGrant(status.repo, ship);
      setStatus({ ...status, ship: got });
      markAnswered(status.repo); setAnswered(true);
    } catch (e) {
      setError(errMessage(e));
    } finally { setBusy(false); }
  };

  const saveCommand = async () => {
    const value = command.trim() || null;
    setBusy(true); setError(null);
    try {
      await shipService.setCiCommand(status.repo, value);
      setStatus({ ...status, ci_command: value });
      setEditing(false);
    } catch (e) {
      setError(errMessage(e));
    } finally { setBusy(false); }
  };

  const name = repoName(status.repo);
  if (needsQuestion(status, ci, answered)) {
    return (
      <div className="mt-1.5 flex flex-wrap items-center gap-2" data-testid="ship-question">
        <span className="text-small">{t('ship.question', { name })}</span>
        <span className="ml-auto flex gap-1.5">
          <button type="button" className="btn-sm btn-primary disabled:opacity-50" disabled={busy}
            onClick={() => { void grant('auto'); }} data-testid="ship-yes">{t('ship.yes')}</button>
          <button type="button" className="btn-sm btn-soft disabled:opacity-50" disabled={busy}
            onClick={() => { void grant('off'); }} data-testid="ship-no">{t('ship.notNow')}</button>
        </span>
        {error && <div className="w-full text-meta text-[var(--color-status-warning)]" data-testid="ship-error">{error}</div>}
      </div>
    );
  }

  const pass = status.last_pass;
  const waiting = status.unshipped.length;
  const ago = pass ? agoParts(pass.at, now) : null;
  const stateText = !auto ? t('ship.offState')
    : [pass && ago ? t('ship.lastPass', {
        ago: t(ago.key, { n: ago.n }),
        outcome: t(`ship.outcome.${pass.outcome ?? 'none'}`, { defaultValue: pass.outcome ?? '' }),
      }) : t('ship.noPassYet'),
    waiting > 0 ? t('ship.notPushed', { count: waiting }) : null].filter(Boolean).join(' · ');
  const scanners = status.scanners;
  const hasCiCommand = 'ci_command' in status;
  return (
    <div className="mt-1.5" data-testid="ship-repo">
      <div className="flex items-center gap-2">
        <button type="button" role="switch" aria-checked={auto} aria-label={t('ship.switch')}
          className="so-switch disabled:opacity-50" disabled={busy} data-testid="ship-switch"
          onClick={() => { void grant(auto ? 'off' : 'auto'); }} />
        <span className="text-small flex-shrink-0">{t('ship.switch')}</span>
        <span className={`text-meta truncate ${muted}`} data-testid="ship-state" title={pass?.why ?? undefined}>{stateText}</span>
        {/* the CI reader is set only where the daemon stores it (part E4 sends ci_command) */}
        {!editing && hasCiCommand && (
          <button type="button" className={`ml-auto text-meta flex-shrink-0 ${muted} hover:text-[var(--color-text)]`}
            data-testid="ship-ci-edit" title={t('ship.ciTitle')}
            onClick={() => { setCommand(status.ci_command ?? ''); setEditing(true); }}>
            {status.ci_command ? t('ship.ciCommand', { command: status.ci_command }) : t('ship.ciDefault')}
          </button>
        )}
      </div>
      {editing && (
        <div className="mt-1 flex items-center gap-1.5" data-testid="ship-ci-form">
          <input value={command} onChange={(e) => setCommand(e.target.value)} maxLength={1000}
            placeholder={t('ship.ciPlaceholder')} aria-label={t('ship.ciTitle')} data-testid="ship-ci-input"
            className="flex-1 min-w-0 rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] px-2 py-0.5 text-meta font-mono" />
          <button type="button" className="btn-sm btn-primary disabled:opacity-50" disabled={busy}
            onClick={() => { void saveCommand(); }} data-testid="ship-ci-save">{t('ship.save')}</button>
          <button type="button" className="btn-sm btn-soft" disabled={busy}
            onClick={() => { setEditing(false); setError(null); }} data-testid="ship-ci-cancel">{t('ship.cancel')}</button>
        </div>
      )}
      {scanners && !scanners.ok && (
        <div className="mt-1 text-meta text-[var(--color-status-warning)]" data-testid="ship-scanners">
          {t('ship.scannersMissing', { names: scanners.missing.join(', ') || t('ship.scannersUnknown') })}
        </div>
      )}
      {error && <div className="mt-1 text-meta text-[var(--color-status-warning)]" data-testid="ship-error">{error}</div>}
    </div>
  );
}
