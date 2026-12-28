/**
 * accountState — what the account's card says and the one thing to do about it, from the
 * backend's view (GET /aws-account). Pure.
 *
 * The one thing (`next`) is the backend's own `remediation.action`, the same the chat's
 * sign-in line offers: type its command into the SwarmAI terminal, sign in inside the app, or
 * change the account. An account not confirmed yet only has to be checked again; none at all
 * is connected first.
 *
 * @exports stateOf, gapsOf, checkedNow, sourceText, StateOfAccount
 */
import type { AwsAccountView } from '../../../services/awsAccount';
import type { ConnectStart } from '../../awsAccount/ConnectAccount';

type T = (key: string, values?: Record<string, unknown>) => string;

/** What the account is used for here; Hives are Swarm Out's. */
const CAPS = ['bedrock', 'storage', 'voice'] as const;
export type Cap = (typeof CAPS)[number];

/** What cannot be used, or could not be told. Bedrock is not asked about while chat uses a key. */
export function gapsOf(view: AwsAccountView): Cap[] {
  const caps = view.capabilities;
  return caps && checkedNow(view) ? CAPS.filter((c) => caps[c] && caps[c].status !== 'ok' && caps[c].status !== 'not_applicable') : [];
}

/** Whether what is known was found for the way and the main region there are now. */
export function checkedNow(view: AwsAccountView): boolean {
  const caps = view.capabilities;
  if (!caps || (caps.main_region && caps.main_region !== view.region)) return false;
  return view.chat_via === 'bedrock_key' || caps.bedrock?.status !== 'not_applicable';
}

export type Next =
  | { kind: 'terminal'; command: string; title: string }
  | { kind: 'signIn'; start: ConnectStart }
  | { kind: 'change' } | { kind: 'connect' } | { kind: 'check' };

export interface StateOfAccount {
  /** works / needs the person / nothing to say yet, or not connected */
  tone: 'ok' | 'you' | 'off';
  title: string;
  line: string;
  next: Next | null;
}

function fixOf(view: AwsAccountView): Next {
  const source = view.account?.source;
  if (source === 'sso' || source === 'login') return { kind: 'signIn', start: source };
  const action = view.remediation?.action;
  if (action?.kind === 'terminal') return action;
  return action?.kind === 'sign_in' ? { kind: 'signIn', start: 'pick' } : { kind: 'change' };
}

export function sourceText(view: AwsAccountView, t: T): string {
  const a = view.account;
  if (!a?.source) return '';
  return t(`settings.awsAccount.source.${a.source}`, { name: a.profile ?? '' }) + (a.ada?.role ? ` (${a.ada.role})` : '');
}

export function stateOf(view: AwsAccountView, t: T): StateOfAccount {
  const remedy = (key: string) => t(`settings.awsAccount.remedy.${key}`);
  const byKey = view.chat_via === 'bedrock_key';
  if (!view.account || view.state === 'unconnected') {
    return { tone: 'off', title: t(byKey ? 'ui.Settings.stateKeyOnly' : 'ui.Settings.stateNone'),
      line: t(byKey ? 'ui.Settings.stateKeyOnlyLine' : 'ui.Settings.stateNoneLine'), next: { kind: 'connect' } };
  }
  if (view.state === 'needs_login') {
    const next = fixOf(view);
    const ada = view.account.source === 'ada';
    return { tone: 'you', title: t('ui.Settings.stateSignIn'), next,
      // with a button for it the line says what is wrong, not what to type
      line: next.kind === 'terminal' ? remedy(ada ? 'expired_ada' : 'expired') : remedy(ada ? 'needs_login_ada' : 'needs_login') };
  }
  if (view.state === 'account_mismatch') return { tone: 'you', title: t('ui.Settings.stateOther'), line: remedy('account_mismatch'), next: { kind: 'change' } };
  if (view.state !== 'connected') return { tone: 'you', title: t('ui.Settings.stateUnsure'), line: remedy('unverified'), next: { kind: 'check' } };
  if (!checkedNow(view)) return { tone: 'ok', title: t('ui.Settings.stateConnected'), line: t('settings.awsAccount.notChecked'), next: null };
  if (gapsOf(view).length) return { tone: 'you', title: t('ui.Settings.stateGaps'), line: '', next: null };
  return { tone: 'ok', title: t('ui.Settings.stateOk'), line: '', next: null };
}
