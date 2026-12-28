/**
 * hiveComponents — the Hive parts of Swarm Out's settings (swarm-out/home/SettingsView), drawn
 * from ../look; their own shapes are in ../swarm-out/home/home.css.
 *
 *  - `HiveAccess`        who can sign in to a Hive: each person has their own browser key, shown
 *                        once (`AccessGrantDialog`), revocable one by one; no shared password is
 *                        shown
 *  - `HiveRotateKey`     a new key for this app's own connection to a Hive
 *  - `AccountCard`       another AWS account that still holds Hives, as a setting
 *  - `AddAccountDialog`, `DeployHiveDialog`  the older mode, without the one SwarmAI account
 *  - `hiveUrl`, `retryPrompt`, `friendlyError`
 *
 * A dialog is `fixed inset-0`: per the CSS spec a `transform` on an ancestor makes that the
 * containing block, so inside a transformed panel it centers over the panel, else over the window.
 */
import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
// the app's i18next instance (initialised in src/i18n, imported by main.tsx)
import i18n from 'i18next';
import { hiveService, HiveAccount, HiveInstance, VerifyResult, type HiveAccess as HiveAccessEntry, type HiveAccessGrant } from '../../services/hive';
import { copyToClipboard } from '../../utils/clipboard';
import { isApiError } from '../../services/api';
import { useDialogLayer } from '../../hooks/useLayer';
import { Act, Setting } from '../look';
import { ScrollIn } from '../swarm-out/home/settings/parts';
import { machineNameWithRaw } from '../swarm-out/where';

/** Extract the most useful message from an API error. */
export function friendlyError(e: unknown): string {
  if (isApiError(e)) {
    // Prefer .detail (backend's actual message), fall back to .message
    return e.detail || e.message;
  }
  return e instanceof Error ? e.message : String(e);
}

const INSTANCE_SIZES = [
  { id: 'm7g.large', labelKey: 'ui.hiveComponents.sizeLarge', cost: '~$60/mo' },
  { id: 'm7g.xlarge', labelKey: 'ui.hiveComponents.sizeXlarge', cost: '~$119/mo' },
  { id: 'm7g.2xlarge', labelKey: 'ui.hiveComponents.size2xlarge', cost: '~$238/mo' },
];

/** What Retry will do, asked before it runs: clean up a failed deploy and build again. It is
 *  offered only for a Hive without an instance (one that has an instance holds the person's
 *  data, and is started instead). */
export function retryPrompt(inst: HiveInstance): string {
  return i18n.t('ui.hiveComponents.retryCleans', { name: machineNameWithRaw({ name: inst.name, alias: inst.alias }) });
}

// ── Who can sign in (Hive access) ─────────────────────────────────

/** The address a person opens to reach a Hive in a browser, or '' when it has none yet. */
export function hiveUrl(inst: HiveInstance): string {
  return inst.cloudfrontDomain ? `https://${inst.cloudfrontDomain}` : inst.ec2PublicIp ? `http://${inst.ec2PublicIp}` : '';
}

/** The frame of a dialog here. pt-11 and max-h-full keep it below the macOS title bar (top 28px,
 *  TitleBarStyle::Overlay), its height capped at the scrim's own box (same as common/Modal). */
function Frame({ frameRef, id, title, onScrim, testid, children, foot }: {
  frameRef: RefObject<HTMLDivElement | null>; id: string; title: ReactNode;
  /** a click outside; absent: it does nothing */
  onScrim?: () => void; testid?: string; children: ReactNode; foot: ReactNode;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center px-4 pb-4 pt-11 bg-[var(--color-scrim-strong)]" onClick={onScrim} data-testid={testid && `${testid}-scrim`}>
      <div ref={frameRef} role="dialog" aria-modal="true" aria-labelledby={id} tabIndex={-1} className="sh-dialog" onClick={(e) => e.stopPropagation()} data-testid={testid}>
        <h3 id={id}>{title}</h3>
        {children}
        <div className="lk-acts">{foot}</div>
      </div>
    </div>
  );
}

/** The one-time result of adding a person: a dialog over everything, so the only password
 *  ever on screen is never lost inside a list. Only Done or Escape discards it: a click
 *  outside (or a text selection released outside) does not, and focus starts on the dialog
 *  itself, not on Done, so a repeated Enter from the name field cannot discard it either. */
function AccessGrantDialog({ grant, url, onClose }: { grant: HiveAccessGrant; url: string; onClose: () => void }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  useDialogLayer(true, dialogRef, onClose);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  const address = grant.url || url;
  const copyAll = async () => {
    if (await copyToClipboard(t('ui.hiveComponents.accessShareText', { url: address, user: grant.user, password: grant.password }))) {
      setCopied(true);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 2000);
    }
  };
  return createPortal(
    <Frame frameRef={dialogRef} id="hive-access-grant-title" testid="hive-access-grant" title={t('ui.hiveComponents.accessGrantTitle', { name: grant.user })}
      foot={<>
        <Act main icon={copied ? 'check' : 'content_copy'} onClick={() => void copyAll()} data-testid="hive-access-copy-all">{copied ? t('common.copy.copied') : t('ui.hiveComponents.accessCopyAll')}</Act>
        <Act onClick={onClose} data-testid="hive-access-done">{t('ui.hiveComponents.accessDone')}</Act>
      </>}>
      <p>{t('ui.hiveComponents.accessGrantLead', { name: grant.user })}</p>
      <dl className="sh-grant">
        <dt>{t('ui.hiveComponents.accessUrl')}</dt><dd>{address}</dd>
        <dt>{t('ui.hiveComponents.accessUser')}</dt><dd>{grant.user}</dd>
        <dt>{t('ui.hiveComponents.accessPassword')}</dt><dd data-testid="hive-access-password">{grant.password}</dd>
      </dl>
      <p data-tone="soon">{t('ui.hiveComponents.accessShownOnce')}</p>
    </Frame>,
    document.body,
  );
}

/** Rotate the Host's own machine key: rare (only when it may have leaked), so it asks once.
 *  Everyone's browser keys keep working. */
export function HiveRotateKey({ instance: inst }: { instance: HiveInstance }) {
  const { t } = useTranslation();
  const [state, setState] = useState<'idle' | 'confirm' | 'busy' | 'done'>('idle');
  const [error, setError] = useState<string | null>(null);
  const go = async () => {
    setState('busy'); setError(null);
    try { await hiveService.rotateHostKey(inst.id); setState('done'); }
    catch (e) { setError(friendlyError(e)); setState('confirm'); }
  };
  return (
    <>
      {state === 'confirm' || state === 'busy' ? (
        <ScrollIn testId="hive-access-rotate-confirm" text={t('ui.hiveComponents.rotateHostKeyNote')} onCancel={() => { if (state !== 'busy') setState('idle'); }}>
          <Act small main icon="vpn_key" onClick={() => void go()} disabled={state === 'busy'} data-testid="hive-access-rotate-go">{t('ui.hiveComponents.rotateHostKeyGo')}</Act>
          <Act small onClick={() => setState('idle')} disabled={state === 'busy'}>{t('common.button.cancel')}</Act>
        </ScrollIn>
      ) : (
        <>
          <Act small icon="vpn_key" onClick={() => { setState('confirm'); setError(null); }} data-testid="hive-access-rotate">{t('ui.hiveComponents.rotateHostKeyGo')}</Act>
          <span className="sh-beside" role="status">{t(state === 'done' ? 'ui.hiveComponents.rotateHostKeyDone' : 'ui.hiveComponents.rotateHostKeyWhen')}</span>
        </>
      )}
      {error && <span className="sh-line" data-tone="error" role="alert" data-testid="hive-access-rotate-error">{error}</span>}
    </>
  );
}

/** The person's decisions about who can sign in to one Hive: give someone access (each
 *  person their own browser key, its password shown ONCE, in a dialog), and take it away.
 *  The old shared password, while it still works, is the one line that asks for action.
 *  No stored password is ever shown here: the only password on screen is the one just
 *  created, and Done (or leaving) discards it. */
export function HiveAccess({ instance: inst }: { instance: HiveInstance }) {
  const { t } = useTranslation();
  const running = inst.status === 'running';
  const [accesses, setAccesses] = useState<HiveAccessEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState('');
  const [grant, setGrant] = useState<HiveAccessGrant | null>(null);
  const [revoking, setRevoking] = useState<string | null>(null);
  // the list itself could not be read (not an action that failed): it says so, with Retry
  const [listFailed, setListFailed] = useState(false);
  // a field that closes, or a person who is gone, leaves the focus on "Add a person"
  const root = useRef<HTMLDivElement>(null);
  const [back, setBack] = useState(false);
  useEffect(() => {
    if (!back || busy) return;   // the button is disabled while something is in flight
    if (!document.activeElement || document.activeElement === document.body) root.current?.querySelector<HTMLElement>('[data-testid="hive-access-add"]')?.focus({ preventScroll: true });
    setBack(false);
  }, [back, busy]);

  const reload = async () => {
    try { setAccesses(await hiveService.listAccess(inst.id)); setListFailed(false); }
    catch (e) { setError(friendlyError(e)); setListFailed(true); }
  };

  useEffect(() => {
    if (!running) return;
    let alive = true;
    setAccesses(null);
    hiveService.listAccess(inst.id)
      .then((rows) => { if (alive) { setAccesses(rows); setListFailed(false); } })
      .catch((e) => { if (alive) { setError(friendlyError(e)); setListFailed(true); } });
    return () => { alive = false; };
  }, [inst.id, running]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try { await action(); }
    catch (e) { setError(friendlyError(e)); }
    finally { setBusy(false); }
  };

  const submitAdd = () => {
    const n = name.trim();
    if (!/^[a-z0-9-]{1,32}$/.test(n)) { setError(t('ui.hiveComponents.accessNameInvalid')); return; }
    void run(async () => {
      const g = await hiveService.addAccess(inst.id, n);
      setGrant(g);
      setAdding(false);
      setName('');
      await reload();
    });
  };

  const created = (iso: string | null) => {
    if (!iso) return '';
    const d = new Date(iso);
    return Number.isNaN(d.getTime())
      ? ''
      : d.toLocaleDateString(i18n.language || undefined, { year: 'numeric', month: 'short', day: 'numeric' });
  };

  if (!running) return <div className="sh-access" data-testid="hive-access">{t('ui.hiveComponents.accessWhenRunning')}</div>;

  const legacy = (accesses ?? []).filter((a) => a.legacy);
  const people = (accesses ?? []).filter((a) => !a.legacy);
  const leave = () => { setAdding(false); setName(''); setBack(true); };
  const row = (a: HiveAccessEntry) => {
    const label = a.legacy ? t('ui.hiveComponents.accessLegacy') : a.label || a.user;
    const more = a.legacy ? t('ui.hiveComponents.accessLegacyHint') : created(a.createdAt) && t('ui.hiveComponents.accessAdded', { date: created(a.createdAt) });
    return (
      <li key={a.user} data-tone={a.legacy ? 'soon' : undefined} data-testid={`hive-access-row-${a.user}`}>
        {revoking === a.user ? (
          // the question takes the focus and is no button: a second click or a held key answers nothing
          <ScrollIn testId="hive-access-revoke-confirm" text={t('ui.hiveComponents.accessRevokeConfirm', { name: label })} onCancel={() => { if (!busy) setRevoking(null); }}>
            <Act small danger icon="person_remove" disabled={busy} data-testid="hive-access-revoke-go"
              onClick={() => void run(async () => { await hiveService.revokeAccess(inst.id, a.user); await reload(); setRevoking(null); setBack(true); })}>{t('ui.hiveComponents.accessRevoke')}</Act>
            <Act small onClick={() => setRevoking(null)} disabled={busy}>{t('common.button.cancel')}</Act>
          </ScrollIn>
        ) : (
          <>
            <span><b>{label}</b>{more && <> · {more}</>}</span>
            <Act small danger icon="person_remove" onClick={() => setRevoking(a.user)} disabled={busy} data-testid={`hive-access-revoke-${a.user}`}>
              {t(a.legacy ? 'ui.hiveComponents.accessLegacyRevoke' : 'ui.hiveComponents.accessRevoke')}</Act>
          </>
        )}
      </li>
    );
  };

  return (
    <div ref={root} className="sh-access" data-testid="hive-access">
      {accesses === null ? (
        listFailed ? (
          <p data-testid="hive-access-unreadable">{t('ui.hiveComponents.accessUnreadable')}{' '}
            <Act small icon="refresh" onClick={() => { setListFailed(false); setError(null); void reload(); }} data-testid="hive-access-retry">{t('common.button.retry')}</Act></p>
        ) : <p>{t('ui.hiveComponents.accessReading')}</p>
      ) : (
        <ul data-testid="hive-access-list">
          {/* the old shared password: the one thing here that asks for action */}
          {legacy.map(row)}
          {people.length === 0 && legacy.length === 0 && <li data-testid="hive-access-empty"><span>{t('ui.hiveComponents.accessNone')}</span></li>}
          {people.map(row)}
        </ul>
      )}

      {adding ? (
        <div>
          <div className="lk-acts">
            <input autoFocus value={name} onChange={(e) => setName(e.target.value.toLowerCase())} maxLength={32} className="sh-input"
              onKeyDown={(e) => { if (e.key === 'Enter') submitAdd(); if (e.key === 'Escape') leave(); }}
              placeholder={t('ui.hiveComponents.accessNamePlaceholder')} aria-label={t('ui.hiveComponents.accessNamePlaceholder')} data-testid="hive-access-name" />
            <Act small main icon="person_add" onClick={submitAdd} disabled={busy || !name.trim()} data-testid="hive-access-create">{t(busy ? 'common.button.creating' : 'ui.hiveComponents.accessCreate')}</Act>
            <Act small onClick={() => { setError(null); leave(); }} disabled={busy}>{t('common.button.cancel')}</Act>
          </div>
          <p>{t('ui.hiveComponents.accessNameHint')}</p>
        </div>
      ) : (
        <div><Act small icon="person_add" onClick={() => { setAdding(true); setError(null); }} disabled={busy || accesses === null} data-testid="hive-access-add">{t('ui.hiveComponents.accessAdd')}</Act></div>
      )}

      {error && (
        <p className="sh-asked" data-tone="error" role="alert" data-testid="hive-access-error"><span>{error}</span>
          <Act small icon="close" onClick={() => setError(null)} aria-label={t('swarmOut.setup.dismiss')} /></p>
      )}

      {grant && <AccessGrantDialog grant={grant} url={hiveUrl(inst)} onClose={() => { setGrant(null); setBack(true); }} />}
    </div>
  );
}

// ── Account Card ───────────────────────────────────────────────────

export function AccountCard({ account: acc, onDelete }: { account: HiveAccount; onDelete: () => void }) {
  const { t } = useTranslation();
  const [verifying, setVerifying] = useState(false);
  const [verifyResult, setVerifyResult] = useState<VerifyResult | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleVerify = async () => {
    setVerifying(true);
    setVerifyResult(null);
    try {
      const result = await hiveService.verifyAccount(acc.id);
      setVerifyResult(result);
    } catch (e) {
      setVerifyResult({ success: false, accountId: acc.accountId, checks: {}, error: String(e) });
    } finally {
      setVerifying(false);
    }
  };

  const handleDelete = async () => {
    if (!confirm(t('ui.hiveComponents.confirmDeleteAccount'))) return;
    setDeleting(true);
    setError(null);
    try {
      await hiveService.deleteAccount(acc.id);
      onDelete();
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setDeleting(false);
    }
  };

  const detail = acc.role === 'swarmai' ? t('ui.hiveComponents.roleSwarmai') : acc.role === 'disconnected' ? t('ui.hiveComponents.roleDisconnected')
    : acc.role === 'other' ? t('ui.hiveComponents.roleOther', { count: acc.hiveCount }) : `${acc.authMethod} · ${acc.defaultRegion}`;
  const merged = (verifyResult?.checks?.sts as { merged?: boolean } | undefined)?.merged;
  return (
    <Setting name={<><span className="sh-mono">{acc.accountId}</span>{acc.label && acc.label !== acc.accountId && ` (${acc.label})`}</>}
      note={<span data-testid="hive-account-detail">{detail}{acc.verifiedAt && ` · ${t('ui.hiveComponents.verified')}`}</span>}
      below={<>
        {verifyResult && <span className="sh-line" role="status" data-tone={verifyResult.success ? 'good' : 'error'}>
          {verifyResult.success ? t(merged ? 'ui.hiveComponents.merged' : 'ui.hiveComponents.allPassed') : verifyResult.error || t('ui.hiveComponents.failed')}</span>}
        {error && <span className="sh-asked" role="alert" data-tone="error"><span>{error}</span>
          <Act small icon="close" onClick={() => setError(null)} aria-label={t('swarmOut.setup.dismiss')} /></span>}
      </>}>
      <Act small icon="fact_check" onClick={() => void handleVerify()} disabled={verifying}>{t(verifying ? 'ui.hiveComponents.verifying' : 'ui.hiveComponents.verify')}</Act>
      {acc.role !== 'swarmai' && acc.role !== 'disconnected' && (
        <Act small danger icon="delete" onClick={() => void handleDelete()} disabled={deleting} aria-label={t('ui.hiveComponents.deleteAccount')} title={t('ui.hiveComponents.deleteAccount')} />
      )}
    </Setting>
  );
}

// ── Add Account Dialog ─────────────────────────────────────────────

export function AddAccountDialog({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation();
  const [accountId, setAccountId] = useState('');
  const [label, setLabel] = useState('');
  const [region, setRegion] = useState('us-east-1');
  const [authMethod, setAuthMethod] = useState<'access_keys' | 'sso'>('access_keys');
  const [accessKeyId, setAccessKeyId] = useState('');
  const [secretKey, setSecretKey] = useState('');
  const [ssoProfile, setSsoProfile] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  // A dialog layer: Escape closes it (not the Hive overlay behind it), except while
  // saving; focus moves to the first field and back on close.
  const dialogRef = useRef<HTMLDivElement>(null);
  useDialogLayer(true, dialogRef, () => { if (!saving) onClose(); }, { first: true });

  const handleSave = async () => {
    if (!accountId.match(/^\d{12}$/)) { setError(t('ui.hiveComponents.accountIdInvalid')); return; }
    setSaving(true);
    setError('');
    try {
      const authConfig: Record<string, string> = authMethod === 'access_keys'
        ? { access_key_id: accessKeyId, secret_access_key: secretKey }
        : { profile: ssoProfile };
      await hiveService.createAccount({ accountId, label, authMethod, authConfig, defaultRegion: region });
      onSaved();
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setSecretKey('');
      setAccessKeyId('');
      setSaving(false);
    }
  };

  return (
    <Frame frameRef={dialogRef} id="hive-add-account-title" title={t('ui.hiveComponents.addAccountTitle')} onScrim={saving ? undefined : onClose}
      foot={<>
        <Act main icon="add" onClick={() => void handleSave()} disabled={saving || !accountId}>{saving ? t('common.button.saving') : t('ui.hiveComponents.addAccount')}</Act>
        <Act onClick={onClose} disabled={saving}>{t('common.button.cancel')}</Act>
      </>}>
      <label><span>{t('ui.hiveComponents.accountId')}</span>
        <input className="sh-input" value={accountId} onChange={(e) => setAccountId(e.target.value)} placeholder={t('ui.hiveComponents.accountIdPlaceholder')} /></label>
      <label><span>{t('ui.hiveComponents.labelOptional')}</span>
        <input className="sh-input" value={label} onChange={(e) => setLabel(e.target.value)} placeholder={t('ui.hiveComponents.labelPlaceholder')} /></label>
      <div className="lk-seg" role="group" aria-label={t('ui.hiveComponents.signInWith')}>
        {(['access_keys', 'sso'] as const).map((m) => (
          <button key={m} type="button" aria-pressed={authMethod === m} onClick={() => setAuthMethod(m)}>{t(m === 'access_keys' ? 'ui.hiveComponents.accessKeys' : 'ui.hiveComponents.ssoProfile')}</button>
        ))}
      </div>
      {authMethod === 'access_keys' && (
        <>
          <input className="sh-input" value={accessKeyId} onChange={(e) => setAccessKeyId(e.target.value)} placeholder={t('ui.hiveComponents.accessKeyId')} aria-label={t('ui.hiveComponents.accessKeyId')} />
          <input className="sh-input" type="password" value={secretKey} onChange={(e) => setSecretKey(e.target.value)} placeholder={t('ui.hiveComponents.secretKey')} aria-label={t('ui.hiveComponents.secretKey')} />
        </>
      )}
      {authMethod === 'sso' && (
        <input className="sh-input" value={ssoProfile} onChange={(e) => setSsoProfile(e.target.value)} placeholder={t('ui.hiveComponents.ssoProfileName')} aria-label={t('ui.hiveComponents.ssoProfileName')} />
      )}
      <label><span>{t('ui.hiveComponents.region')}</span>
        <select className="sh-input" value={region} onChange={(e) => setRegion(e.target.value)}>
          <option value="us-east-1">{t('ui.hiveComponents.regionUsEast1')}</option>
          <option value="us-west-2">{t('ui.hiveComponents.regionUsWest2')}</option>
          <option value="eu-west-1">{t('ui.hiveComponents.regionEuWest1')}</option>
          <option value="ap-northeast-1">{t('ui.hiveComponents.regionApNortheast1')}</option>
        </select></label>
      {error && <p data-tone="error" role="alert">{error}</p>}
    </Frame>
  );
}

// ── Deploy Hive Dialog ─────────────────────────────────────────────

export function DeployHiveDialog({ accounts, onClose, onDeployed }: { accounts: HiveAccount[]; onClose: () => void; onDeployed: () => void }) {
  const { t } = useTranslation();
  const [name, setName] = useState('');
  const [ownerName, setOwnerName] = useState('');
  const [accountRef, setAccountRef] = useState(accounts[0]?.id ?? '');
  const [instanceType, setInstanceType] = useState('m7g.xlarge');
  const [deploying, setDeploying] = useState(false);
  const [error, setError] = useState('');

  // A dialog layer, like AddAccountDialog: Escape closes it except while deploying.
  const dialogRef = useRef<HTMLDivElement>(null);
  useDialogLayer(true, dialogRef, () => { if (!deploying) onClose(); }, { first: true });

  const handleDeploy = async () => {
    if (!name.match(/^[a-z][a-z0-9]([a-z0-9-]{0,60}[a-z0-9])?$/)) {
      setError(t('ui.hiveComponents.nameInvalid'));
      return;
    }
    setDeploying(true);
    setError('');
    try {
      const selectedAccount = accounts.find(a => a.id === accountRef);
      await hiveService.createInstance({
        name,
        accountRef,
        region: selectedAccount?.defaultRegion ?? 'us-east-1',
        instanceType,
        ownerName: ownerName || undefined,
        hiveType: ownerName ? 'shared' : 'my',
      });
      onDeployed();
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setDeploying(false);
    }
  };

  return (
    <Frame frameRef={dialogRef} id="hive-deploy-title" title={t('ui.hiveComponents.deployNew')} onScrim={deploying ? undefined : onClose}
      foot={<>
        <Act main icon="add" onClick={() => void handleDeploy()} disabled={deploying || !name || !accountRef}>{t(deploying ? 'ui.hiveComponents.deploying' : 'ui.hiveComponents.deploy')}</Act>
        <Act onClick={onClose} disabled={deploying}>{t('common.button.cancel')}</Act>
      </>}>
      <label><span>{t('ui.hiveComponents.hiveName')}</span>
        <input className="sh-input" value={name} onChange={(e) => setName(e.target.value.toLowerCase())} placeholder={t('ui.hiveComponents.hiveNamePlaceholder')} /></label>
      <label><span>{t('ui.hiveComponents.ownerOptional')}</span>
        <input className="sh-input" value={ownerName} onChange={(e) => setOwnerName(e.target.value)} placeholder={t('ui.hiveComponents.ownerPlaceholder')} /></label>
      {accounts.length === 1 && accounts[0].role === 'swarmai' ? (
        <p data-testid="hive-deploy-account">{t('ui.hiveComponents.awsAccount')} <span className="sh-mono">{accounts[0].accountId}</span> {t('ui.hiveComponents.swarmaiAccount')}</p>
      ) : (
        <label><span>{t('ui.hiveComponents.awsAccount')}</span>
          <select className="sh-input" value={accountRef} onChange={(e) => setAccountRef(e.target.value)}>
            {accounts.map((a) => <option key={a.id} value={a.id}>{a.accountId} {a.label ? `(${a.label})` : ''}</option>)}
          </select></label>
      )}
      <label><span>{t('ui.hiveComponents.instanceSize')}</span>
        <select className="sh-input" value={instanceType} onChange={(e) => setInstanceType(e.target.value)}>
          {INSTANCE_SIZES.map((x) => <option key={x.id} value={x.id}>{t(x.labelKey)} · {x.cost}</option>)}
        </select></label>
      {error && <p data-tone="error" role="alert">{error}</p>}
    </Frame>
  );
}
