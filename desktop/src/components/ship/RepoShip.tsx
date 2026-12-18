/**
 * RepoShip — one bound repository's shipping, under its row on the Brain Hub's Local
 * repositories card (design docs/design/2026-12-01-ship-loop.md §5.1, part E).
 *
 * Where shipping stands: whether SwarmAI sends the repository's landed work on its own (the
 * person's grant, or the internal toolkit's default for a repository it delivers as a code
 * review), the last SHIP pass and the landings not pushed yet, the CI reader command (empty:
 * GitHub Actions; shown only when the daemon stores one, part E4), a warning when the stored
 * delivery setting cannot be used (SHIP then delivers nothing, and the line says why), and a
 * warning when the scan programs SHIP needs are missing (it holds every push until they are
 * there). A repository the ship routes do not know (not bound, an older daemon) shows
 * nothing.
 *
 * The grant is changed in one place, Settings > Human settings (HumanSettingsTab), with the
 * other decisions only the person makes: here a link opens it. Once, when the repository
 * has a push remote and the person has not answered yet, the line asks the question and the
 * link says to decide there.
 *
 * Two values of the repository's configuration have their one editor here, since Human
 * settings lists only the person's decisions: the CI reader command (its line opens a
 * form; Save sends PUT /api/ship/ci-command, empty for GitHub Actions) and, when the
 * person's own delivery setting hides a delivery the internal toolkit gives the repository,
 * one click that clears it (PUT /api/ship/delivery, method default). Both routes refuse
 * every caller but the person; a refusal shows the route's own text under the line.
 *
 * Exports: RepoShip
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { extractErrorResponse } from '../../services/api';
import { shipService, type CiRepo, type ShipStatus } from '../../services/ship';
import { openSettings } from '../common/settingsEvents';
import { agoParts, isAnswered, needsQuestion, repoName } from './shipState';

const muted = 'text-[var(--color-text-muted)]';

function ChangeLink({ decide }: { decide?: boolean }) {
  const { t } = useTranslation();
  return (
    <button type="button" data-testid="ship-change" onClick={() => openSettings('human-settings')}
      className="ml-auto text-meta flex-shrink-0 text-[var(--color-primary)] hover:underline">
      {decide ? t('ship.decide') : t('ship.change')}
    </button>
  );
}

export function RepoShip({ path, now = Date.now() }: { path: string; now?: number }) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<ShipStatus | null>(null);
  const [ci, setCi] = useState<CiRepo | null>(null);
  const [answered, setAnswered] = useState(false);
  const [editing, setEditing] = useState(false);
  const [command, setCommand] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // a save reads the status again (reloads); another repository starts from nothing
  const [reloads, setReloads] = useState(0);
  const shownPath = useRef<string | null>(null);

  useEffect(() => {
    let alive = true;
    if (shownPath.current !== path) {
      shownPath.current = path;
      setStatus(null); setCi(null); setEditing(false); setError(null);
    }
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
  }, [path, reloads]);

  const saveCommand = async () => {
    if (!status) return;
    setBusy(true); setError(null);
    try {
      await shipService.setCiCommand(status.repo, command.trim() || null);
      setEditing(false);
      setReloads((n) => n + 1);
    } catch (e) {
      setError(extractErrorResponse(e).message);
    } finally { setBusy(false); }
  };
  const backToToolkit = async () => {
    if (!status) return;
    setBusy(true); setError(null);
    try {
      await shipService.clearDelivery(status.repo);
      setReloads((n) => n + 1);
    } catch (e) {
      setError(extractErrorResponse(e).message);
    } finally { setBusy(false); }
  };

  if (!status) return null;
  const auto = status.ship === 'auto';
  const name = repoName(status.repo);
  if (needsQuestion(status, ci, answered)) {
    return (
      <div className="mt-1.5 flex flex-wrap items-center gap-2" data-testid="ship-question">
        <span className="text-small">{t('ship.question', { name })}</span>
        <ChangeLink decide />
      </div>
    );
  }

  const pass = status.last_pass;
  // a landing whose commits left the branch (its change not on origin) never ships: counted
  // apart, never as waiting to be pushed
  const left = status.unshipped.filter((u) => u.left_branch).length;
  const waiting = status.unshipped.length - left;
  const ago = pass ? agoParts(pass.at, now) : null;
  const toolkit = status.grant_source === 'toolkit';
  const stateText = !auto ? t('ship.offState')
    : [pass && ago ? t('ship.lastPass', {
        ago: t(ago.key, { n: ago.n }),
        outcome: t(`ship.outcome.${pass.outcome ?? 'none'}`, { defaultValue: pass.outcome ?? '' }),
      }) : t('ship.noPassYet'),
    waiting > 0 ? t('ship.notPushed', { count: waiting }) : null,
    left > 0 ? t('ship.leftBranch', { count: left }) : null].filter(Boolean).join(' · ');
  const scanners = status.scanners;
  const delivery = status.delivery;
  return (
    <div className="mt-1.5" data-testid="ship-repo">
      <div className="flex items-center gap-2">
        <span className="text-small flex-shrink-0" data-testid="ship-grant">
          {auto ? t('ship.onState') : t('ship.switch')}
          {auto && toolkit && <span className={`text-meta ${muted}`}>{' · '}{t('ship.fromToolkit')}</span>}
        </span>
        <span className={`text-meta truncate ${muted}`} data-testid="ship-state" title={pass?.why ?? undefined}>{stateText}</span>
        <ChangeLink />
      </div>
      {/* the CI reader is shown only where the daemon stores it (part E4 sends ci_command) */}
      {'ci_command' in status && !editing && (
        <div className="flex items-center gap-2">
          <span className={`text-meta truncate ${muted}`} data-testid="ship-ci"
            title={status.ci_command ? `${t('ship.ciTitle')}: ${status.ci_command}` : t('ship.ciTitle')}>
            {status.ci_command ? t('ship.ciCommand', { command: status.ci_command }) : t('ship.ciDefault')}
          </span>
          <button type="button" data-testid="ship-ci-edit" disabled={busy}
            onClick={() => { setCommand(status.ci_command ?? ''); setError(null); setEditing(true); }}
            className="text-meta flex-shrink-0 text-[var(--color-primary)] hover:underline">
            {t('ship.ciChange')}
          </button>
        </div>
      )}
      {editing && (
        <div className="mt-1 flex items-center gap-1.5" data-testid="ship-ci-form">
          <input value={command} onChange={(e) => setCommand(e.target.value)} maxLength={1000} disabled={busy}
            placeholder={t('ship.ciPlaceholder')} aria-label={t('ship.ciTitle')} data-testid="ship-ci-input"
            className="flex-1 min-w-0 rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] px-2 py-0.5 text-meta font-mono" />
          <button type="button" className="btn-sm btn-primary disabled:opacity-50" disabled={busy}
            onClick={() => { void saveCommand(); }} data-testid="ship-ci-save">{t('ship.save')}</button>
          <button type="button" className="btn-sm btn-soft" disabled={busy}
            onClick={() => { setEditing(false); setError(null); }} data-testid="ship-ci-cancel">{t('ship.cancel')}</button>
        </div>
      )}
      {status.delivery_source === 'person' && status.delivery_toolkit === true && (
        <div className={`mt-1 flex items-center gap-2 text-meta ${muted}`} data-testid="ship-delivery-person">
          <span>{t('ship.deliveryPerson')}</span>
          <button type="button" data-testid="ship-delivery-toolkit" disabled={busy}
            onClick={() => { void backToToolkit(); }}
            className="text-meta flex-shrink-0 text-[var(--color-primary)] hover:underline">
            {t('ship.useToolkit')}
          </button>
        </div>
      )}
      {error && <div role="alert" className="mt-1 text-meta text-[var(--color-status-warning)]" data-testid="ship-error">{error}</div>}
      {delivery?.method === 'invalid' && (
        <div className="mt-1 text-meta text-[var(--color-status-warning)]" data-testid="ship-delivery-invalid">
          {delivery.why ? t('ship.deliveryInvalid', { why: delivery.why }) : t('ship.deliveryInvalidNoWhy')}
        </div>
      )}
      {scanners && !scanners.ok && (
        <div className="mt-1 text-meta text-[var(--color-status-warning)]" data-testid="ship-scanners">
          {t('ship.scannersMissing', { names: scanners.missing.join(', ') || t('ship.scannersUnknown') })}
        </div>
      )}
    </div>
  );
}
