/**
 * SignInRows (Settings, Account and model) — how Swarm reaches the model, the account and the
 * main region.
 *
 * Two ways to the model (docs/design/2026-11-01-settings-account-merge.md §3): Bedrock through
 * the AWS account, or a Bedrock API key, for chat only (its form checks the key first and
 * stores it only after it worked). Without a connected account, Bedrock is still reached with
 * this computer's own AWS credentials, and it is called that. Outside the desktop app (a
 * Hive's web UI) AuthConfigPanel stands here: on a Hive it is the only place to see the
 * instance role or switch to a key. It is given the main region, which the row below changes,
 * and what it changed is read again.
 */
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { AwsAccountView } from '../../../services/awsAccount';
import { isDesktop } from '../../../services/tauri';
import { BedrockKeyForm } from '../../awsAccount/ConnectAccount';
import { regionOptions } from '../../awsAccount/regions';
import AuthConfigPanel from '../AuthConfigPanel';
import { Pick, Row, Seg } from '../kit';
import { sourceText, stateOf } from './accountState';
import type { Account } from './useAccount';

export default function SignInRows({ account, view, onConnect, askKey }: {
  account: Account; view: AwsAccountView; onConnect: () => void;
  /** a link came here for the key: its form is open */
  askKey: boolean;
}) {
  const { t } = useTranslation();
  const [keyOpen, setKeyOpen] = useState(askKey);
  const { busy } = account;
  const acct = view.account;
  const via = view.chat_via === 'bedrock_key' ? 'key' : 'aws';
  const shown = keyOpen ? 'key' : via;
  const row = useRef<HTMLDivElement>(null);
  const [keyBusy, setKeyBusy] = useState(false);
  const toWay = (way: 'aws' | 'key') => row.current?.querySelector<HTMLElement>(`[data-testid="model-provider-way-${way}"]`)?.focus();
  const closeKey = () => { if (!keyBusy) { setKeyOpen(false); toWay(via); } };
  const pick = (to: 'aws' | 'key') => {
    setKeyOpen(to === 'key');
    if (to === 'key' || via === 'aws') return;
    if (acct) void account.useForChat(); else onConnect();
  };
  const note = shown === 'key' ? t('ui.Settings.wayKeyNote') : acct ? sourceText(view, t) : t('ui.Settings.wayLocalNote');
  const next = stateOf(view, t).next?.kind;
  const regions = regionOptions(view.region).map((r) => ({ id: r.id, name: t(`ui.Settings.region_${r.id}`, { defaultValue: r.name }) }));
  return (
    <div data-part="signin" ref={row}>
      {isDesktop() ? (
        <Row title={<span tabIndex={-1}>{t('ui.Settings.way')}</span>} note={note} testid="model-provider" save={account.way} onEscape={keyOpen ? closeKey : undefined}
          more={keyOpen && (
            <div className="st-form">
              <BedrockKeyForm compact region={view.region ?? 'us-east-1'} context={acct?.context === 'internal' ? 'internal' : 'external'}
                onBusy={setKeyBusy} onDone={() => { setKeyOpen(false); toWay('key'); account.reload(); }} />
              <button type="button" className="bt-link" disabled={keyBusy} onClick={closeKey} data-testid="model-provider-key-cancel">{t('common.button.cancel')}</button>
            </div>
          )}>
          <Seg testid="model-provider-way" label={t('ui.Settings.way')} value={shown} disabled={busy || keyBusy} onChange={pick}
            items={[{ key: 'aws', label: t(acct ? 'ui.Settings.wayAccount' : 'ui.Settings.wayLocal') }, { key: 'key', label: t('ui.Settings.wayKey') }]} />
          {via === 'key' && !keyOpen && (
            <button type="button" className="bt-link" onClick={() => setKeyOpen(true)} data-testid="model-provider-new-key">{t('ui.Settings.wayNewKey')}</button>
          )}
        </Row>
      ) : (
        <div className="st-row"><div className="st-below"><AuthConfigPanel mode="settings" region={view.region} onVerifySuccess={account.reload} /></div></div>
      )}
      {acct && (
        <Row title={t('ui.Settings.accountId')} note={acct.ada?.role ? t('ui.Settings.accountRole', { role: acct.ada.role }) : undefined} testid="aws-account-row">
          <span>{acct.account_id ?? '—'}</span>
          {next !== 'change' && (
            <button type="button" className="bt-link" disabled={busy} onClick={onConnect} data-testid="aws-account-change">{t('ui.Settings.accountChange')}</button>
          )}
        </Row>
      )}
      {(isDesktop() || acct) && (
        <Row title={t('ui.Settings.region')} note={t('ui.Settings.regionNote')} testid="aws-account-region" save={account.region}>
          <Pick testid="aws-account-region-pick" label={t('ui.Settings.region')} value={view.region ?? 'us-east-1'} items={regions} disabled={busy}
            onChange={(id) => { void account.setRegion(id); }} />
        </Row>
      )}
    </div>
  );
}
