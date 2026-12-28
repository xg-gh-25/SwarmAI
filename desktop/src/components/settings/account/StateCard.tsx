/**
 * StateCard (Settings, Account and model) — the page's tinted card: whether the account works,
 * the one thing to do when it does not (./accountState), and "check again", which checks in
 * place: the sign-in, then what can be used with it. After the sign-in command was typed into the terminal, checking
 * again is the next step, also when the chat's sign-in line typed it.
 *
 * In the web UI there is no terminal: the command is copied.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { AwsAccountView } from '../../../services/awsAccount';
import { isDesktop } from '../../../services/tauri';
import { copyToClipboard } from '../../../utils/clipboard';
import type { ConnectStart } from '../../awsAccount/ConnectAccount';
import { CopyTemplate } from '../../awsAccount/HiveFleet';
import { markTerminalRun, runInTerminal, terminalRunRecently } from '../../common/settingsEvents';
import { Act, type Hue } from '../../look';
import { Lead } from '../kit';
import { checkedNow, gapsOf, sourceText, stateOf } from './accountState';
import type { Account } from './useAccount';

const MARK = { ok: 'check', you: 'priority_high', off: 'link_off' } as const;
const HUE = { ok: 'good', you: 'soon', off: 'error' } as const;

export default function StateCard({ account, view, onConnect }: {
  account: Account; view: AwsAccountView; onConnect: (start: ConnectStart) => void;
}) {
  const { t } = useTranslation();
  const [launched, setLaunched] = useState(terminalRunRecently);
  const [copied, setCopied] = useState(false);
  const { tone, title, line, next } = stateOf(view, t);
  const { busy, checking, checkFailed, again } = account;
  const gaps = gapsOf(view);
  const caps = checkedNow(view) ? view.capabilities : null;
  const typed = next?.kind === 'terminal' && launched;
  // no account, and chat works with a key: something is missing, nothing is broken
  const hue: Hue = tone === 'off' && view.chat_via === 'bedrock_key' ? 'soon' : HUE[tone];

  const terminal = async (command: string, name: string) => {
    if (!isDesktop()) { setCopied(await copyToClipboard(command)); return; }
    runInTerminal(command, name);
    markTerminalRun();
    setLaunched(true);
  };
  const checkNext = typed || next?.kind === 'check';
  return (
    <Lead part="state" testid="aws-account-state" hue={hue} mark={{ icon: MARK[tone], hue }} title={title} side={(
      <>
        {next?.kind === 'signIn' && (
          <Act main icon="login" disabled={busy} onClick={() => onConnect(next.start)} data-testid="aws-account-sign-in">{t('settings.awsAccount.signInAgain')}</Act>
        )}
        {next?.kind === 'terminal' && (
          <Act main={!typed} icon={isDesktop() ? 'terminal' : 'content_copy'} disabled={busy} onClick={() => { void terminal(next.command, next.title); }} data-testid="aws-account-terminal">
            {isDesktop() ? t('credentialBanner.inTerminal') : copied ? t('credentialBanner.copied') : t('credentialBanner.copy')}
          </Act>
        )}
        {(next?.kind === 'change' || next?.kind === 'connect') && (
          <Act main icon={next.kind === 'connect' ? 'add_link' : 'swap_horiz'} disabled={busy} onClick={() => onConnect('pick')} data-testid="aws-account-change">
            {t(next.kind === 'connect' ? 'settings.awsAccount.connect' : 'settings.awsAccount.change')}
          </Act>
        )}
        {view.account && (
          <Act main={checkNext} icon="refresh" disabled={busy} onClick={() => { void again(); }} data-testid="aws-account-verify">{t('ui.Settings.checkAgain')}</Act>
        )}
      </>
    )}>
      {line && <p data-testid="aws-account-remedy">{line}</p>}
      {view.account && (
        <p>{[view.account.account_id, sourceText(view, t), caps?.checked_at && t('settings.awsAccount.checkedAt', { time: new Date(caps.checked_at).toLocaleString() })].filter(Boolean).join(' · ')}</p>
      )}
      {typed && <p data-testid="aws-account-terminal-hint">{t('settings.awsAccount.terminalHint', { command: next.command })}</p>}
      {!view.supported && <p>{t('settings.awsAccount.unsupported')}</p>}
      {caps && gaps.length > 0 && (
        <ul data-testid="aws-account-gaps">
          {gaps.map((c) => (
            <li key={c}>
              {t(`settings.awsAccount.cap.${c}`)} · <span className="st-warn">{t(`settings.awsAccount.capStatus.${caps[c].status}`)}</span>
              {caps[c].detail && <p className="st-quiet">{caps[c].detail}</p>}
            </li>
          ))}
        </ul>
      )}
      {caps?.storage?.status === 'missing' && <div className="lk-acts st-acts"><span>{t('settings.awsAccount.giveTemplate')}</span><CopyTemplate /></div>}
      <p role="status" className={checkFailed ? 'st-warn' : undefined} data-testid="aws-account-said">
        {checking ? t('ui.Settings.checking') : checkFailed ? t('settings.awsAccount.actionFailed') : ''}
      </p>
    </Lead>
  );
}
