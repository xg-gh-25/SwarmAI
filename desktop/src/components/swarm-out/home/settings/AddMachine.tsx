/**
 * AddMachine — "Add a machine", opened in place: a new Hive on EC2, or a machine of the
 * person's own over SSH (its form is in the list, ./SshMachines). An EC2 one shows the
 * defaults it will get (instance type, idle stop, region; "change defaults" opens their form)
 * and its monthly cost before anything is created, and each confirm creates exactly one (POST
 * /aws-account/hives with the click's own request id).
 *
 * Exports: AddMachine, AddMode
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { awsAccountService } from '../../../../services/awsAccount';
import { settingsService } from '../../../../services/settings';
import { CapabilityLine } from '../../../awsAccount/HiveFleet';
import { Act, Fact, Icon } from '../../../look';
import { IDLE_MINUTES, idlePolicyLabel } from '../../idlePolicy';
import type { SettingsData } from './data';
import { ScrollIn } from './parts';

/** choosing between the two, the EC2 confirm, or the SSH form (in the list) */
export type AddMode = null | 'choose' | 'ec2' | 'ssh';

const IDLE_CHOICES = [...IDLE_MINUTES, 0];
const DEFAULT_TYPE = 'm7g.xlarge';

export function AddMachine({ data, mode, onMode, onClose, onLegacy, busy, act }: {
  data: SettingsData; mode: 'choose' | 'ec2'; onMode: (m: AddMode) => void; onClose: () => void;
  /** without the one SwarmAI account: the older dialog that asks which account */
  onLegacy: () => void;
  busy: boolean; act: (run: () => Promise<unknown>) => Promise<void>;
}) {
  const { t } = useTranslation();
  // the EC2 confirm on screen: its own request id, so a repeated click creates one Hive
  const [addRequest, setAddRequest] = useState<string | null>(null);
  const [editingDefaults, setEditingDefaults] = useState(false);
  const { view, idle } = data;
  const fleetStatus = view?.hive;
  const swarmaiMode = !!fleetStatus && fleetStatus.state !== 'unavailable';
  const type = fleetStatus?.instance_type ?? DEFAULT_TYPE;
  const prices = fleetStatus?.prices ?? {};
  const price = prices[type];
  const region = fleetStatus?.region ?? view?.region ?? null;
  const minutesWord = (m: number) => (m === 0 ? t('swarmOut.settings.never') : t('swarmOut.settings.minutes', { count: m }));
  const defaultsWhat = [swarmaiMode ? type : null,
    idle === null ? null : idle === 0 ? t('swarmOut.page.defaultsNever') : idlePolicyLabel(t, idle),
    region].filter(Boolean).join(' · ');
  return (
    <div className="lk-card sh-add" data-testid="so-machine-choose">
      <div data-testid="so-add-ec2">
        <div className="sh-who">
          <span className="lk-mark" data-hue={0}><Icon n="cloud" size="md" /></span>
          <div>
            <h4>{t('swarmOut.page.addEc2')}</h4>
            <p>{t('swarmOut.page.addEc2Note')}{price != null ? ` · ${t('swarmOut.settings.addCost', { usd: price })}` : ''}</p>
            <p data-testid="so-defaults-line">{t('swarmOut.page.defaultsLine', { what: defaultsWhat })}</p>
          </div>
          <span className="lk-acts">
            <Act small icon="tune" aria-expanded={editingDefaults} data-testid="so-defaults-edit" onClick={() => setEditingDefaults((v) => !v)}>
              {t(editingDefaults ? 'swarmOut.page.done' : 'swarmOut.page.editDefaults')}</Act>
            {mode === 'choose' && (
              <Act small icon="add" disabled={busy || data.read.account === undefined} data-testid="so-hive-add"
                onClick={() => { if (swarmaiMode) { setAddRequest(crypto.randomUUID()); onMode('ec2'); } else onLegacy(); }}>{t('swarmOut.page.create')}</Act>
            )}
          </span>
        </div>
        {editingDefaults && (
          <dl data-testid="so-defaults-form">
            {swarmaiMode && (
              <Fact label={t('swarmOut.settings.type')}>
                <select className="sh-input" value={type} disabled={busy} data-testid="so-hive-type" aria-label={t('swarmOut.settings.type')}
                  onChange={(ev) => void act(() => awsAccountService.setFleet({ instance_type: ev.target.value }))}>
                  {Object.keys(prices).length ? Object.keys(prices).map((k) => <option key={k} value={k}>{k}</option>) : <option value={type}>{type}</option>}
                </select>
              </Fact>
            )}
            <Fact label={t('swarmOut.settings.idleDefault')}>
              <select className="sh-input" value={idle ?? ''} disabled={busy || idle === null} data-testid="so-idle"
                aria-label={t('swarmOut.settings.idleDefault')}
                onChange={(ev) => { const n = Number(ev.target.value); void act(async () => { await settingsService.updateAPIConfiguration({ hiveIdleStopMinutes: n }); data.keepIdle(n); }); }}>
                {idle === null && <option value="">{t(data.read.idle === false ? 'swarmOut.settings.idleUnread' : 'swarmOut.loading')}</option>}
                {IDLE_CHOICES.map((m) => <option key={m} value={m}>{minutesWord(m)}</option>)}
              </select>
              <small className="sh-beside">{t('swarmOut.settings.idleDefaultNote')}</small>
            </Fact>
            {region && <Fact label={t('swarmOut.settings.region')}><span className="sh-mono">{region}</span><small className="sh-beside">{t('swarmOut.setup.regionSame')}</small></Fact>}
          </dl>
        )}
        {mode === 'ec2' && (
          <ScrollIn testId="so-hive-add-confirm" label={t('swarmOut.page.addEc2')} onCancel={onClose}
            // what is missing for building one (a permission, a default VPC to create)
            about={fleetStatus?.capability?.status === 'missing' && (
              <div data-testid="so-hive-cannot"><CapabilityLine cap={fleetStatus.capability} checking={false} onView={data.keepView} /></div>
            )}>
            {/* one click, one Hive: disabled while in flight, and a repeat of the same
                request id creates nothing more on the backend */}
            <Act main icon="add" disabled={busy || !addRequest} data-testid="so-hive-add-go"
              onClick={() => { const id = addRequest; if (!id) return; void act(async () => { await awsAccountService.addHive(id); onClose(); }); }}>
              {price != null ? t('swarmOut.settings.addConfirm', { usd: price, account: view?.account?.account_id ?? '' })
                : t('swarmOut.setup.addConfirmNoCost', { account: view?.account?.account_id ?? '' })}</Act>
            <Act onClick={onClose}>{t('swarmOut.setup.cancel')}</Act>
          </ScrollIn>
        )}
      </div>
      <div data-testid="so-add-ssh">
        <div className="sh-who">
          <span className="lk-mark" data-hue={2}><Icon n="dns" size="md" /></span>
          <div><h4>{t('swarmOut.page.addSsh')}</h4><p>{t('swarmOut.page.addSshNote')}</p></div>
          <span className="lk-acts"><Act small icon="link" disabled={busy} data-testid="so-ssh-add" onClick={() => { setEditingDefaults(false); onMode('ssh'); }}>{t('swarmOut.page.connect')}</Act></span>
        </div>
      </div>
      {/* the EC2 confirm has its own cancel beside it */}
      {mode === 'choose' && <div className="lk-acts"><Act small icon="close" onClick={onClose}>{t('swarmOut.setup.cancel')}</Act></div>}
    </div>
  );
}
