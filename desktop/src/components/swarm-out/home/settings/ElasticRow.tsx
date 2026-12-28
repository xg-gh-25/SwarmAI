/**
 * ElasticRow — Elastic Workers: each task runs in its own AgentCore Runtime microVM, so it is a
 * place with a switch (keep it on standby, PUT /hive/elastic/standby, the person's), not a
 * machine to look after, and the view's tinted card. Its state is beside the switch; at its foot,
 * opened, the size, the cost and the version.
 * With several accounts (the old mode) the account decides the switch, so it is always shown.
 *
 * Exports: ElasticRow, elasticReady
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { awsAccountService, type ElasticStatus } from '../../../../services/awsAccount';
import type { HiveAccount } from '../../../../services/hive';
import { Fact, Icon, Open, Switch } from '../../../look';
import type { Tone } from '../../tone';
import { StateTag } from './parts';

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
    <div className="lk-focus sh-elastic" data-hue={3} data-tone={tone} data-testid="so-elastic-row">
      <div className="sh-who">
        <span className="lk-mark"><Icon n="bolt" size="md" /></span>
        <div>
          <h4>Elastic Workers</h4>
          <p data-testid="so-elastic-lead">{t('swarmOut.page.elasticLead')}</p>
          {!!e?.open_runs && <p data-testid="so-elastic-load">{t('swarmOut.fleet.used', { count: e.open_runs })}</p>}
          {e?.status === 'failed' && e.error_message && <p data-tone="error">{e.error_message}</p>}
          {!e && standbyOn && (elastic?.reason || elastic?.standby_last) && <p data-testid="so-elastic-why">{elastic.reason ?? elastic.standby_last}</p>}
        </div>
        <span className="sh-elastic-state"><StateTag tone={tone} word={word} testId="so-elastic-state" />
          <Switch on={standbyOn} aria-label={t('swarmOut.settings.standby')} data-testid="so-elastic-switch"
            title={needChoice ? t('swarmOut.setup.chooseFirst') : t('swarmOut.settings.standbyNote')} disabled={busy || !elastic || needChoice}
            onClick={() => void act(() => awsAccountService.setElasticStandby(!standbyOn, severalAccounts ? chosen || undefined : undefined))} /></span>
      </div>
      {/* several accounts (the old mode): the account decides the switch, so it is always shown */}
      {severalAccounts && (
        <dl><Fact label={t('swarmOut.settings.elasticAccount')}>
          {e ? (
            // it runs in one account: that one is shown, never changed here
            <span data-testid="so-elastic-account-fixed">
              {(() => { const a = accounts.find((x) => x.id === e.account_ref); return a ? (a.label || a.accountId) : e.account_ref; })()}
            </span>
          ) : (
            <select className="sh-input" value={chosen} disabled={busy} data-testid="so-elastic-account" aria-label={t('swarmOut.settings.elasticAccount')}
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
        </Fact></dl>
      )}
      <div className="lk-foot">
        <Open open={open} onToggle={() => setOpen((o) => !o)} buttonTestid="so-elastic-toggle" row={<span className="lk-say">{t('swarmOut.page.elasticMore')}</span>}>
          <dl data-testid="so-elastic-detail">
            {size && <Fact label={t('swarmOut.settings.eachMachine')}>{t('swarmOut.settings.size', { vcpu: size.vcpu_peak, mem: size.memory_gib_peak, disk: size.disk_gib })}</Fact>}
            <Fact label={t('swarmOut.settings.cost')}>{t('swarmOut.settings.elasticCost')}</Fact>
            <Fact label={t('swarmOut.settings.version')}>{e?.image_version ?? elastic?.host_version ?? '—'} · {t('swarmOut.settings.followsVersion')}</Fact>
          </dl>
        </Open>
      </div>
    </div>
  );
}
