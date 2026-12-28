/**
 * HiveGuide — what the Swarm Out panel shows when there is nowhere to send a task yet:
 * the AWS account is not connected. Swarm Out sends tasks to the person's own AWS (Hives
 * on EC2, Elastic Workers on AgentCore Runtime); once the account is connected SwarmAI
 * prepares Elastic Workers by itself, so this is the only setup step the panel asks for: it
 * comes first and is the page's tinted card.
 * The account is connected right here, with the same sign-in flow as the App's Settings
 * (ConnectAccount): the person is never sent away from Swarm Out to do it.
 * A stopped Hive is never a reason to show it: a dispatch starts one.
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { AwsAccountView } from '../../services/awsAccount';
import ConnectAccount from '../awsAccount/ConnectAccount';
import { Act, Icon } from '../look';

export function HiveGuide({ onConnected }: { onConnected?: (view: AwsAccountView) => void }) {
  const { t } = useTranslation();
  const [connecting, setConnecting] = useState(false);
  // cancelled, the sign-in is gone with the focus in it: back to the button that opened it
  const button = useRef<HTMLButtonElement>(null);
  const [left, setLeft] = useState(0);
  useEffect(() => { if (left) button.current?.focus({ preventScroll: true }); }, [left]);
  return (
    <section className="lk-focus sh-guide" data-hue={0} data-testid="swarm-out-hive-guide" data-case="no-account">
      <div className="sh-who">
        <span className="lk-mark"><Icon n="cloud_upload" size="md" /></span>
        <div><h2>{t('swarmOut.guide.title')}</h2><p>{t('swarmOut.guide.why')}</p></div>
      </div>
      {!connecting ? (
        <div className="lk-foot"><div className="lk-acts">
          <Act main icon="key" ref={button} data-testid="swarm-out-connect-account" onClick={() => setConnecting(true)}>{t('swarmOut.guide.connect')}</Act>
          <small className="sh-beside">{t('swarmOut.guide.once')}</small>
        </div></div>
      ) : (
        <div className="lk-foot" data-testid="swarm-out-connect-flow">
          <ConnectAccount mode="settings" start="pick"
            onConnected={(v) => { setConnecting(false); onConnected?.(v); }} onCancel={() => { setConnecting(false); setLeft((n) => n + 1); }} />
        </div>
      )}
    </section>
  );
}
