/**
 * Shared auth configuration panel.
 *
 * Used where there is no Swarm AWS account wizard: a Hive's onboarding (mode="onboarding") and
 * a Hive's web Settings, Account and model (mode="settings"). Handles auth method selection,
 * credential status, and verify connection, with the look's controls (../look). Chat always runs on Bedrock: Anthropic-direct
 * keys are no longer supported (design 2026-11-01-settings-account-merge §3).
 */
import { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { systemService, VerifyAuthResponse, AuthHintResponse } from '../../services/system';
import { settingsService } from '../../services/settings';
import { AWS_REGION_OPTIONS } from '../awsAccount/regions';
import { Act, Fact, Icon, Tag } from '../look';
import { Pick, Seg } from './kit';
import './settings.css';

type AuthMethod = 'sso' | 'ada' | 'bedrock_api_key';

interface AuthConfigPanelProps {
  mode: 'onboarding' | 'settings';
  /** the main region, from a page that shows and changes it itself; else it is read here */
  region?: string;
  onVerifySuccess?: () => void;
  onVerifyFail?: () => void;
}


export default function AuthConfigPanel({ mode, region: mainRegion, onVerifySuccess, onVerifyFail }: AuthConfigPanelProps) {
  const { t } = useTranslation();
  const [method, setMethod] = useState<AuthMethod>('sso');
  const [region, setRegion] = useState(mainRegion ?? 'us-east-1');
  const [accountId, setAccountId] = useState('');
  const [adaAccount, setAdaAccount] = useState('');
  const [adaRole, setAdaRole] = useState('');
  const [bearerToken, setBearerToken] = useState('');
  const [verifyState, setVerifyState] = useState<'idle' | 'verifying' | 'success' | 'error'>('idle');
  const [verifyResult, setVerifyResult] = useState<VerifyAuthResponse | null>(null);
  const [authHint, setAuthHint] = useState<AuthHintResponse | null>(null);
  // Deployment context drives which methods show. Detected by the backend
  // (internal iff ~/.ada|~/.midway), overridable by the user via a one-click
  // toggle (an internal employee on a fresh machine, or vice versa).
  const [context, setContext] = useState<'internal' | 'external'>('external');
  const [contextOverridden, setContextOverridden] = useState(false);

  // Auto-detect best auth method and load real credential details
  useEffect(() => {
    systemService.getAuthHint()
      .then((hint) => {
        setAuthHint(hint);
        // Adopt detected context unless the user already toggled it.
        if (!contextOverridden && hint.deploymentContext) {
          setContext(hint.deploymentContext);
        }
        // Map backend suggestion to UI method (iam_role → sso for Hive)
        const methodMap: Record<string, AuthMethod> = {
          'ada': 'ada', 'sso': 'sso', 'iam_role': 'sso',
          'bedrock_api_key': 'bedrock_api_key',
        };
        setMethod(methodMap[hint.suggestedMethod] || 'sso');
        // Pre-fill from probed credentials — IAM details take priority (Hive),
        // then Ada details (Amazon internal), so the user sees real values on load
        if (hint.iamDetails) {
          if (hint.iamDetails.accountId) setAccountId(hint.iamDetails.accountId);
          if (hint.iamDetails.region && !mainRegion) setRegion(hint.iamDetails.region);
        } else if (hint.adaDetails) {
          if (hint.adaDetails.accountId) {
            setAccountId(hint.adaDetails.accountId);
            setAdaAccount(hint.adaDetails.accountId);
          }
          if (hint.adaDetails.roleName) setAdaRole(hint.adaDetails.roleName);
        }
      })
      .catch(() => { /* default sso is fine */ });
  }, []);

  // changed on the page: verifying writes the region back, so it must be the one there now, and
  // what was verified in another one is no longer said
  useEffect(() => {
    if (!mainRegion || mainRegion === region) return;
    setRegion(mainRegion);
    setVerifyState('idle');
    setVerifyResult(null);
  }, [mainRegion]);

  // Load current config from settings (region)
  useEffect(() => {
    if (mainRegion) return;
    settingsService.getAPIConfiguration()
      .then((config) => {
        if (config.awsRegion) setRegion(config.awsRegion);
      })
      .catch(() => {});
  }, []);

  const handleVerify = async () => {
    setVerifyState('verifying');
    setVerifyResult(null);

    try {
      // Verify FIRST with the attempted (not-yet-persisted) config, and persist
      // ONLY after a successful verify. A failed verify must leave config
      // untouched (otherwise a wrong region/method silently persists).
      const verifyConfig: Record<string, unknown> = {
        aws_region: region,
        // Always send the selected method so the backend's method-aware
        // verify-error remediation resolves the REAL method (not None →
        // generic fallback that loses the `aws sso login` hint). F1b.
        auth_method: method,
      };
      // For Bedrock API Key, also pass the bearer token so the backend
      // temp-injects AWS_BEARER_TOKEN_BEDROCK to verify a not-yet-persisted token.
      if (method === 'bedrock_api_key' && bearerToken.trim()) {
        verifyConfig.aws_bearer_token_bedrock = bearerToken.trim();
      }

      const result = await systemService.verifyAuth(verifyConfig);
      setVerifyResult(result);
      setVerifyState(result.success ? 'success' : 'error');

      if (result.success) {
        // Persist the token via the dedicated secret endpoint (NOT settings —
        // secrets are stripped there). Then persist the region, and the method through
        // its own checked route (it re-derives the SwarmAI account).
        if (method === 'bedrock_api_key' && bearerToken.trim()) {
          await systemService.persistBearerToken(bearerToken.trim());
          setBearerToken('');  // don't keep the secret in component memory after persist
        }
        // Only the region goes through PUT /settings; the method and context have their
        // own checked writer (POST /system/auth-method).
        await settingsService.updateAPIConfiguration({ aws_region: region });
        await systemService.setAuthMethod(method, context);
        if (onVerifySuccess) onVerifySuccess();
      } else if (onVerifyFail) {
        onVerifyFail();
      }
    } catch (e) {
      setVerifyResult({
        success: false,
        error: String(e),
        errorType: 'unknown',
        fixHint: t('ui.AuthConfigPanel.networkHint'),
      });
      setVerifyState('error');
      if (onVerifyFail) onVerifyFail();
    }
  };

  // The methods are filtered by deployment context:
  //   internal → [ADA, SSO, Bedrock Key]  (Amazon employees: ADA or corporate SSO)
  //   external → [SSO, Bedrock Key]       (others: personal-AWS SSO)
  // SSO is shared by both (same `aws sso login` → Bedrock, identity-agnostic).
  // Bedrock API Key is shown in BOTH — a bearer token is account-agnostic and is
  // the fastest path to Bedrock for internal AND external users alike.
  const bedrockKey = { id: 'bedrock_api_key' as AuthMethod, label: t('ui.AuthConfigPanel.methodBedrockKey'), desc: t('ui.AuthConfigPanel.methodBedrockKeyDesc') };
  const methods: { id: AuthMethod; label: string; desc: string }[] =
    context === 'internal'
      ? [
          { id: 'ada', label: t('ui.AuthConfigPanel.methodAda'), desc: t('ui.AuthConfigPanel.methodAdaDesc') },
          { id: 'sso', label: t('ui.AuthConfigPanel.methodSso'), desc: t('ui.AuthConfigPanel.methodSsoDesc') },
          bedrockKey,
        ]
      : [
          { id: 'sso', label: t('ui.AuthConfigPanel.methodSso'), desc: t('ui.AuthConfigPanel.methodSsoDesc') },
          bedrockKey,
        ];

  // If the current method isn't valid for this context, snap to the first one.
  useEffect(() => {
    if (!methods.some(m => m.id === method)) {
      setMethod(methods[0].id);
      setVerifyState('idle');
      setVerifyResult(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [context]);

  const toggleContext = () => {
    setContextOverridden(true);
    setContext(c => (c === 'internal' ? 'external' : 'internal'));
    setVerifyState('idle');
    setVerifyResult(null);
  };

  // Hive mode: single fixed auth method, no choices
  const isHiveIam = authHint?.runMode === 'hive' && authHint?.suggestedMethod === 'iam_role';
  const iam = authHint?.iamDetails;

  const choose = (id: AuthMethod) => { setMethod(id); setVerifyState('idle'); setVerifyResult(null); };
  const code = (text: string) => <span className="st-code">{text}</span>;

  // Shared verify button + result: used by both the Hive and the desktop layout
  const verifySection = (
    <>
      <div className="lk-acts">
        <Act main icon={verifyState === 'verifying' ? 'progress_activity' : 'verified'} aria-busy={verifyState === 'verifying'} disabled={verifyState === 'verifying'} onClick={() => { void handleVerify(); }}>
          {verifyState === 'verifying' ? t('ui.AuthConfigPanel.verifying') : t('ui.AuthConfigPanel.verify')}
        </Act>
        {mode === 'onboarding' && verifyState !== 'success' && <span>{t('ui.AuthConfigPanel.mustVerify')}</span>}
      </div>
      <div role="status" className="st-live">
        {verifyState === 'success' && verifyResult && (
          <div className="st-said" data-hue="good"><Icon n="check_circle" />
            <div><b>{t('ui.AuthConfigPanel.responded', { model: verifyResult.model, ms: verifyResult.latencyMs })}</b></div>
          </div>
        )}
        {verifyState === 'error' && verifyResult && (
          <div className="st-said" data-hue="error"><Icon n="error" />
            <div>
              <b>{verifyResult.errorType === 'expired_credentials' ? t('ui.AuthConfigPanel.errExpired') :
                verifyResult.errorType === 'missing_key' ? t('ui.AuthConfigPanel.errMissingKey') :
                verifyResult.errorType === 'invalid_key' ? t('ui.AuthConfigPanel.errInvalidKey') :
                verifyResult.errorType === 'access_denied' ? t('ui.AuthConfigPanel.errAccessDenied') :
                t('ui.AuthConfigPanel.errFailed')}</b>
              {verifyResult.fixHint && <p>{verifyResult.fixHint}</p>}
            </div>
          </div>
        )}
      </div>
    </>
  );

  // ── Hive layout: read-only summary + verify ──
  if (isHiveIam) {
    return (
      <div className="st-auth">
        <div>
          <Tag icon="check_circle" hue="good">{t('ui.AuthConfigPanel.ec2Role')}</Tag>
          <dl>
            {iam?.accountId && <Fact label={t('ui.AuthConfigPanel.account')}>{code(iam.accountId)}</Fact>}
            {iam?.region && <Fact label={t('ui.AuthConfigPanel.region')}>{code(iam.region)}</Fact>}
            {iam?.roleName && <Fact label={t('ui.AuthConfigPanel.role')}>{code(iam.roleName)}</Fact>}
            {iam?.instanceId && <Fact label={t('ui.AuthConfigPanel.instance')}>{code(iam.instanceId)}</Fact>}
          </dl>
          <p>{t('ui.AuthConfigPanel.ec2Managed')}</p>
        </div>
        {verifySection}
      </div>
    );
  }

  const regionPick = (
    <label>{t('ui.AuthConfigPanel.awsRegion')}
      <Pick testid="auth-region" label={t('ui.AuthConfigPanel.awsRegion')} value={AWS_REGION_OPTIONS.some((r) => r.id === region) ? region : ''}
        rest={AWS_REGION_OPTIONS.some((r) => r.id === region) ? undefined : region || t('ui.AuthConfigPanel.selectRegion')}
        items={AWS_REGION_OPTIONS.map((r) => ({ id: r.id, name: t(`ui.Settings.region_${r.id}`, { defaultValue: r.name }) }))} onChange={setRegion} />
    </label>
  );

  // ── Desktop layout: method selector + config fields ──
  return (
    <div className="st-auth">
      {mode === 'onboarding' && <p>{t('ui.AuthConfigPanel.intro')}</p>}

      <div className="st-auth-way">
        <Seg testid="auth-method" label={t('ui.Settings.way')} value={method} onChange={choose} items={methods.map((m) => ({ key: m.id, label: m.label, hint: m.desc }))} />
        <p>{methods.find((m) => m.id === method)?.desc}</p>
      </div>

      {/* Config fields for AWS-identity methods (ada/sso). bedrock_api_key is a
          Bedrock method but uses a bearer token (no ADA/SSO account or setup
          hint); its region stands in its own block below. */}
      {method !== 'bedrock_api_key' && (
        <div className="st-form">
          {/* AWS Account ID.
              - ADA: editable: the value fills in the setup hint below.
              - SSO: READ-ONLY probed value. boto3/SSO reads the account from the
                active profile, not from this field, so it is shown as context and
                not as an input. Hidden entirely if nothing was probed. */}
          {method === 'ada' ? (
            <label>{t('ui.AuthConfigPanel.accountId')}
              <input className="st-field" data-short type="text" value={accountId} placeholder={t('ui.AuthConfigPanel.accountIdPlaceholder')}
                onChange={(e) => { setAccountId(e.target.value); setAdaAccount(e.target.value); }} />
            </label>
          ) : accountId ? (
            <dl><Fact label={t('ui.AuthConfigPanel.accountId')}>{code(accountId)}<span className="st-quiet">{t('ui.AuthConfigPanel.fromProfile')}</span></Fact></dl>
          ) : null}
          {regionPick}
          {method === 'ada' && (
            <label>{t('ui.AuthConfigPanel.adaRole')}
              <input className="st-field" data-short type="text" value={adaRole} onChange={(e) => setAdaRole(e.target.value)} placeholder={t('ui.AuthConfigPanel.adaRolePlaceholder')} />
            </label>
          )}
          {method === 'ada'
            ? <AdaHint details={authHint?.adaDetails} account={adaAccount} role={adaRole} code={code} />
            : <SsoHint profiles={authHint?.awsProfiles ?? []} code={code} />}
        </div>
      )}

      {method === 'bedrock_api_key' && (
        <div className="st-form">
          {regionPick}
          <label>{t('ui.AuthConfigPanel.bearerLabel')}
            <input className="st-field" type="password" value={bearerToken} placeholder={t('ui.AuthConfigPanel.bearerPlaceholder')} autoComplete="off"
              onChange={(e) => { setBearerToken(e.target.value); setVerifyState('idle'); setVerifyResult(null); }} />
          </label>
          <p>
            {t('ui.AuthConfigPanel.shortKeyBefore')}<strong>{t('ui.AuthConfigPanel.shortKey')}</strong>{t('ui.AuthConfigPanel.shortKeyAfter')}{' '}
            <code className="st-code">aws bedrock create-api-key</code>{t('ui.AuthConfigPanel.shortKeyEnd')}
          </p>
          <p className="st-warn">
            {t('ui.AuthConfigPanel.longKeyBefore')}<strong>{t('ui.AuthConfigPanel.longKey')}</strong>{t('ui.AuthConfigPanel.longKeyAfter')}
          </p>
          <p>{t('ui.AuthConfigPanel.storedSecurely')}</p>
        </div>
      )}

      {verifySection}

      {/* One-click deployment-context switch, for an internal employee on a
          machine that hasn't run ada/mwinit yet, or an external user misdetected
          as internal. Auto-detection is a default, not a lock (AC2).
          When detection was LOW-confidence (we only DEFAULTED to external, no
          ~/.ada|~/.midway|SSO signal), the question stands before it, so a
          pre-mwinit Amazon employee finds it (F3). */}
      {mode === 'onboarding' && authHint?.runMode !== 'hive' && (
        <div className="lk-acts">
          {authHint?.detectionConfidence === 'low' && <span>{t('ui.AuthConfigPanel.detectQuestion')}</span>}
          <Act small icon="swap_horiz" onClick={toggleContext}>
            {authHint?.detectionConfidence === 'low'
              ? t(context === 'external' ? 'ui.AuthConfigPanel.iAmInternal' : 'ui.AuthConfigPanel.iAmExternal')
              : t(context === 'external' ? 'ui.AuthConfigPanel.switchInternal' : 'ui.AuthConfigPanel.switchExternal')}
          </Act>
        </div>
      )}
    </div>
  );
}

type Code = (text: string) => React.ReactNode;

/** Never a bare `ada credentials update`: without --profile it overwrites the person's default
 *  AWS profile. SwarmAI runs `ada credentials print` itself (core/aws_account); only Midway has
 *  to be valid. */
function AdaHint({ details, account, role, code }: { details: AuthHintResponse['adaDetails']; account: string; role: string; code: Code }) {
  const { t } = useTranslation();
  if (details?.configured) {
    return (
      <div>
        <Tag icon="check_circle" hue="good">{t('ui.AuthConfigPanel.adaActive')}</Tag>
        <dl>
          {details.accountId && <Fact label={t('ui.AuthConfigPanel.account')}>{code(details.accountId)}</Fact>}
          {details.roleName && <Fact label={t('ui.AuthConfigPanel.role')}>{code(details.roleName)}</Fact>}
          {details.keyPrefix && <Fact label={t('ui.AuthConfigPanel.accessKey')}>{code(details.keyPrefix)}</Fact>}
        </dl>
        <p>{t('ui.AuthConfigPanel.adaRefresh')}</p>
        <code className="st-cmd">mwinit -f</code>
      </div>
    );
  }
  const known = account || details?.accountId;
  return (
    <div>
      <p>{t('ui.AuthConfigPanel.vpnRun')}</p>
      <code className="st-cmd">mwinit -f</code>
      {!known && <p>{t('ui.AuthConfigPanel.fillIn', { account: '<ACCOUNT>', role: role || details?.roleName || '<ROLE>' })}</p>}
    </div>
  );
}

function SsoHint({ profiles, code }: { profiles: string[]; code: Code }) {
  const { t } = useTranslation();
  if (profiles.length > 0) {
    return (
      <div>
        <Tag icon="check_circle" hue="good">{t('ui.AuthConfigPanel.ssoDetected')}</Tag>
        <p>{t('ui.AuthConfigPanel.profiles')} {profiles.map((p, i) => <span key={p}>{i > 0 && ', '}{code(p)}</span>)}</p>
        <p>{t('ui.AuthConfigPanel.ssoRefresh')}</p>
        <code className="st-cmd">aws sso login --profile {profiles[0]}</code>
      </div>
    );
  }
  return (
    <div>
      <p>{t('ui.AuthConfigPanel.noSso')}</p>
      <code className="st-cmd">aws configure sso</code>
      <code className="st-cmd">aws sso login --profile &lt;your-profile&gt;</code>
      <p>{t('ui.AuthConfigPanel.ssoConfigHint')}</p>
    </div>
  );
}
