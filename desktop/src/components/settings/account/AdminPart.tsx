/**
 * AdminPart (Settings, Account and model) — what an administrator asks for, behind one line:
 * the identity the account is used with, why its state is what it is, when it was confirmed,
 * what chat uses, the AWS profile the tools Swarm runs use, and the permission template.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { AwsAccountView } from '../../../services/awsAccount';
import { CopyTemplate } from '../../awsAccount/HiveFleet';
import { Row } from '../kit';

export default function AdminPart({ view }: { view: AwsAccountView }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const acct = view.account;
  return (
    <div className="st-foot" data-testid="account-admin">
      <button type="button" className="bt-link" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="account-admin-toggle">
        {t(open ? 'ui.Settings.adminHide' : 'ui.Settings.admin')}
      </button>
      {open && (
        <div className="st-more" data-testid="account-admin-body">
          {acct?.caller_arn && <Row title={t('settings.awsAccount.callerArn')} note={<span className="st-code">{acct.caller_arn}</span>} />}
          {view.state_detail && <Row title={t('settings.awsAccount.stateDetail')} note={view.state_detail} />}
          {acct?.verified_at && <Row title={t('settings.awsAccount.verifiedAt')} note={new Date(acct.verified_at).toLocaleString()} />}
          <Row title={t('settings.awsAccount.chatVia')} note={t(`settings.awsAccount.chatViaValue.${view.chat_via}`)} />
          <Row title={t('settings.awsAccount.profileFile')} note={<span className="st-code">{view.profile_file}</span>} />
          {acct && <Row title={t('ui.Settings.template')} note={t('settings.awsAccount.giveTemplate')}><CopyTemplate /></Row>}
          {acct?.derived && <p className="st-quiet">{t('settings.awsAccount.derived')}</p>}
        </div>
      )}
    </div>
  );
}
