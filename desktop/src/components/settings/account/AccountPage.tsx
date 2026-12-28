/**
 * AccountPage (Settings, Account and model; also what `ai-models`, `aws-account` and `hive`
 * open) — the one AWS account Swarm thinks, runs machines, stores files and hears with, and
 * the model. First whether it works now (./StateCard), then how Swarm signs in, the account
 * and its main region (./SignInRows), the models and how much they think (./ModelsPart), and
 * behind one tile what an administrator asks for (./AdminPart).
 *
 * Connecting, changing and signing in again happen in place (awsAccount/ConnectAccount). The
 * chat's sign-in line can ask for the in-app sign-in: the page goes straight into it.
 *
 * A link for the model (`ai-models`) that is followed because the model cannot be reached
 * opens what fixes it: the key's form when chat uses a key, the card when the account needs
 * the person, else the models.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { AwsAccountView } from '../../../services/awsAccount';
import { isDesktop } from '../../../services/tauri';
import ConnectAccount, { type ConnectStart } from '../../awsAccount/ConnectAccount';
import { takeSignInRequest } from '../../common/settingsEvents';
import { OverlayLoading } from '../../layout/OverlayState';
import { Lead, ReadFailed, SetPage, type Landing } from '../kit';
import { useConfig } from '../settingsData';
import AdminPart from './AdminPart';
import ModelsPart from './ModelsPart';
import SignInRows from './SignInRows';
import StateCard from './StateCard';
import { useAccount } from './useAccount';

/** Where a link for the model goes. */
function modelPart(view: AwsAccountView): string {
  if (!isDesktop() || view.chat_via === 'bedrock_key') return 'signin';
  return view.state === 'connected' ? 'models' : 'state';
}

export default function AccountPage({ at }: { at?: Landing }) {
  const { t } = useTranslation();
  const settings = useConfig();
  const account = useAccount(settings.put);
  const { view, unread, reload, keep } = account;
  const [connecting, setConnecting] = useState<ConnectStart | null>(null);
  const steps = useRef<HTMLDivElement>(null);
  const page = useRef<HTMLDivElement>(null);

  // the chat's sign-in line asked for the in-app sign-in
  const asked = at?.asked;
  useEffect(() => {
    if (!view || view.state !== 'needs_login' || !takeSignInRequest()) return;
    const src = view.account?.source;
    if (src === 'sso' || src === 'login') setConnecting(src);
  }, [view, asked]);
  // the steps replace the page, and the page the steps: the keyboard goes on from there
  const was = useRef(false);
  useEffect(() => {
    if (connecting) steps.current?.focus();
    else if (was.current) page.current?.querySelector<HTMLElement>('[data-part="state"] [tabindex="-1"]')?.focus();
    was.current = !!connecting;
  }, [connecting]);

  const forModel = at?.part === 'models';
  // an account that cannot be read does not hide the models
  const part = forModel && view ? modelPart(view) : at?.part;
  const land = useMemo(() => (asked === undefined ? undefined : { part, asked }), [part, asked]);
  const ready = (!!view || unread) && (!!settings.config || settings.failed);

  if (connecting) {
    const a = view?.account;
    return (
      <SetPage>
        <div ref={steps} tabIndex={-1} data-testid="aws-account-connect">
          <ConnectAccount mode="settings" start={connecting}
            prefill={{ accountId: a?.account_id, region: a?.region, ada: a?.ada, sso: a?.sso }}
            onConnected={(v) => { keep(v); setConnecting(null); }}
            onCancel={() => { setConnecting(null); reload(); }} />
        </div>
      </SetPage>
    );
  }
  return (
    <SetPage at={land} ready={ready} title={t('ui.Settings.account')} sub={t('ui.Settings.accountSub')}>
      <div ref={page} data-testid="aws-account-tab">
        {unread && (
          <Lead hue="error" mark={{ icon: 'cloud_off', hue: 'error' }} title={t('ui.Settings.accountUnread')}>
            <ReadFailed onRetry={reload} testid="aws-account-failed">{t('settings.awsAccount.loadFailed')}</ReadFailed>
          </Lead>
        )}
        {!view && !unread && <OverlayLoading testid="aws-account-loading" />}
        {view && (
          <>
            <StateCard account={account} view={view} onConnect={setConnecting} />
            <SignInRows key={forModel ? asked : 'rows'} account={account} view={view} onConnect={() => setConnecting('pick')} askKey={forModel && view.chat_via === 'bedrock_key'} />
          </>
        )}
        <ModelsPart settings={settings} />
        {view && <AdminPart view={view} />}
      </div>
    </SetPage>
  );
}
