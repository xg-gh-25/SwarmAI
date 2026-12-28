/**
 * AccountLine — the AWS account Elastic Workers and the EC2 machines are in, in one line.
 *
 * Exports: AccountLine
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { AwsAccountView } from '../../../../services/awsAccount';
import ConnectAccount from '../../../awsAccount/ConnectAccount';
import { CapabilityLine } from '../../../awsAccount/HiveFleet';
import { TONE_VAR } from '../../tone';
import { box, CopyButton, link, muted, quiet } from './parts';

/** The AWS account in one muted line: its ID exactly as AWS writes it (copyable), its region,
 *  and "change account" at the right. Not connected (or needing sign-in), its state and
 *  Connect. What it cannot do yet, when that blocks building a Hive. Change opens the sign-in
 *  flow here, with its warning. */
export function AccountLine({ view, onView, failed }: {
  view: AwsAccountView | null; onView: (v: AwsAccountView) => void;
  /** the account could not be read (said so; nothing is offered on a guess) */
  failed: boolean;
}) {
  const { t } = useTranslation();
  const [connecting, setConnecting] = useState(false);
  const acct = view?.account ?? null;
  const id = acct?.account_id ?? null;
  const region = view?.region ?? acct?.region ?? null;
  const state = view?.state ?? null;
  const ok = state === 'connected';
  const hiveCap = view?.capabilities?.hive ?? null;
  return (
    <div data-testid="so-set-account">
      <div className={`flex flex-wrap items-baseline gap-x-2 gap-y-1 text-small ${muted}`}>
        {id && (
          <span className="inline-flex items-baseline gap-2" data-testid="so-account-id">
            <span className="font-mono text-[var(--color-text-secondary)]" data-testid="so-account-id-value">{id}</span>
            <CopyButton value={id} testId="so-account-id-copy" className={quiet} />
          </span>
        )}
        {id && region && <span aria-hidden>·</span>}
        {region && <span className="font-mono" data-testid="so-account-region">{region}</span>}
        {(!ok || !acct) && (
          <span className="inline-flex items-center gap-1.5" data-testid="so-account-state"
            style={state && state !== 'unconnected' ? { color: TONE_VAR.attention } : undefined}>
            {(id || region) && <span aria-hidden className={muted}>·</span>}
            {state ? (acct ? t(`swarmOut.setup.state.${state}`, { defaultValue: state }) : t('swarmOut.page.noAccount'))
              : failed ? t('swarmOut.setup.unreadable') : t('swarmOut.loading')}
          </span>
        )}
        {view && view.supported !== false && (
          <button type="button" className={`ml-auto ${ok ? quiet : link}`} onClick={() => setConnecting((c) => !c)} aria-expanded={connecting}
            data-testid="so-account-change">
            {acct ? t('swarmOut.page.change') : t('swarmOut.setup.connect')}
          </button>
        )}
      </div>
      {acct && hiveCap && hiveCap.status !== 'ok' && hiveCap.status !== 'not_applicable' && (
        <div className="mt-2"><CapabilityLine cap={hiveCap} checking={false} onView={onView} /></div>
      )}
      <div className="so-expand" data-open={connecting}>
        <div>
          {connecting && (
            <div className={`${box} mt-3`} data-testid="so-account-connect">
              {acct && <p className="m-0 mb-3 text-small" style={{ color: TONE_VAR.attention }}>{t('swarmOut.setup.changeWarn')}</p>}
              <ConnectAccount mode="settings" start="pick"
                onConnected={(v) => { onView(v); setConnecting(false); }} onCancel={() => setConnecting(false)} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
