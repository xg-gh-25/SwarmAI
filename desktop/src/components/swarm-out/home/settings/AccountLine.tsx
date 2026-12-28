/**
 * AccountLine — the AWS account Elastic Workers and the EC2 machines are in, as one setting.
 *
 * Exports: AccountLine
 */
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { AwsAccountView } from '../../../../services/awsAccount';
import ConnectAccount from '../../../awsAccount/ConnectAccount';
import { CapabilityLine } from '../../../awsAccount/HiveFleet';
import { Act, Setting, Tag } from '../../../look';
import { CopyButton } from './parts';

/** The AWS account as a setting: its ID exactly as AWS writes it (copyable), its region under it,
 *  and "Change account" at the right. Not connected (or needing sign-in), its state and
 *  Connect. What it cannot do yet, when that blocks building a Hive. Change opens the sign-in
 *  flow here, with its warning. */
export function AccountLine({ view, onView, failed }: {
  view: AwsAccountView | null; onView: (v: AwsAccountView) => void;
  /** the account could not be read (said so; nothing is offered on a guess) */
  failed: boolean;
}) {
  const { t } = useTranslation();
  const [connecting, setConnecting] = useState(false);
  // the sign-in goes with the focus in it: back to the button that opened it
  const button = useRef<HTMLButtonElement>(null);
  const close = () => { setConnecting(false); button.current?.focus({ preventScroll: true }); };
  const acct = view?.account ?? null;
  const id = acct?.account_id ?? null;
  const region = view?.region ?? acct?.region ?? null;
  const state = view?.state ?? null;
  const ok = state === 'connected';
  const hiveCap = view?.capabilities?.hive ?? null;
  const said = !ok || !acct;
  const stateWord = state ? (acct ? t(`swarmOut.setup.state.${state}`, { defaultValue: state }) : t('swarmOut.page.noAccount'))
    : failed ? t('swarmOut.setup.unreadable') : t('swarmOut.loading');
  const word = said && <span data-testid="so-account-state">{stateWord}</span>;
  return (
    <div className="lk-card lk-settings" data-testid="so-set-account">
      <Setting name={id ? <span className="sh-mono" data-testid="so-account-id-value">{id}</span> : word}
        note={region && <span data-testid="so-account-region">{region}</span>}
        below={acct && hiveCap && hiveCap.status !== 'ok' && hiveCap.status !== 'not_applicable' && <CapabilityLine cap={hiveCap} checking={false} onView={onView} />}>
        {id && said && <Tag hue={state && state !== 'unconnected' ? 'soon' : 'off'}>{word}</Tag>}
        {id && <CopyButton value={id} label={t('swarmOut.page.copyAccount')} testId="so-account-id-copy" />}
        {view && view.supported !== false && (
          <Act small icon={acct ? 'swap_horiz' : 'key'} ref={button} onClick={() => setConnecting((c) => !c)} aria-expanded={connecting} data-testid="so-account-change">
            {acct ? t('swarmOut.page.change') : t('swarmOut.setup.connect')}</Act>
        )}
      </Setting>
      {connecting && (
        <div className="sh-form" data-testid="so-account-connect">
          {acct && <p data-tone="soon">{t('swarmOut.setup.changeWarn')}</p>}
          <ConnectAccount mode="settings" start="pick" onConnected={(v) => { onView(v); close(); }} onCancel={close} />
        </div>
      )}
    </div>
  );
}
