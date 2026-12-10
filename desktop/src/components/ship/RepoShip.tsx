/**
 * RepoShip — one bound repository's shipping, under its row on the Brain Hub's Local
 * repositories card (design docs/design/2026-12-01-ship-loop.md §5.1, part E).
 *
 * The decision: "may SwarmAI push this repository on its own when a change lands?". Once,
 * when the repository has a push remote and the person has not answered yet, that is a
 * question with "Yes, ship automatically" as its default; after that it is the switch.
 * Beside it: one line of where shipping stands (the last SHIP pass, the landings not
 * pushed yet), the CI reader command behind a small link (empty: GitHub Actions; shown
 * only when the daemon stores one, part E4), next to it how landings are delivered (git
 * push, or a code review by the person's deliver and readback commands; shown only when
 * the daemon sends ``delivery``), a warning when the stored delivery setting is not
 * valid (SHIP then delivers nothing, and the line says why), and a
 * warning when the scan programs SHIP needs are missing (it holds every push until they
 * are there). A repository the ship routes do not know (not bound, an older daemon) shows
 * nothing.
 *
 * The grant, the CI command and the delivery are the person's: they are written only from
 * these clicks (services/ship.ts), never on load.
 *
 * Exports: RepoShip
 */
import { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { extractErrorResponse } from '../../services/api';
import { shipService, type CiRepo, type ShipDelivery, type ShipGrant, type ShipStatus } from '../../services/ship';
import { agoParts, isAnswered, markAnswered, needsQuestion, repoName } from './shipState';

const muted = 'text-[var(--color-text-muted)]';
const inputClass = 'flex-1 min-w-0 rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] px-2 py-0.5 text-meta font-mono';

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
  // one form open at a time: the CI reader command, or the delivery
  const [editing, setEditing] = useState<'ci' | 'delivery' | null>(null);
  const [command, setCommand] = useState('');
  const [method, setMethod] = useState<'push' | 'command'>('push');
  const [deliverCommand, setDeliverCommand] = useState('');
  const [readbackCommand, setReadbackCommand] = useState('');
  const formId = useId();
  const hintId = (which: 'deliver' | 'readback') => `${formId}-${which}-hint`;

  useEffect(() => {
    let alive = true;
    // another repository: no form stays open on the previous one's values
    setStatus(null); setCi(null); setEditing(null); setError(null);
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
      setEditing(null);
    } catch (e) {
      setError(errMessage(e));
    } finally { setBusy(false); }
  };

  // the form opens on the stored setting; a setting that is not valid opens on Command,
  // the only method that can be stored wrong, so the person can correct it
  const openDelivery = (d: ShipDelivery) => {
    setMethod(d.method === 'push' ? 'push' : 'command');
    setDeliverCommand(d.method === 'command' ? d.deliver_command : '');
    setReadbackCommand(d.method === 'command' ? d.readback_command : '');
    setError(null); setEditing('delivery');
  };

  // the backend checks the two commands; a refusal shows its reason and keeps the form
  const saveDelivery = async () => {
    setBusy(true); setError(null);
    try {
      const got = await shipService.setDelivery(status.repo, method,
        method === 'command' ? deliverCommand.trim() || null : null,
        method === 'command' ? readbackCommand.trim() || null : null);
      setStatus({ ...status, delivery: got });
      setEditing(null);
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
  const delivery = status.delivery;
  const deliveryText = !delivery ? '' : delivery.method === 'push' ? t('ship.deliveryPush')
    : delivery.method === 'command' ? t('ship.deliveryCommand') : t('ship.deliveryInvalidShort');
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
          <button type="button" className={`ml-auto text-meta min-w-0 truncate ${muted} hover:text-[var(--color-text)]`}
            data-testid="ship-ci-edit" title={status.ci_command ? `${t('ship.ciTitle')}: ${status.ci_command}` : t('ship.ciTitle')}
            onClick={() => { setCommand(status.ci_command ?? ''); setEditing('ci'); }}>
            {status.ci_command ? t('ship.ciCommand', { command: status.ci_command }) : t('ship.ciDefault')}
          </button>
        )}
        {/* the delivery is set only where the daemon stores it (it sends delivery) */}
        {!editing && delivery && (
          <button type="button" className={`${hasCiCommand ? '' : 'ml-auto '}text-meta flex-shrink-0 ${muted} hover:text-[var(--color-text)]`}
            data-testid="ship-delivery-edit" title={t('ship.deliveryTitle')}
            onClick={() => { openDelivery(delivery); }}>
            {deliveryText}
          </button>
        )}
      </div>
      {editing === 'ci' && (
        <div className="mt-1 flex items-center gap-1.5" data-testid="ship-ci-form">
          <input value={command} onChange={(e) => setCommand(e.target.value)} maxLength={1000} disabled={busy}
            placeholder={t('ship.ciPlaceholder')} aria-label={t('ship.ciTitle')} data-testid="ship-ci-input"
            className={inputClass} />
          <button type="button" className="btn-sm btn-primary disabled:opacity-50" disabled={busy}
            onClick={() => { void saveCommand(); }} data-testid="ship-ci-save">{t('ship.save')}</button>
          <button type="button" className="btn-sm btn-soft" disabled={busy}
            onClick={() => { setEditing(null); setError(null); }} data-testid="ship-ci-cancel">{t('ship.cancel')}</button>
        </div>
      )}
      {editing === 'delivery' && (
        <div className="mt-1" data-testid="ship-delivery-form">
          <div className="flex items-center gap-1.5">
            <select value={method} disabled={busy} onChange={(e) => setMethod(e.target.value === 'command' ? 'command' : 'push')}
              aria-label={t('ship.deliveryTitle')} data-testid="ship-delivery-method" className={inputClass}>
              <option value="push">{t('ship.deliveryOptionPush')}</option>
              <option value="command">{t('ship.deliveryOptionCommand')}</option>
            </select>
            <button type="button" className="btn-sm btn-primary disabled:opacity-50" disabled={busy}
              onClick={() => { void saveDelivery(); }} data-testid="ship-delivery-save">{t('ship.save')}</button>
            <button type="button" className="btn-sm btn-soft" disabled={busy}
              onClick={() => { setEditing(null); setError(null); }} data-testid="ship-delivery-cancel">{t('ship.cancel')}</button>
          </div>
          {method === 'command' && (
            <>
              <input value={deliverCommand} onChange={(e) => setDeliverCommand(e.target.value)} maxLength={1000} disabled={busy}
                placeholder={t('ship.deliverPlaceholder')} aria-label={t('ship.deliverPlaceholder')} data-testid="ship-deliver-input"
                aria-describedby={hintId('deliver')} className={`mt-1 w-full ${inputClass}`} />
              <div id={hintId('deliver')} className={`text-meta ${muted}`} data-testid="ship-deliver-hint">{t('ship.deliverHint')}</div>
              <input value={readbackCommand} onChange={(e) => setReadbackCommand(e.target.value)} maxLength={1000} disabled={busy}
                placeholder={t('ship.readbackPlaceholder')} aria-label={t('ship.readbackPlaceholder')} data-testid="ship-readback-input"
                aria-describedby={hintId('readback')} className={`mt-1 w-full ${inputClass}`} />
              <div id={hintId('readback')} className={`text-meta ${muted}`} data-testid="ship-readback-hint">{t('ship.readbackHint')}</div>
            </>
          )}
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
      {error && <div className="mt-1 text-meta text-[var(--color-status-warning)]" data-testid="ship-error">{error}</div>}
    </div>
  );
}
