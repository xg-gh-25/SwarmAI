/**
 * RepoShip — one bound repository's shipping, under its row on the Brain Hub's Local
 * repositories card (design docs/design/2026-12-01-ship-loop.md §5.1, part E), read only.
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
 * The grant and the CI reader command are changed in one place, Settings > Human settings
 * (HumanSettingsTab), with every other setting only the person may change: here a link opens
 * it. Once, when the repository has a push remote and the person has not answered yet, the
 * line asks the question and the link says to decide there. Nothing here writes.
 *
 * Exports: RepoShip
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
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
  const waiting = status.unshipped.length;
  const ago = pass ? agoParts(pass.at, now) : null;
  const toolkit = status.grant_source === 'toolkit';
  const stateText = !auto ? t('ship.offState')
    : [pass && ago ? t('ship.lastPass', {
        ago: t(ago.key, { n: ago.n }),
        outcome: t(`ship.outcome.${pass.outcome ?? 'none'}`, { defaultValue: pass.outcome ?? '' }),
      }) : t('ship.noPassYet'),
    waiting > 0 ? t('ship.notPushed', { count: waiting }) : null].filter(Boolean).join(' · ');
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
      {'ci_command' in status && (
        <div className={`text-meta truncate ${muted}`} data-testid="ship-ci"
          title={status.ci_command ? `${t('ship.ciTitle')}: ${status.ci_command}` : t('ship.ciTitle')}>
          {status.ci_command ? t('ship.ciCommand', { command: status.ci_command }) : t('ship.ciDefault')}
        </div>
      )}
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
