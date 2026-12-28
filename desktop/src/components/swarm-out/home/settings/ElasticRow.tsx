/**
 * ElasticRow — Elastic Workers: each task runs in its own AgentCore Runtime microVM, so it is a
 * place with a switch (keep it on standby, PUT /hive/elastic/standby, the person's), not a
 * machine to look after. Its state is on the row; opened, the size, the cost and the version.
 * With several accounts (the old mode) the account decides the switch, so it is always shown.
 *
 * Exports: ElasticRow, elasticReady
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { awsAccountService, type ElasticStatus } from '../../../../services/awsAccount';
import type { HiveAccount } from '../../../../services/hive';
import { TONE_VAR, type Tone } from '../../tone';
import { Field, muted, select, StateMark } from './parts';

export const elasticReady = (e: ElasticStatus | null): boolean => e?.hives[0]?.status === 'ready';

export function ElasticRow({ elastic, unread, accounts, deployable, severalAccounts, busy, act }: {
  elastic: ElasticStatus | null;
  /** its status could not be read */
  unread: boolean;
  accounts: HiveAccount[]; deployable: HiveAccount[]; severalAccounts: boolean;
  busy: boolean; act: (run: () => Promise<unknown>) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState('');
  // the account chosen before (several accounts): shown, never blank once saved
  useEffect(() => { if (elastic?.chosen_account) setChosen((c) => c || elastic.chosen_account || ''); }, [elastic?.chosen_account]);
  const e = elastic?.hives[0];
  const size = elastic?.size;
  const standbyOn = elastic?.standby === true;
  const needChoice = severalAccounts && !chosen && !standbyOn;
  const tone: Tone = e?.status === 'ready' ? 'ok' : e?.status === 'failed' ? 'error' : e || standbyOn ? 'attention' : 'unknown';
  const word = e ? t(`swarmOut.settings.elasticStatus.${e.status}`, { defaultValue: e.status })
    : !elastic ? t(unread ? 'swarmOut.settings.elasticUnreadable' : 'swarmOut.loading')
      : t(standbyOn ? 'swarmOut.settings.preparing' : 'swarmOut.settings.off');
  return (
    <div className="sh-mach" data-tone={tone} data-testid="so-elastic-row">
      <span className="bt-mark" data-hue={3} aria-hidden><span className="material-symbols-outlined icon-md">bolt</span></span>
      <div className="sh-mach-main">
        <b className="sh-mach-name">Elastic Workers</b>
        <p className="sh-mach-what" data-testid="so-elastic-lead">{t('swarmOut.page.elasticLead')}</p>
        <div className="sh-mach-line"><StateMark tone={tone} word={word} testId="so-elastic-state" />
          {!!e?.open_runs && <span className={`text-small ${muted}`} data-testid="so-elastic-load">· {t('swarmOut.fleet.used', { count: e.open_runs })}</span>}</div>
        {e?.status === 'failed' && e.error_message && <p className="sh-mach-what" style={{ color: TONE_VAR.error }}>{e.error_message}</p>}
        {!e && standbyOn && (elastic?.reason || elastic?.standby_last) && (
          <p className="sh-mach-what" data-testid="so-elastic-why">{elastic.reason ?? elastic.standby_last}</p>)}
      </div>
      <span className="sh-mach-acts">
        <button type="button" role="switch" aria-checked={standbyOn} aria-label={t('swarmOut.settings.standby')} className="so-switch" data-testid="so-elastic-switch"
          title={needChoice ? t('swarmOut.setup.chooseFirst') : t('swarmOut.settings.standbyNote')} disabled={busy || !elastic || needChoice}
          onClick={() => void act(() => awsAccountService.setElasticStandby(!standbyOn, severalAccounts ? chosen || undefined : undefined))} />
        <button type="button" className="icon-btn-lg" aria-expanded={open} aria-label={t('swarmOut.page.settingsOf', { name: 'Elastic Workers' })}
          title={t('swarmOut.page.settingsOf', { name: 'Elastic Workers' })} data-testid="so-elastic-toggle" onClick={() => setOpen((o) => !o)}>
          <span className="material-symbols-outlined icon-md" aria-hidden>{open ? 'expand_less' : 'expand_more'}</span></button>
      </span>
      {/* several accounts (the old mode): the account decides the switch, so it is always shown */}
      {severalAccounts && (
        <div className="sh-mach-strips text-small">
          <Field label={t('swarmOut.settings.elasticAccount')}>
            {e ? (
              // it runs in one account: that one is shown, never changed here
              <span data-testid="so-elastic-account-fixed">
                {(() => { const a = accounts.find((x) => x.id === e.account_ref); return a ? (a.label || a.accountId) : e.account_ref; })()}
              </span>
            ) : (
              <select className={select} value={chosen} disabled={busy} data-testid="so-elastic-account"
                onChange={(ev) => {
                  const v = ev.target.value;
                  setChosen(v);
                  // on standby the choice is saved at once: the standby round waits for it
                  if (v && standbyOn) void act(() => awsAccountService.setElasticStandby(true, v));
                }}>
                <option value="">{t('swarmOut.settings.chooseAccount')}</option>
                {deployable.map((a) => <option key={a.id} value={a.id}>{a.label || a.accountId}</option>)}
              </select>
            )}
          </Field>
        </div>
      )}
      {open && (
        <div className="sh-mach-open text-small" data-testid="so-elastic-detail">
          {size && <Field label={t('swarmOut.settings.eachMachine')}>{t('swarmOut.settings.size', { vcpu: size.vcpu_peak, mem: size.memory_gib_peak, disk: size.disk_gib })}</Field>}
          <Field label={t('swarmOut.settings.cost')}>{t('swarmOut.settings.elasticCost')}</Field>
          <Field label={t('swarmOut.settings.version')}>
            {(e?.image_version ?? elastic?.host_version ?? '—')}<span className={muted}> · {t('swarmOut.settings.followsVersion')}</span>
          </Field>
        </div>
      )}
    </div>
  );
}
