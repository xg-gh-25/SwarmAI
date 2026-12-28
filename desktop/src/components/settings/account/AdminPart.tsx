/**
 * AdminPart (Settings, Account and model) — what an administrator asks for, behind one tile:
 * the identity the account is used with, why its state is what it is, when it was confirmed,
 * what chat uses, the AWS profile the tools Swarm runs use, and the permission template.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { AwsAccountView } from '../../../services/awsAccount';
import { CopyTemplate } from '../../awsAccount/HiveFleet';
import { Fact, Tile } from '../../look';
import { Part } from '../kit';

export default function AdminPart({ view }: { view: AwsAccountView }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const acct = view.account;
  const code = (text: string) => <span className="st-code">{text}</span>;
  return (
    <Part icon="more_horiz" hue={5} title={t('ui.Settings.optional')} bare testid="account-admin">
      <div className="lk-tiles st-half">
        <Tile icon="admin_panel_settings" hue={5} label={t('ui.Settings.admin')} open={open} onClick={() => setOpen(!open)} data-testid="account-admin-toggle" />
      </div>
      {open && (
        <div className="lk-card st-tiled" data-testid="account-admin-body">
          <dl>
            {acct?.caller_arn && <Fact label={t('settings.awsAccount.callerArn')}>{code(acct.caller_arn)}</Fact>}
            {view.state_detail && <Fact label={t('settings.awsAccount.stateDetail')}>{view.state_detail}</Fact>}
            {acct?.verified_at && <Fact label={t('settings.awsAccount.verifiedAt')}>{new Date(acct.verified_at).toLocaleString()}</Fact>}
            <Fact label={t('settings.awsAccount.chatVia')}>{t(`settings.awsAccount.chatViaValue.${view.chat_via}`)}</Fact>
            <Fact label={t('settings.awsAccount.profileFile')}>{code(view.profile_file)}</Fact>
            {acct && <Fact label={t('ui.Settings.template')}><span>{t('settings.awsAccount.giveTemplate')}</span><CopyTemplate /></Fact>}
          </dl>
          {acct?.derived && <p className="st-quiet">{t('settings.awsAccount.derived')}</p>}
        </div>
      )}
    </Part>
  );
}
