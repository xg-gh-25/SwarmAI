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
import { IDLE_MINUTES, idlePolicyLabel } from '../../idlePolicy';
import type { SettingsData } from './data';
import { box, dim, Field, link, muted, primaryBtn, select } from './parts';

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
    <div className="flex flex-col gap-3" data-testid="so-machine-choose">
      <div className={box} data-testid="so-add-ec2">
        <div className="flex flex-wrap items-center gap-3">
          <span className="bt-mark" data-hue={0} aria-hidden><span className="material-symbols-outlined icon-md">cloud</span></span>
          <div className="flex-1 min-w-[200px]">
            <div className="text-heading font-semibold">{t('swarmOut.page.addEc2')}</div>
            <div className={`text-small ${muted} flex flex-wrap items-baseline gap-x-2`}>
              <span data-testid="so-defaults-line">{t('swarmOut.page.defaultsLine', { what: defaultsWhat })}</span>
              <button type="button" className={link} aria-expanded={editingDefaults} data-testid="so-defaults-edit"
                onClick={() => setEditingDefaults((v) => !v)}>{editingDefaults ? t('swarmOut.page.done') : t('swarmOut.page.editDefaults')}</button>
            </div>
            <div className={`text-small ${muted}`}>
              {t('swarmOut.page.addEc2Note')}{price != null ? ` · ${t('swarmOut.settings.addCost', { usd: price })}` : ''}</div>
          </div>
          {mode === 'choose' && (
            <button type="button" className={primaryBtn} disabled={busy || data.read.account === undefined} data-testid="so-hive-add"
              onClick={() => { if (swarmaiMode) { setAddRequest(crypto.randomUUID()); onMode('ec2'); } else onLegacy(); }}>
              {t('swarmOut.page.create')}</button>
          )}
        </div>
        {editingDefaults && (
          <div className="mt-3.5 pt-3 border-t border-[var(--color-border)] text-small flex flex-col gap-3" data-testid="so-defaults-form">
            {swarmaiMode && (
              <Field label={t('swarmOut.settings.type')}>
                <select className={select} value={type} disabled={busy} data-testid="so-hive-type"
                  onChange={(ev) => void act(() => awsAccountService.setFleet({ instance_type: ev.target.value }))}>
                  {Object.keys(prices).length ? Object.keys(prices).map((k) => <option key={k} value={k}>{k}</option>) : <option value={type}>{type}</option>}
                </select>
              </Field>
            )}
            <Field label={t('swarmOut.settings.idleDefault')}>
              <span className="flex flex-col gap-1">
                <select className={`${select} self-start`} value={idle ?? ''} disabled={busy || idle === null} data-testid="so-idle"
                  aria-label={t('swarmOut.settings.idleDefault')}
                  onChange={(ev) => { const n = Number(ev.target.value); void act(async () => { await settingsService.updateAPIConfiguration({ hiveIdleStopMinutes: n }); data.keepIdle(n); }); }}>
                  {idle === null && <option value="">{t(data.read.idle === false ? 'swarmOut.settings.idleUnread' : 'swarmOut.loading')}</option>}
                  {IDLE_CHOICES.map((m) => <option key={m} value={m}>{minutesWord(m)}</option>)}
                </select>
                <span className={dim}>{t('swarmOut.settings.idleDefaultNote')}</span>
              </span>
            </Field>
            {region && (
              <Field label={t('swarmOut.settings.region')}>
                <span className="font-mono">{region}</span><span className={dim}> · {t('swarmOut.setup.regionSame')}</span>
              </Field>
            )}
          </div>
        )}
        {mode === 'ec2' && (
          <div className="mt-3.5 flex flex-col gap-2">
            {/* what is missing for building one (a permission, a default VPC to create) */}
            {fleetStatus?.capability?.status === 'missing' && (
              <div className="max-w-[560px]" data-testid="so-hive-cannot">
                <CapabilityLine cap={fleetStatus.capability} checking={false} onView={data.keepView} /></div>
            )}
            <div className="flex flex-wrap items-center gap-3">
              {/* one click, one Hive: disabled while in flight, and a repeat of the same
                  request id creates nothing more on the backend */}
              <button type="button" className={primaryBtn} disabled={busy || !addRequest} data-testid="so-hive-add-go"
                onClick={() => { const id = addRequest; if (!id) return; void act(async () => { await awsAccountService.addHive(id); onClose(); }); }}>
                {price != null ? t('swarmOut.settings.addConfirm', { usd: price, account: view?.account?.account_id ?? '' })
                  : t('swarmOut.setup.addConfirmNoCost', { account: view?.account?.account_id ?? '' })}</button>
              <button type="button" className={link} onClick={onClose}>{t('swarmOut.setup.cancel')}</button>
            </div>
          </div>
        )}
      </div>
      <div className={`${box} flex flex-wrap items-center gap-3`} data-testid="so-add-ssh">
        <span className="bt-mark" data-hue={2} aria-hidden><span className="material-symbols-outlined icon-md">dns</span></span>
        <div className="flex-1 min-w-[200px]">
          <div className="text-heading font-semibold">{t('swarmOut.page.addSsh')}</div>
          <div className={`text-small ${muted}`}>{t('swarmOut.page.addSshNote')}</div>
        </div>
        <button type="button" className={primaryBtn} disabled={busy} data-testid="so-ssh-add"
          onClick={() => { setEditingDefaults(false); onMode('ssh'); }}>{t('swarmOut.page.connect')}</button>
      </div>
      {/* the EC2 confirm has its own cancel beside it */}
      {mode === 'choose' && <div><button type="button" className={`text-small ${link}`} onClick={onClose}>{t('swarmOut.setup.cancel')}</button></div>}
    </div>
  );
}
