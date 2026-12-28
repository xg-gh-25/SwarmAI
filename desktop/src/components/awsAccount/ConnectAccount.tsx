/**
 * Connect (or change) the SwarmAI AWS account — wizard steps ② ③ ④ (design
 * docs/design/2026-10-31-swarmai-aws-account.md §6.1, §6.3, §6.3b, §7.5). Shared by the
 * setup wizard and Settings, Account and model ("Change account", "Sign in again").
 *
 * ② The accounts this machine already reaches are listed at once (stage 1 reads only
 *    the configuration) and verified row by row in the background (stage 2, only the
 *    rows that cannot prompt; the others get a button the person clicks). One decision:
 *    which account. An account ID typed in is the anchor: rows of other accounts are
 *    greyed out.
 * ③ Signing in when nothing usable was found: ADA (Midway expired → "run mwinit -f",
 *    retried every 5 s until it works), AWS SSO in the app (code shown here, browser
 *    opened, polled), AWS login (through the AWS CLI), and "more ways" (a profile,
 *    access keys, the instance role).
 * ④ The backend verifies the candidate with STS before anything changes (a failure
 *    keeps the current account), then the capabilities are shown, one line each.
 *
 * Drawn from ../look; its fields and steps are ../settings/settings.css (.st-steps).
 *
 * Every screen keeps the same exits: back, another way, chat only, configure later. A
 * change to another account while Hives run in the current one asks first (keep them,
 * stop and delete only; or delete them before changing).
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import {
  awsAccountService, problemOf, type AccountProblem, type AwsAccountView, type Candidate,
  type DetectResult, type DetectRow, type SsoAccount, type SsoStarted, type VerifyRowResult,
} from '../../services/awsAccount';
import { systemService } from '../../services/system';
import { openExternal } from '../../utils/openExternal';
import { copyToClipboard } from '../../utils/clipboard';
import { isDesktop } from '../../services/tauri';
import { markTerminalRun, runInTerminal } from '../common/settingsEvents';
import { Act, Chevron, Fact, Icon, Tag, type Hue } from '../look';
import '../settings/settings.css';

const ACCOUNT_RE = /^\d{12}$/;
const REGION_RE = /^[a-z]{2}(-[a-z]+)+-\d$/;
const ADA_RETRY_MS = 5000;
const LOGIN_POLL_MS = 3000;
const CLI_INSTALL_URL = 'https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html';

export type ConnectStart = 'pick' | 'ada' | 'sso' | 'login';

export interface ConnectPrefill {
  accountId?: string | null;
  region?: string | null;
  ada?: { role?: string | null; provider?: string | null } | null;
  sso?: { start_url?: string | null; sso_region?: string | null; role?: string | null } | null;
}

export interface ConnectAccountProps {
  mode: 'onboarding' | 'settings';
  /** ④ done: the account is connected (the view after the capability checks) */
  onConnected: (view: AwsAccountView) => void;
  /** a chat key was checked and stored (wizard only: chat works, Hive waits) */
  onChatOnly?: () => void;
  /** "Configure later" (wizard) */
  onLater?: () => void;
  /** back to the settings page */
  onCancel?: () => void;
  start?: ConnectStart;
  prefill?: ConnectPrefill;
}

type Screen =
  | { kind: 'pick' }
  | { kind: 'ada' }
  | { kind: 'ada_wait'; cand: Candidate }
  | { kind: 'sso'; target?: { accountId: string | null; role: string | null } }
  | { kind: 'sso_wait'; flow: SsoStarted; startUrl: string; ssoRegion: string; target?: { accountId: string | null; role: string | null } }
  | { kind: 'sso_pick'; accounts: SsoAccount[]; startUrl: string; ssoRegion: string; target?: { accountId: string | null; role: string | null } }
  | { kind: 'login' }
  | { kind: 'login_wait' }
  | { kind: 'more' }
  | { kind: 'chat' }
  | { kind: 'old_hives'; cand: Candidate; problem: AccountProblem }
  | { kind: 'verified'; view: AwsAccountView };

type RowStatus = VerifyRowResult | { status: 'pending' };

/** Rows with the same account, role and kind of sign-in read as one line ("2 profiles"). */
interface Group { key: string; rows: DetectRow[]; accountId: string | null }

const isAda = (r: DetectRow) => r.kind === 'ada' || r.kind === 'ada_default';

function groupRows(rows: DetectRow[]): Group[] {
  const groups: Group[] = [];
  const byKey = new Map<string, Group>();
  for (const r of rows) {
    const key = r.account_id && (isAda(r) || r.kind === 'sso')
      ? `${r.account_id}|${r.role ?? ''}|${isAda(r) ? 'ada' : r.kind}`
      : `solo|${r.profile}`;
    const g = byKey.get(key);
    if (g) g.rows.push(r);
    else {
      const ng = { key, rows: [r], accountId: r.account_id };
      byKey.set(key, ng);
      groups.push(ng);
    }
  }
  return groups;
}

/** the Midway sign-in, a fixed string (the same as core/auth_remediation's `ada` action) */
const MWINIT = 'mwinit -f';

/** One screen of the way: its title, what it is about, what is on it. The button that led here
 *  went with the screen before, so the keyboard goes on from the title. */
function Step({ title, lead, children, testid }: { title: ReactNode; lead?: ReactNode; children: ReactNode; testid: string }) {
  const head = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const at = document.activeElement;
    if (!at || at === document.body) head.current?.focus({ preventScroll: true });
  }, [testid]);
  return (
    <div key={testid} className="st-steps" data-testid={testid}>
      <h2 ref={head} tabIndex={-1}>{title}</h2>
      {lead && <p>{lead}</p>}
      {children}
    </div>
  );
}

/** Something is waited for: what, and what the person can do meanwhile. */
function Waiting({ children }: { children: ReactNode }) {
  return <div className="st-said"><span className="material-symbols-outlined icon-sm animate-spin" aria-hidden>progress_activity</span><div>{children}</div></div>;
}

export default function ConnectAccount({
  mode, onConnected, onChatOnly, onLater, onCancel, start = 'pick', prefill,
}: ConnectAccountProps) {
  const { t } = useTranslation();
  const mounted = useRef(true);
  useEffect(() => () => { mounted.current = false; }, []);

  const [screen, setScreen] = useState<Screen>(
    start === 'sso' ? { kind: 'sso', target: { accountId: prefill?.accountId ?? null, role: prefill?.sso?.role ?? null } }
      : { kind: start } as Screen);
  const [detect, setDetect] = useState<DetectResult | null>(null);
  const [detectFailed, setDetectFailed] = useState(false);
  const [rowStatus, setRowStatus] = useState<Record<string, RowStatus>>({});
  const [picked, setPicked] = useState<string | null>(null);
  const [accountId, setAccountId] = useState(prefill?.accountId ?? '');
  const [region, setRegion] = useState(prefill?.region ?? 'us-east-1');
  const [context, setContext] = useState<'internal' | 'external' | null>(null);
  const [showMethods, setShowMethods] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<AccountProblem | null>(null);

  const anchor = ACCOUNT_RE.test(accountId.trim()) ? accountId.trim() : null;
  const regionOk = REGION_RE.test(region.trim());
  const ctx = context ?? detect?.context ?? 'external';

  // ── ② detection: stage 1 at once, stage 2 row by row ─────────────────────
  const [detectRun, setDetectRun] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setDetectFailed(false);
    awsAccountService.detect().then((d) => {
      if (cancelled) return;
      setDetect(d);
      const init: Record<string, RowStatus> = {};
      for (const r of d.rows) {
        init[r.profile] = r.verify === 'auto' ? { status: 'pending' }
          : r.verify === 'check' ? { status: 'check', detail: r.detail ?? undefined }
          : { status: 'needs_login' };
      }
      setRowStatus(init);
      for (const r of d.rows.filter((x) => x.verify === 'auto')) {
        awsAccountService.verifyRow(r.profile)
          .then((res) => { if (!cancelled) setRowStatus((s) => ({ ...s, [r.profile]: res })); })
          .catch(() => { if (!cancelled) setRowStatus((s) => ({ ...s, [r.profile]: { status: 'failed' } })); });
      }
    }).catch(() => { if (!cancelled) setDetectFailed(true); });
    return () => { cancelled = true; };
  }, [detectRun]);

  const groups = useMemo(() => groupRows(detect?.rows ?? []), [detect]);

  const groupAccount = useCallback((g: Group): string | null => {
    if (g.accountId) return g.accountId;
    for (const r of g.rows) {
      const st = rowStatus[r.profile];
      if (st && 'account_id' in st && st.account_id) return st.account_id;
    }
    return null;
  }, [rowStatus]);

  const groupStatus = useCallback((g: Group): RowStatus['status'] => {
    const order: RowStatus['status'][] = ['verified', 'pending', 'check', 'needs_login', 'timeout', 'failed', 'invalid'];
    const sts = g.rows.map((r) => rowStatus[r.profile]?.status ?? 'pending');
    return order.find((o) => sts.includes(o)) ?? 'failed';
  }, [rowStatus]);

  const selectable = useCallback((g: Group): boolean => {
    const st = groupStatus(g);
    if (st !== 'verified' && st !== 'pending') return false;
    const acct = groupAccount(g);
    return !(anchor && acct && acct !== anchor);
  }, [anchor, groupAccount, groupStatus]);

  // the default: ADA's own profile, then an ADA profile of the same account, then the
  // first verified row (only rows already verified; the person can pick any row)
  const defaultKey = useMemo(() => {
    const ok = groups.filter((g) => selectable(g) && groupStatus(g) === 'verified');
    const adaOwn = ok.find((g) => g.rows.some((r) => r.kind === 'ada_default'));
    const ownAcct = groups.find((g) => g.rows.some((r) => r.kind === 'ada_default'))?.accountId;
    return (adaOwn ?? ok.find((g) => isAda(g.rows[0]) && g.accountId === ownAcct) ?? ok[0])?.key ?? null;
  }, [groups, selectable, groupStatus]);
  const selectedKey = picked && groups.some((g) => g.key === picked && selectable(g)) ? picked : defaultKey;
  const selected = groups.find((g) => g.key === selectedKey) ?? null;

  // ── connect (④): the backend verifies first; a failure keeps the current account ──
  const connect = useCallback(async (cand: Candidate, keep?: 'keep', quiet = false): Promise<boolean> => {
    if (!quiet) { setBusy(true); setError(null); }
    try {
      const v = await awsAccountService.connect(cand, keep);
      if (mounted.current) setScreen({ kind: 'verified', view: v });
      return true;
    } catch (e) {
      const p = problemOf(e);
      if (!mounted.current) return false;
      if (p.kind === 'old_hives') setScreen({ kind: 'old_hives', cand, problem: p });
      else if (p.kind === 'needs_login' && cand.source === 'ada') {
        if (!quiet) setScreen({ kind: 'ada_wait', cand });   // a retry: keep waiting
      } else {
        setError(p);
        if (cand.source === 'ada') {
          // a role, provider or account the person can correct: the ADA form, filled in
          setAccountId(cand.account_id ?? '');
          if (cand.ada) { setAdaRole(cand.ada.role); setAdaProvider(cand.ada.provider); }
          setScreen({ kind: 'ada' });
        } else if (cand.source === 'login') {
          setScreen({ kind: 'login' });   // never left on the waiting screen
        }
      }
      return false;
    } finally {
      if (!quiet && mounted.current) setBusy(false);
    }
  }, []);

  const base = (source: Candidate['source']): Candidate => ({
    source, region: region.trim(), context: ctx, ...(anchor ? { account_id: anchor } : {}),
  });

  const chooseGroup = (g: Group) => {
    const r = g.rows[0];
    const acct = groupAccount(g);
    if (isAda(r) && r.ada) {
      void connect({ ...base('ada'), account_id: acct ?? undefined, ada: r.ada });
    } else if (r.kind === 'sso') {
      startSsoFor(r);
    } else if (r.kind === 'login') {
      setScreen({ kind: 'login' });
    } else {
      void connect({ ...base('profile'), profile: r.profile, ...(acct ? { account_id: anchor ?? acct } : {}) });
    }
  };

  // ── ADA ───────────────────────────────────────────────────────────────────
  const [adaRole, setAdaRole] = useState(prefill?.ada?.role ?? 'Admin');
  const [adaProvider, setAdaProvider] = useState(prefill?.ada?.provider ?? 'isengard');
  useEffect(() => {
    if (screen.kind !== 'ada_wait') return undefined;
    let stop = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const loop = async () => {
      if (stop) return;
      const done = await connect(screen.cand, undefined, true);
      if (!stop && !done && mounted.current) timer = setTimeout(loop, ADA_RETRY_MS);
    };
    timer = setTimeout(loop, ADA_RETRY_MS);
    return () => { stop = true; if (timer) clearTimeout(timer); };
  }, [screen, connect]);

  // ── AWS SSO (device sign-in in the app) ───────────────────────────────────
  const firstSso = detect?.rows.find((r) => r.kind === 'sso' && r.sso?.start_url)?.sso ?? null;
  const [ssoUrl, setSsoUrl] = useState(prefill?.sso?.start_url ?? '');
  const [ssoRegion, setSsoRegion] = useState(prefill?.sso?.sso_region ?? '');
  const ssoUrlValue = ssoUrl || firstSso?.start_url || '';
  const ssoRegionValue = ssoRegion || firstSso?.sso_region || 'us-east-1';

  const ssoBegin = async (url: string, sregion: string, target?: { accountId: string | null; role: string | null }) => {
    setBusy(true); setError(null);
    try {
      const flow = await awsAccountService.ssoStart(url.trim(), sregion.trim());
      if (!mounted.current) return;
      setScreen({ kind: 'sso_wait', flow, startUrl: url.trim(), ssoRegion: sregion.trim(), target });
      void openExternal(flow.verification_url).catch(() => { /* the link is shown to copy */ });
    } catch (e) {
      if (mounted.current) setError(problemOf(e));
    } finally {
      if (mounted.current) setBusy(false);
    }
  };
  const startSsoFor = (r: DetectRow) => {
    const target = { accountId: r.account_id, role: r.role };
    if (r.sso?.start_url && r.sso.sso_region) void ssoBegin(r.sso.start_url, r.sso.sso_region, target);
    else setScreen({ kind: 'sso', target });
  };

  useEffect(() => {
    if (screen.kind !== 'sso_wait') return undefined;
    let stop = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const { flow, startUrl, ssoRegion: sreg, target } = screen;
    const poll = async () => {
      if (stop) return;
      try {
        const res = await awsAccountService.ssoPoll(flow.flow_id);
        if (stop || !mounted.current) return;
        if (res.status === 'done') {
          setScreen({ kind: 'sso_pick', accounts: res.accounts, startUrl, ssoRegion: sreg, target });
          return;
        }
        timer = setTimeout(poll, Math.max(1, flow.interval) * 1000);
      } catch (e) {
        if (!stop && mounted.current) { setError(problemOf(e)); setScreen({ kind: 'sso', target }); }
      }
    };
    timer = setTimeout(poll, Math.max(1, flow.interval) * 1000);
    return () => { stop = true; if (timer) clearTimeout(timer); };
  }, [screen]);

  // ── AWS login (through the AWS CLI) ───────────────────────────────────────
  const loginBegin = async () => {
    setBusy(true); setError(null);
    try {
      await awsAccountService.loginStart(region.trim());
      if (mounted.current) setScreen({ kind: 'login_wait' });
    } catch (e) {
      if (mounted.current) setError(problemOf(e));
    } finally {
      if (mounted.current) setBusy(false);
    }
  };
  useEffect(() => {
    if (screen.kind !== 'login_wait') return undefined;
    let stop = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const poll = async () => {
      if (stop) return;
      try {
        const st = await awsAccountService.loginStatus();
        if (stop || !mounted.current) return;
        if (st.status === 'done') {
          await connect({ ...base('login'), login: { profile: st.profile ?? '' } });
          return;
        }
        if (st.status === 'failed' || st.status === 'idle') {
          setError({ kind: 'login_failed', message: st.detail ?? t('awsConnect.login.failed') });
          setScreen({ kind: 'login' });
          return;
        }
      } catch (e) {
        if (!stop && mounted.current) { setError(problemOf(e)); setScreen({ kind: 'login' }); }
        return;
      }
      timer = setTimeout(poll, LOGIN_POLL_MS);
    };
    timer = setTimeout(poll, LOGIN_POLL_MS);
    return () => { stop = true; if (timer) clearTimeout(timer); };
    // base() reads the current region and anchor; the poll starts once per sign-in
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [screen, connect]);

  // ── shared bits ───────────────────────────────────────────────────────────
  const go = (s: Screen) => { setError(null); setScreen(s); };
  const leave = (
    <>
      {mode === 'onboarding' && onChatOnly && (
        <Act small icon="chat" onClick={() => go({ kind: 'chat' })} data-testid="connect-chat-only">{t('awsConnect.chatOnly')}</Act>)}
      {mode === 'onboarding' && onLater && (
        <Act small icon="schedule" onClick={onLater} data-testid="connect-later">{t('awsConnect.later')}</Act>)}
      {mode === 'settings' && onCancel && <Act small icon="close" onClick={onCancel}>{t('awsConnect.cancel')}</Act>}
    </>
  );
  const exits = (opts: { back?: boolean; another?: boolean } = {}) => (
    <div className="lk-acts" data-testid="connect-exits">
      {opts.back && <Act small icon="arrow_back" onClick={() => go({ kind: 'pick' })}>{t('awsConnect.back')}</Act>}
      {opts.another && <Act small icon="alt_route" onClick={() => { setShowMethods(true); go({ kind: 'pick' }); }}>{t('awsConnect.another')}</Act>}
      {leave}
    </div>
  );
  const errorBox = error && (
    <div data-testid="connect-error" className="st-said" data-hue="error" role="alert"><Icon n="error" />
      <div>
        <b>{t(`awsConnect.error.${error.kind}`, { defaultValue: t('awsConnect.error.generic'), expected: error.expected, actual: error.actual })}</b>
        {error.message && <p>{error.message}</p>}
      </div>
    </div>
  );
  const regionField = (
    <label>{t('awsConnect.region')}
      <input value={region} onChange={(e) => setRegion(e.target.value)} className="st-field" data-testid="connect-region" aria-invalid={!regionOk} />
      {!regionOk && <span className="st-warn" data-testid="connect-region-hint">{t('awsConnect.regionShape')}</span>}
    </label>
  );
  const title = mode === 'settings' ? t('awsConnect.titleChange') : t('awsConnect.title');

  // ── screens ───────────────────────────────────────────────────────────────
  if (screen.kind === 'verified') {
    return <Verified view={screen.view} mode={mode} onDone={onConnected} onChat={onChatOnly ? () => go({ kind: 'chat' }) : undefined} />;
  }

  if (screen.kind === 'old_hives') {
    const p = screen.problem;
    return (
      <Step testid="connect-old-hives" title={t('awsConnect.oldHives.title', { account: p.account_id })} lead={t('awsConnect.oldHives.lead')}>
        <ul className="st-list">
          {(p.hives ?? []).map((h) => <li key={h.id}><span>{h.name}</span><Tag>{h.status}</Tag></li>)}
        </ul>
        <p>{t(p.can_keep ? 'awsConnect.oldHives.keepMeans' : 'awsConnect.oldHives.cannotKeep')}</p>
        {p.can_keep && (
          <div className="lk-acts">
            <Act main icon="check" disabled={busy} onClick={() => void connect(screen.cand, 'keep')} data-testid="connect-keep-hives">
              {busy ? t('awsConnect.verifying') : t('awsConnect.oldHives.keep')}
            </Act>
          </div>
        )}
        <p>{t('awsConnect.oldHives.deleteFirst')}</p>
        {errorBox}
        {exits({ back: true })}
      </Step>
    );
  }

  if (screen.kind === 'ada') {
    const known = ACCOUNT_RE.test(accountId.trim());
    const ok = known && adaRole.trim() && regionOk;
    return (
      <Step testid="connect-ada" title={t('awsConnect.ada.title')} lead={t('awsConnect.ada.lead')}>
        <div className="st-form st-steps-fields">
          <label data-whole>{t('awsConnect.accountId')}
            <input value={accountId} onChange={(e) => setAccountId(e.target.value)} placeholder="123456789012" className="st-field" data-testid="connect-ada-account" aria-invalid={!known} />
            {!known && <span>{t('awsConnect.accountIdShape')}</span>}
          </label>
          <label>{t('awsConnect.ada.role')}
            <input value={adaRole} onChange={(e) => setAdaRole(e.target.value)} className="st-field" />
          </label>
          <label>{t('awsConnect.ada.provider')}
            <select value={adaProvider} onChange={(e) => setAdaProvider(e.target.value)} className="st-field">
              <option value="isengard">{t('ui.ConnectAccount.providerIsengard')}</option>
              <option value="conduit">{t('ui.ConnectAccount.providerConduit')}</option>
            </select>
          </label>
          {regionField}
        </div>
        {errorBox}
        <div className="lk-acts">
          <Act main icon="login" disabled={!ok || busy} data-testid="connect-ada-go"
            onClick={() => void connect({ ...base('ada'), account_id: accountId.trim(),
              ada: { role: adaRole.trim(), provider: adaProvider } })}>
            {busy ? t('awsConnect.verifying') : t(error ? 'awsConnect.retry' : 'awsConnect.ada.go')}
          </Act>
        </div>
        {exits({ back: true, another: true })}
      </Step>
    );
  }

  if (screen.kind === 'ada_wait') {
    const c = screen.cand;
    // In Settings the SwarmAI terminal exists: one click types the command (no Enter).
    // The wizard runs before it, so there the person opens any terminal on this computer.
    const inApp = mode === 'settings' && isDesktop();
    return (
      <Step testid="connect-ada-wait" title={t('awsConnect.signInTo', { account: c.account_id })} lead={t('ui.ConnectAccount.adaSummary', { role: c.ada?.role, provider: c.ada?.provider })}>
        <Waiting>
          <p><b>{t('awsConnect.ada.midwayTitle')}</b></p>
          <p>{inApp ? t('awsConnect.ada.midwayRunInApp') : t('awsConnect.ada.midwayRun')} <code className="st-code">{MWINIT}</code>{t('awsConnect.ada.midwayThen')}</p>
          <p className="st-quiet">{t('awsConnect.ada.retrying')}</p>
          {inApp && (
            <div className="lk-acts">
              <Act main icon="terminal" data-testid="connect-ada-terminal" onClick={() => { runInTerminal(MWINIT, 'Midway sign-in'); markTerminalRun(); }}>
                {t('credentialBanner.inTerminal')}
              </Act>
            </div>
          )}
        </Waiting>
        {errorBox}
        {exits({ back: true, another: true })}
      </Step>
    );
  }

  if (screen.kind === 'sso') {
    const ok = /^https:\/\//.test(ssoUrlValue.trim()) && REGION_RE.test(ssoRegionValue.trim()) && regionOk;
    return (
      <Step testid="connect-sso" title={t('awsConnect.sso.title')} lead={t('awsConnect.sso.lead')}>
        <div className="st-form st-steps-fields">
          <label data-whole>{t('awsConnect.sso.startUrl')}
            <input value={ssoUrlValue} onChange={(e) => setSsoUrl(e.target.value)} placeholder="https://my-company.awsapps.com/start" className="st-field" data-testid="connect-sso-url" />
            {ssoUrlValue.trim() !== '' && !/^https:\/\//.test(ssoUrlValue.trim()) && <span className="st-warn">{t('awsConnect.sso.urlShape')}</span>}
          </label>
          <label>{t('awsConnect.sso.region')}
            <input value={ssoRegionValue} onChange={(e) => setSsoRegion(e.target.value)} className="st-field" />
          </label>
          {regionField}
        </div>
        {errorBox}
        <div className="lk-acts">
          <Act main out disabled={!ok || busy} data-testid="connect-sso-go" onClick={() => void ssoBegin(ssoUrlValue, ssoRegionValue, screen.target)}>
            {busy ? t('awsConnect.verifying') : t('awsConnect.sso.go')}
          </Act>
        </div>
        {exits({ back: true, another: true })}
      </Step>
    );
  }

  if (screen.kind === 'sso_wait') {
    const f = screen.flow;
    return (
      <Step testid="connect-sso-wait" title={t('awsConnect.sso.confirmTitle')} lead={t('awsConnect.sso.confirmLead', { url: screen.startUrl })}>
        <Waiting>
          <p className="st-user-code" data-testid="connect-sso-code">{f.user_code}</p>
          <p className="st-quiet">{t('awsConnect.sso.noBrowser')} {t('awsConnect.sso.validFor', { minutes: Math.round(f.expires_in / 60) })}</p>
          <div className="lk-acts">
            <Act small out onClick={() => void openExternal(f.verification_url)}>{t('awsConnect.sso.openAgain')}</Act>
            <Act small icon="content_copy" onClick={() => void copyToClipboard(f.verification_url)}>{t('awsConnect.sso.copyLink')}</Act>
          </div>
        </Waiting>
        {exits({ back: true, another: true })}
      </Step>
    );
  }

  if (screen.kind === 'sso_pick') {
    return <SsoPick screen={screen} anchor={anchor} busy={busy} errorBox={errorBox}
      onPick={(acct, role) => void connect({ ...base('sso'), account_id: acct,
        sso: { start_url: screen.startUrl, sso_region: screen.ssoRegion, role } })}
      exits={exits({ back: true, another: true })} />;
  }

  if (screen.kind === 'login' || screen.kind === 'login_wait') {
    const support = detect?.login;
    const unavailable = support && !support.available;
    return (
      <Step testid="connect-login" title={t('awsConnect.login.title')} lead={t('awsConnect.login.lead')}>
        {unavailable && (
          <div className="lk-acts" data-testid="connect-login-cli">
            <span className="st-warn">{t(support?.reason === 'old_cli' ? 'awsConnect.login.oldCli' : 'awsConnect.login.noCli', { version: support?.version ?? '' })}</span>
            <Act small out onClick={() => void openExternal(CLI_INSTALL_URL)}>{t('awsConnect.login.howUpdate')}</Act>
          </div>
        )}
        {screen.kind === 'login_wait' ? <Waiting><p>{t('awsConnect.login.waiting')}</p></Waiting> : (
          <>
            <div className="st-form st-steps-fields">{regionField}</div>
            {errorBox}
            <div className="lk-acts">
              <Act main out disabled={!!unavailable || !regionOk || busy} onClick={() => void loginBegin()} data-testid="connect-login-go">
                {busy ? t('awsConnect.verifying') : t('awsConnect.login.go')}
              </Act>
            </div>
          </>
        )}
        {exits({ back: true, another: true })}
      </Step>
    );
  }

  if (screen.kind === 'more') {
    return <MoreWays rows={detect?.rows ?? []} busy={busy} errorBox={errorBox} regionField={regionField}
      onProfile={(name) => void connect({ ...base('profile'), profile: name })}
      onKeys={async (id, secret) => {
        setBusy(true); setError(null);
        let keysId: string;
        try {
          keysId = (await awsAccountService.storeKeys(id, secret)).keys_id;
        } catch (e) {
          if (mounted.current) { setError(problemOf(e)); setBusy(false); }
          return false;
        }
        setBusy(false);
        return connect({ ...base('keys'), keys_id: keysId });
      }}
      onInstanceRole={() => void connect({ ...base('instance_role') })}
      exits={exits({ back: true })} />;
  }

  if (screen.kind === 'chat') {
    return <ChatOnly region={regionOk ? region.trim() : 'us-east-1'} context={ctx}
      onDone={() => onChatOnly?.()} exits={exits({ back: true })} />;
  }

  // ── ② the pick screen ──────────────────────────────────────────────────────
  const usable = groups.some((g) => selectable(g));
  const methods = ctx === 'internal' ? (['ada', 'sso'] as const) : (['login', 'sso'] as const);
  return (
    <Step testid="connect-pick" title={title} lead={t('awsConnect.lead')}>
      <div className="lk-acts">
        <span className="st-quiet">{ctx === 'internal' ? t('awsConnect.ctxInternal') : t('awsConnect.ctxExternal')}</span>
        <Act small icon="swap_horiz" data-testid="connect-ctx-switch" onClick={() => setContext(ctx === 'internal' ? 'external' : 'internal')}>{t('awsConnect.ctxSwitch')}</Act>
      </div>

      {!detect && !detectFailed && <p role="status" data-testid="connect-detecting">{t('awsConnect.detecting')}</p>}
      {detectFailed && (
        <div className="lk-acts" role="alert" data-testid="connect-detect-failed">
          <span className="st-warn">{t('awsConnect.detectFailed')}</span>
          <Act small icon="refresh" onClick={() => setDetectRun((n) => n + 1)}>{t('awsConnect.retry')}</Act>
        </div>
      )}
      {detect && groups.length === 0 && <p data-testid="connect-nothing-found">{t('awsConnect.nothingFound')}</p>}

      {groups.length > 0 && (
        <div>
          <h3>{t('awsConnect.found')}</h3>
          <ul className="st-choices" data-testid="connect-rows" role="radiogroup" aria-label={t('awsConnect.found')}>
            {groups.map((g) => (
              <DetectedRow key={g.key} group={g} account={groupAccount(g)} status={groupStatus(g)}
                selected={g.key === selectedKey} selectable={selectable(g)}
                notAnchor={!!(anchor && groupAccount(g) && groupAccount(g) !== anchor)}
                onSelect={() => setPicked(g.key)}
                onCheck={(r) => {
                  setRowStatus((s) => ({ ...s, [r.profile]: { status: 'pending' } }));
                  awsAccountService.checkRow(r.profile)
                    .then((res) => setRowStatus((s) => ({ ...s, [r.profile]: res })))
                    .catch(() => setRowStatus((s) => ({ ...s, [r.profile]: { status: 'failed' } })));
                }}
                onLogin={(r) => (r.kind === 'sso' ? startSsoFor(r) : go({ kind: 'login' }))}
                onRetry={(r) => {
                  setRowStatus((s) => ({ ...s, [r.profile]: { status: 'pending' } }));
                  (r.verify === 'auto' ? awsAccountService.verifyRow(r.profile) : awsAccountService.checkRow(r.profile))
                    .then((res) => setRowStatus((s) => ({ ...s, [r.profile]: res })))
                    .catch(() => setRowStatus((s) => ({ ...s, [r.profile]: { status: 'failed' } })));
                }} />
            ))}
          </ul>
        </div>
      )}

      <div className="st-form st-steps-fields">
        <label>{t('awsConnect.accountIdOptional')}
          <input value={accountId} onChange={(e) => setAccountId(e.target.value)} placeholder="123456789012" className="st-field" data-testid="connect-anchor" />
          <span>{groups.length > 0 ? t('awsConnect.anchorHint') : t('awsConnect.accountIdWhere')}</span>
          {anchor === null && accountId.trim() !== '' && <span className="st-warn">{t('awsConnect.accountIdShape')}</span>}
        </label>
        {regionField}
      </div>

      {errorBox}

      {usable && selected && (
        <div className="lk-acts">
          <Act main icon="check" disabled={busy || !regionOk} data-testid="connect-use" onClick={() => chooseGroup(selected)}>
            {busy ? t('awsConnect.verifying')
              : t('awsConnect.useAccount', { account: groupAccount(selected) ?? selected.rows[0].profile })}
          </Act>
          <span className="st-quiet">{t('awsConnect.useHint')}</span>
        </div>
      )}

      {(!usable || showMethods) && (detect || detectFailed) && (
        <div data-testid="connect-methods">
          <h3>{t('awsConnect.how')}</h3>
          <div className="lk-doors">
            {methods.map((m) => (
              <button key={m} type="button" className="lk-door text-left" data-testid={`connect-method-${m}`} onClick={() => go(m === 'sso' ? { kind: 'sso' } : { kind: m })}>
                <span className="lk-door-top"><Icon n="login" /><Chevron /></span>
                <b>{t(`awsConnect.method.${m}.title`)}</b>
                <small>{t(`awsConnect.method.${m}.desc`)}</small>
                {m === 'login' && detect?.login && !detect.login.available && (
                  <small className="st-warn">
                    {t(detect.login.reason === 'old_cli' ? 'awsConnect.login.oldCli' : 'awsConnect.login.noCli', { version: detect.login.version ?? '' })}
                  </small>
                )}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="lk-acts" data-testid="connect-exits">
        {usable && !showMethods && <Act small icon="alt_route" onClick={() => setShowMethods(true)}>{t('awsConnect.otherWays')}</Act>}
        <Act small icon="more_horiz" onClick={() => go({ kind: 'more' })} data-testid="connect-more">{t('awsConnect.more')}</Act>
        {leave}
      </div>
    </Step>
  );
}

// ── one detected account ─────────────────────────────────────────────────────

function DetectedRow({ group, account, status, selected, selectable, notAnchor, onSelect, onCheck, onLogin, onRetry }: {
  group: Group; account: string | null; status: RowStatus['status']; selected: boolean; selectable: boolean;
  notAnchor: boolean; onSelect: () => void; onCheck: (r: DetectRow) => void; onLogin: (r: DetectRow) => void;
  onRetry: (r: DetectRow) => void;
}) {
  const { t } = useTranslation();
  const r = group.rows[0];
  const names = group.rows.map((x) => x.profile || t('awsConnect.adaOwn'));
  const via = isAda(r) ? `ADA · ${r.ada?.provider === 'conduit' ? 'Conduit' : 'Isengard'}`
    : t(`awsConnect.kind.${r.kind}`);
  const where = group.rows.length > 1
    ? t('awsConnect.nProfiles', { n: group.rows.length, names: names.join(', ') })
    : r.kind === 'ada_default' ? t('awsConnect.adaOwn') : t('awsConnect.profileNamed', { name: r.profile });
  const again = status === 'failed' || status === 'timeout';
  return (
    <li role="presentation">
      <Choice selected={selected} selectable={selectable} onSelect={onSelect} account={account ?? ''} testid="connect-row">
        <span className="lk-say">
          <span><span className="st-code">{account ?? '—'}</span> · {r.role ?? via}</span>
          <small>{r.role ? `${via} · ${where}` : where}{notAnchor ? ` · ${t('awsConnect.notAnchor')}` : ''}</small>
        </span>
      </Choice>
      <span className="st-choices-side" data-testid="connect-row-status">
        {status === 'check' ? <Act small icon="play_arrow" onClick={() => onCheck(r)}>{t('awsConnect.check')}</Act>
          : status === 'needs_login' ? <Act small icon="login" onClick={() => onLogin(r)}>{t('awsConnect.signIn')}</Act>
            : <Tag hue={status === 'verified' ? 'good' : status === 'pending' ? 'off' : 'error'}>{t(`awsConnect.status.${status}`)}</Tag>}
        {again && <Act small icon="refresh" onClick={() => onRetry(r)}>{t('awsConnect.checkAgain')}</Act>}
      </span>
    </li>
  );
}

/** One of several accounts, chosen by a click, Space or Enter. */
function Choice({ selected, selectable, onSelect, account, children, testid }: {
  selected: boolean; selectable: boolean; onSelect: () => void; account?: string; children: ReactNode; testid?: string;
}) {
  return (
    <div className="lk-row" role="radio" aria-checked={selected} aria-disabled={!selectable} tabIndex={selectable ? 0 : -1} data-testid={testid} data-account={account}
      onClick={() => { if (selectable) onSelect(); }}
      onKeyDown={(e) => { if (selectable && (e.key === ' ' || e.key === 'Enter')) { e.preventDefault(); onSelect(); } }}>
      <Icon n={selected ? 'radio_button_checked' : 'radio_button_unchecked'} />{children}
    </div>
  );
}

// ── AWS SSO: choose the account and role this sign-in can reach ──────────────

function SsoPick({ screen, anchor, busy, errorBox, onPick, exits }: {
  screen: Extract<Screen, { kind: 'sso_pick' }>; anchor: string | null; busy: boolean;
  errorBox: ReactNode; onPick: (account: string, role: string) => void; exits: ReactNode;
}) {
  const { t } = useTranslation();
  const want = anchor ?? screen.target?.accountId ?? null;
  const visible = want ? screen.accounts.filter((a) => a.account_id === want) : screen.accounts;
  const [acct, setAcct] = useState<string | null>(visible.length === 1 ? visible[0].account_id : null);
  const roles = screen.accounts.find((a) => a.account_id === acct)?.roles ?? [];
  const preferred = screen.target?.role && roles.includes(screen.target.role) ? screen.target.role
    : roles.find((r) => /admin/i.test(r)) ?? roles[0] ?? null;
  const [role, setRole] = useState<string | null>(null);
  const chosenRole = role && roles.includes(role) ? role : preferred;
  return (
    <Step testid="connect-sso-pick" title={t('awsConnect.sso.pickTitle')}>
      {want && visible.length === 0 && <p className="st-warn" data-testid="connect-sso-not-visible">{t('awsConnect.sso.notVisible', { account: want })}</p>}
      <ul className="st-choices" role="radiogroup" aria-label={t('awsConnect.sso.pickTitle')}>
        {(visible.length ? visible : screen.accounts).map((a) => (
          <li key={a.account_id} role="presentation">
            <Choice selected={acct === a.account_id} selectable={visible.includes(a)} onSelect={() => setAcct(a.account_id)}>
              <span className="lk-say"><span><span className="st-code">{a.account_id}</span> {a.name}</span></span>
            </Choice>
          </li>
        ))}
      </ul>
      {acct && roles.length > 1 && (
        <div className="st-form st-steps-fields">
          <label>{t('awsConnect.sso.role')}
            <select value={chosenRole ?? ''} onChange={(e) => setRole(e.target.value)} className="st-field">
              {roles.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </label>
        </div>
      )}
      {errorBox}
      <div className="lk-acts">
        <Act main icon="check" disabled={!acct || !chosenRole || busy} data-testid="connect-sso-use" onClick={() => acct && chosenRole && onPick(acct, chosenRole)}>
          {busy ? t('awsConnect.verifying') : t('awsConnect.useAccount', { account: acct ?? '' })}
        </Act>
      </div>
      {exits}
    </Step>
  );
}

// ── more ways: a profile, access keys, the instance role ─────────────────────

function MoreWays({ rows, busy, errorBox, regionField, onProfile, onKeys, onInstanceRole, exits }: {
  rows: DetectRow[]; busy: boolean; errorBox: ReactNode; regionField: ReactNode;
  onProfile: (name: string) => void; onKeys: (id: string, secret: string) => Promise<boolean>;
  onInstanceRole: () => void; exits: ReactNode;
}) {
  const { t } = useTranslation();
  const profiles = rows.filter((r) => r.profile && (r.kind === 'process' || r.kind === 'assume_role' || r.kind === 'keys'));
  const [way, setWay] = useState<'profile' | 'keys' | 'instance_role'>(profiles.length ? 'profile' : 'keys');
  const [profile, setProfile] = useState(profiles[0]?.profile ?? '');
  const [keyId, setKeyId] = useState('');
  const [secret, setSecret] = useState('');
  return (
    <Step testid="connect-more-ways" title={t('awsConnect.moreTitle')}>
      <div>
        <span className="lk-seg" role="group" aria-label={t('awsConnect.moreTitle')}>
          {(['profile', 'keys', 'instance_role'] as const).map((w) => (
            <button key={w} type="button" aria-pressed={way === w} onClick={() => setWay(w)} data-testid={`connect-way-${w}`}>{t(`awsConnect.way.${w}.title`)}</button>
          ))}
        </span>
      </div>
      <p>{t(`awsConnect.way.${way}.desc`)}</p>
      <div className="st-form st-steps-fields">
        {way === 'profile' && (
          <label data-whole>{t('awsConnect.way.profile.name')}
            <input value={profile} onChange={(e) => setProfile(e.target.value)} list="connect-profiles" className="st-field" data-testid="connect-profile-name" />
            <datalist id="connect-profiles">{profiles.map((p) => <option key={p.profile} value={p.profile} />)}</datalist>
          </label>
        )}
        {way === 'keys' && (
          <>
            <label data-whole>{t('awsConnect.way.keys.id')}
              <input value={keyId} onChange={(e) => setKeyId(e.target.value)} placeholder={t('ui.ConnectAccount.keyIdPlaceholder')} autoComplete="off" className="st-field" data-testid="connect-key-id" />
            </label>
            <label data-whole>{t('awsConnect.way.keys.secret')}
              <input type="password" value={secret} onChange={(e) => setSecret(e.target.value)} autoComplete="off" className="st-field" data-testid="connect-key-secret" />
            </label>
          </>
        )}
        {regionField}
      </div>
      {errorBox}
      <div className="lk-acts">
        <Act main icon="check" data-testid="connect-more-go"
          disabled={busy || (way === 'profile' && !profile.trim()) || (way === 'keys' && (!keyId.trim() || !secret))}
          onClick={async () => {
            if (way === 'profile') onProfile(profile.trim());
            else if (way === 'instance_role') onInstanceRole();
            else {
              const ok = await onKeys(keyId.trim(), secret);
              if (ok) setSecret('');   // never kept in memory after it is stored
            }
          }}>
          {busy ? t('awsConnect.verifying') : t('awsConnect.verifyAndUse')}
        </Act>
      </div>
      {exits}
    </Step>
  );
}

// ── chat only: a Bedrock API key ─────────────────────────────────────────────
// (No Anthropic key since 2026-11-01, design 2026-11-01-settings-account-merge §3: the
// backend still runs one an older install set up.)

function ChatOnly({ region, context, onDone, exits }: {
  region: string; context: 'internal' | 'external'; onDone: () => void; exits: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <Step testid="connect-chat" title={t('awsConnect.chat.title')} lead={t('awsConnect.chat.lead')}>
      <BedrockKeyForm region={region} context={context} onDone={onDone} />
      {exits}
    </Step>
  );
}

/** Paste a Bedrock API key: verified with the not-yet-stored key first, stored (secret
 *  store) and made the chat path only after it worked. Used by the wizard's "chat only"
 *  and Settings, Account and model. */
export function BedrockKeyForm({ region, context, onDone, onBusy, compact = false, children }: {
  region: string; context: 'internal' | 'external'; onDone: () => void; compact?: boolean;
  /** the key is being checked and stored: how it ends is said in the form */
  onBusy?: (yes: boolean) => void;
  /** beside its button */
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  const [key, setKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const run = async () => {
    setBusy(true); setFailed(null); onBusy?.(true);
    const update: Record<string, unknown> = { aws_region: region };
    try {
      const res = await systemService.verifyAuth({ ...update, auth_method: 'bedrock_api_key', aws_bearer_token_bedrock: key.trim() });
      if (!res.success) {
        setFailed(res.fixHint || res.error || t('awsConnect.chat.failed'));
        return;
      }
      await systemService.persistBearerToken(key.trim());
      setKey('');
      await systemService.setAuthMethod('bedrock_api_key', context);
      onDone();
    } catch (e) {
      setFailed(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      onBusy?.(false);
    }
  };
  return (
    <div className="st-form" data-testid="bedrock-key-form">
      <textarea value={key} onChange={(e) => setKey(e.target.value)} rows={compact ? 2 : 3} autoComplete="off"
        placeholder={t('awsConnect.chat.paste')} aria-label={t('awsConnect.chat.paste')} className="st-field" data-testid="connect-chat-key" />
      {failed && <p role="alert" className="st-failed" data-testid="connect-chat-failed">{failed}</p>}
      <div className="lk-acts">
        <Act main icon="check" disabled={!key.trim() || busy} onClick={() => void run()} data-testid="connect-chat-go">
          {busy ? t('awsConnect.verifying') : t('awsConnect.chat.go')}
        </Act>
        {children}
        <span className="st-quiet">{t('awsConnect.chat.stored')}</span>
      </div>
    </div>
  );
}

// ── ④ verified: the account and its capabilities ─────────────────────────────

const CAPS = ['bedrock', 'hive', 'storage', 'voice'] as const;
const CAP_HUE: Record<string, Hue> = { ok: 'good', not_applicable: 'off' };

function Verified({ view, mode, onDone, onChat }: {
  view: AwsAccountView; mode: 'onboarding' | 'settings'; onDone: (v: AwsAccountView) => void; onChat?: () => void;
}) {
  const { t } = useTranslation();
  const [v, setV] = useState(view);
  const [busy, setBusy] = useState(false);
  const [recheckFailed, setRecheckFailed] = useState<string | null>(null);
  const caps = v.capabilities;
  // chat on a key does not use this account's Bedrock: nothing to fix here
  const bedrockOk = caps?.bedrock?.status === 'ok' || caps?.bedrock?.status === 'not_applicable';
  const recheck = async () => {
    setBusy(true); setRecheckFailed(null);
    try { setV(await awsAccountService.check()); } catch (e) {
      setRecheckFailed(problemOf(e).message);   // the old result stays, and says why it did not change
    } finally { setBusy(false); }
  };
  return (
    <Step testid="connect-verified" title={t('awsConnect.verified.title')} lead={<><span className="st-code">{v.account?.account_id}</span> · {v.account?.caller_arn}</>}>
      <dl data-testid="connect-caps">
        {CAPS.map((c) => {
          const cap = caps?.[c];
          const st = cap?.status ?? 'unknown';
          return (
            <Fact key={c} label={t(`settings.awsAccount.cap.${c}`)}>
              <Tag hue={CAP_HUE[st] ?? 'soon'}>{t(`settings.awsAccount.capStatus.${st}`)}</Tag>
              {st !== 'ok' && cap?.detail && <span className="st-quiet">{cap.detail}</span>}
            </Fact>
          );
        })}
      </dl>
      {!bedrockOk && <p data-testid="connect-bedrock-gap">{t('awsConnect.verified.bedrockGap')}</p>}
      {recheckFailed && <p role="alert" className="st-failed" data-testid="connect-recheck-failed">{recheckFailed}</p>}
      <div className="lk-acts">
        <Act main icon="check" onClick={() => onDone(v)} data-testid="connect-continue">
          {mode === 'settings' ? t('awsConnect.verified.done') : bedrockOk ? t('awsConnect.verified.continue') : t('awsConnect.verified.continueAnyway')}
        </Act>
        {!bedrockOk && (
          <Act icon="refresh" disabled={busy} onClick={() => void recheck()}>{busy ? t('awsConnect.verifying') : t('awsConnect.verified.recheck')}</Act>
        )}
        {!bedrockOk && onChat && mode === 'onboarding' && <Act icon="chat" onClick={onChat}>{t('awsConnect.chatOnly')}</Act>}
      </div>
    </Step>
  );
}
