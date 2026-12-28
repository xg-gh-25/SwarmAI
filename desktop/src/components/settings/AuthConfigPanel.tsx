/**
 * Shared auth configuration panel.
 *
 * Used where there is no Swarm AWS account wizard: a Hive's onboarding (mode="onboarding") and
 * a Hive's web Settings, Account and model (mode="settings"). Handles auth method selection,
 * credential status, and verify connection. Chat always runs on Bedrock: Anthropic-direct
 * keys are no longer supported (design 2026-11-01-settings-account-merge §3).
 */
import { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { systemService, VerifyAuthResponse, AuthHintResponse } from '../../services/system';
import { settingsService } from '../../services/settings';
import { Dropdown } from '../common';
import { AWS_REGION_OPTIONS } from '../awsAccount/regions';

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
  // Deployment context drives which method cards show. Detected by the backend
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

  // Method cards are filtered by deployment context:
  //   internal → [ADA, SSO, Bedrock Key]  (Amazon employees: ADA or corporate SSO)
  //   external → [SSO, Bedrock Key]       (others: personal-AWS SSO)
  // SSO is shared by both (same `aws sso login` → Bedrock, identity-agnostic).
  // Bedrock API Key is shown in BOTH — a bearer token is account-agnostic and is
  // the fastest path to Bedrock for internal AND external users alike.
  const bedrockKeyCard = { id: 'bedrock_api_key' as AuthMethod, label: t('ui.AuthConfigPanel.methodBedrockKey'), desc: t('ui.AuthConfigPanel.methodBedrockKeyDesc') };
  const methods: { id: AuthMethod; label: string; desc: string }[] =
    context === 'internal'
      ? [
          { id: 'ada', label: t('ui.AuthConfigPanel.methodAda'), desc: t('ui.AuthConfigPanel.methodAdaDesc') },
          { id: 'sso', label: t('ui.AuthConfigPanel.methodSso'), desc: t('ui.AuthConfigPanel.methodSsoDesc') },
          bedrockKeyCard,
        ]
      : [
          { id: 'sso', label: t('ui.AuthConfigPanel.methodSso'), desc: t('ui.AuthConfigPanel.methodSsoDesc') },
          bedrockKeyCard,
        ];

  // If the current method isn't valid for this context, snap to the first card.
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

  // Shared verify button + result — used by both Hive and desktop layouts
  const renderVerifySection = () => (
    <>
      <button
        onClick={handleVerify}
        disabled={verifyState === 'verifying'}
        className="btn-lg btn-primary w-full disabled:opacity-50"
      >
        {verifyState === 'verifying' ? (
          <>
            <span className="material-symbols-outlined icon-md animate-spin">progress_activity</span>
            {t('ui.AuthConfigPanel.verifying')}
          </>
        ) : (
          <>
            <span className="material-symbols-outlined icon-md">play_arrow</span>
            {t('ui.AuthConfigPanel.verify')}
          </>
        )}
      </button>

      {verifyState === 'success' && verifyResult && (
        <div className="p-3 bg-[color-mix(in_srgb,var(--color-status-success)_10%,transparent)] border border-[color-mix(in_srgb,var(--color-status-success)_20%,transparent)] rounded-lg flex items-center gap-2">
          <span className="material-symbols-outlined icon-md text-[var(--color-status-success)]">check_circle</span>
          <span className="text-[var(--color-status-success)] text-sm">
            {t('ui.AuthConfigPanel.responded', { model: verifyResult.model, ms: verifyResult.latencyMs })}
          </span>
        </div>
      )}

      {verifyState === 'error' && verifyResult && (
        <div className="p-3 bg-[color-mix(in_srgb,var(--color-status-error)_10%,transparent)] border border-[color-mix(in_srgb,var(--color-status-error)_20%,transparent)] rounded-lg">
          <div className="flex items-center gap-2 mb-1">
            <span className="material-symbols-outlined icon-xs text-[var(--color-status-error)]">error</span>
            <span className="text-[var(--color-status-error)] text-sm font-medium">
              {verifyResult.errorType === 'expired_credentials' ? t('ui.AuthConfigPanel.errExpired') :
               verifyResult.errorType === 'missing_key' ? t('ui.AuthConfigPanel.errMissingKey') :
               verifyResult.errorType === 'invalid_key' ? t('ui.AuthConfigPanel.errInvalidKey') :
               verifyResult.errorType === 'access_denied' ? t('ui.AuthConfigPanel.errAccessDenied') :
               t('ui.AuthConfigPanel.errFailed')}
            </span>
          </div>
          {verifyResult.fixHint && (
            <p className="text-xs text-[var(--color-text-muted)]">{verifyResult.fixHint}</p>
          )}
        </div>
      )}

      {mode === 'onboarding' && verifyState !== 'success' && (
        <p className="text-xs text-[var(--color-text-muted)] text-center">
          {t('ui.AuthConfigPanel.mustVerify')}
        </p>
      )}
    </>
  );

  // ── Hive layout: read-only summary + verify ──
  if (isHiveIam) {
    return (
      <div className="space-y-4">
        <div className="p-4 bg-[var(--color-card)] rounded-lg space-y-3">
          <div className="flex items-center gap-2 mb-1">
            <span className="w-2 h-2 bg-[var(--color-status-success)] rounded-full" />
            <span className="text-sm font-medium text-[var(--color-status-success)]">{t('ui.AuthConfigPanel.ec2Role')}</span>
          </div>

          <div className="space-y-2 text-xs">
            {iam?.accountId && (
              <div className="flex justify-between">
                <span className="text-[var(--color-text-muted)]">{t('ui.AuthConfigPanel.account')}</span>
                <code className="text-[var(--color-text)]">{iam.accountId}</code>
              </div>
            )}
            {iam?.region && (
              <div className="flex justify-between">
                <span className="text-[var(--color-text-muted)]">{t('ui.AuthConfigPanel.region')}</span>
                <code className="text-[var(--color-text)]">{iam.region}</code>
              </div>
            )}
            {iam?.roleName && (
              <div className="flex justify-between">
                <span className="text-[var(--color-text-muted)]">{t('ui.AuthConfigPanel.role')}</span>
                <code className="text-[var(--color-text)]">{iam.roleName}</code>
              </div>
            )}
            {iam?.instanceId && (
              <div className="flex justify-between">
                <span className="text-[var(--color-text-muted)]">{t('ui.AuthConfigPanel.instance')}</span>
                <code className="text-[var(--color-text)]">{iam.instanceId}</code>
              </div>
            )}
          </div>

          <p className="text-xs text-[var(--color-text-muted)] pt-1">
            {t('ui.AuthConfigPanel.ec2Managed')}
          </p>
        </div>

        {/* Verify + result (shared with desktop layout below) */}
        {renderVerifySection()}
      </div>
    );
  }

  // ── Desktop layout: method selector + config fields ──
  return (
    <div className="space-y-4">
      {/* Section title */}
      {mode === 'onboarding' && (
        <p className="text-xs text-[var(--color-text-muted)]">
          {t('ui.AuthConfigPanel.intro')}
        </p>
      )}

      {/* Auth method cards */}
      <div className={`grid gap-3 ${methods.length <= 3 ? 'grid-cols-3' : 'grid-cols-4'}`}>
        {methods.map((m) => (
          <button
            key={m.id}
            onClick={() => { setMethod(m.id); setVerifyState('idle'); setVerifyResult(null); }}
            className={`p-3 rounded-lg text-left transition-all ${
              method === m.id
                ? 'bg-[var(--color-primary)]/20 border-2 border-[var(--color-primary)]'
                : 'bg-[var(--color-card)] border border-[var(--color-border)] hover:border-[var(--color-text-muted)]'
            }`}
          >
            <div className="text-sm font-medium text-[var(--color-text)]">{m.label}</div>
            <div className="text-xs text-[var(--color-text-muted)]">{m.desc}</div>
          </button>
        ))}
      </div>

      {/* Config fields for AWS-identity methods (ada/sso). bedrock_api_key is a
          Bedrock method but uses a bearer token (no ADA/SSO account or setup
          hint) — its region lives in its own card block below. */}
      {method !== 'bedrock_api_key' && (
        <div className="space-y-3">
          {/* AWS Account ID.
              - ADA: editable — the value builds the `ada credentials update` command below.
              - SSO: READ-ONLY probed value. boto3/SSO reads the account from the
                active profile, not from this field; an editable input here was
                silently discarded (its value was never persisted). Show it as
                context, not a dead input. Hidden entirely if nothing was probed. */}
          {method === 'ada' ? (
            <div>
              <label className="block text-xs text-[var(--color-text-muted)] mb-1">{t('ui.AuthConfigPanel.accountId')}</label>
              <input
                type="text"
                value={accountId}
                onChange={(e) => { setAccountId(e.target.value); setAdaAccount(e.target.value); }}
                placeholder={t('ui.AuthConfigPanel.accountIdPlaceholder')}
                className="w-full px-3 py-2 bg-[var(--color-bg)] border border-[var(--color-border)] rounded-lg text-sm text-[var(--color-text)] placeholder-[var(--color-text-muted)]/40 focus:outline-none focus:border-[var(--color-primary)]"
              />
            </div>
          ) : accountId ? (
            <div>
              <label className="block text-xs text-[var(--color-text-muted)] mb-1">{t('ui.AuthConfigPanel.accountId')}</label>
              <div className="w-full px-3 py-2 bg-[var(--color-card)] border border-[var(--color-border)] rounded-lg text-sm text-[var(--color-text-muted)] flex items-center justify-between">
                <code className="text-[var(--color-text)]">{accountId}</code>
                <span className="text-[11px] uppercase tracking-wide opacity-60">{t('ui.AuthConfigPanel.fromProfile')}</span>
              </div>
            </div>
          ) : null}

          <Dropdown
            label={t('ui.AuthConfigPanel.awsRegion')}
            options={AWS_REGION_OPTIONS}
            selectedId={region}
            onChange={setRegion}
            placeholder={t('ui.AuthConfigPanel.selectRegion')}
          />

          {/* ADA-specific fields */}
          {method === 'ada' && (
            <div>
              <label className="block text-xs text-[var(--color-text-muted)] mb-1">{t('ui.AuthConfigPanel.adaRole')}</label>
              <input
                type="text"
                value={adaRole}
                onChange={(e) => setAdaRole(e.target.value)}
                placeholder={t('ui.AuthConfigPanel.adaRolePlaceholder')}
                className="w-full px-3 py-2 bg-[var(--color-bg)] border border-[var(--color-border)] rounded-lg text-sm text-[var(--color-text)] placeholder-[var(--color-text-muted)]/40 focus:outline-none focus:border-[var(--color-primary)]"
              />
            </div>
          )}

          {/* Credential status / setup hint */}
          <div className="p-3 bg-[var(--color-card)] rounded-lg text-xs">
            {method === 'ada' ? (() => {
              const displayAccount = adaAccount || authHint?.adaDetails?.accountId || '<ACCOUNT>';
              const displayRole = adaRole || authHint?.adaDetails?.roleName || '<ROLE>';
              const hasRealValues = !!(adaAccount || authHint?.adaDetails?.accountId);

              return authHint?.adaDetails?.configured ? (
                <>
                  <div className="flex items-center gap-1.5 mb-2">
                    <span className="w-1.5 h-1.5 bg-[var(--color-status-success)] rounded-full" />
                    <span className="text-[var(--color-status-success)] font-medium">{t('ui.AuthConfigPanel.adaActive')}</span>
                  </div>
                  <div className="space-y-1 text-[var(--color-text-muted)]">
                    {authHint.adaDetails?.accountId && (
                      <div className="flex justify-between">
                        <span>{t('ui.AuthConfigPanel.account')}</span>
                        <code className="text-[var(--color-text)]">{authHint.adaDetails.accountId}</code>
                      </div>
                    )}
                    {authHint.adaDetails?.roleName && (
                      <div className="flex justify-between">
                        <span>{t('ui.AuthConfigPanel.role')}</span>
                        <code className="text-[var(--color-text)]">{authHint.adaDetails.roleName}</code>
                      </div>
                    )}
                    {authHint.adaDetails?.keyPrefix && (
                      <div className="flex justify-between">
                        <span>{t('ui.AuthConfigPanel.accessKey')}</span>
                        <code className="text-[var(--color-text)]">{authHint.adaDetails.keyPrefix}</code>
                      </div>
                    )}
                  </div>
                  <p className="text-[var(--color-text-muted)] mt-2 opacity-60">{t('ui.AuthConfigPanel.adaRefresh')}</p>
                  <code className="block font-mono text-[var(--color-text)] bg-[var(--color-bg)] p-2 rounded select-all mt-1">
                    mwinit -f
                  </code>
                </>
              ) : (
                <>
                  {/* never a bare `ada credentials update`: without --profile it overwrites
                      the person's default AWS profile. SwarmAI runs `ada credentials print`
                      itself (core/aws_account); only Midway has to be valid. */}
                  <p className="text-[var(--color-text-muted)] mb-1">{t('ui.AuthConfigPanel.vpnRun')}</p>
                  <code className="block font-mono text-[var(--color-text)] bg-[var(--color-bg)] p-2 rounded select-all">
                    mwinit -f
                  </code>
                  {!hasRealValues && (
                    <p className="text-[var(--color-text-muted)] mt-1.5 opacity-50 text-[11px]">
                      {t('ui.AuthConfigPanel.fillIn', { account: displayAccount, role: displayRole })}
                    </p>
                  )}
                </>
              );
            })() : (
              authHint?.awsProfiles && authHint.awsProfiles.length > 0 ? (
                <>
                  <div className="flex items-center gap-1.5 mb-2">
                    <span className="w-1.5 h-1.5 bg-[var(--color-status-success)] rounded-full" />
                    <span className="text-[var(--color-status-success)] font-medium">{t('ui.AuthConfigPanel.ssoDetected')}</span>
                  </div>
                  <div className="text-[var(--color-text-muted)] mb-2">
                    {t('ui.AuthConfigPanel.profiles')} {authHint.awsProfiles.map(p => (
                      <code key={p} className="text-[var(--color-text)] bg-[var(--color-bg)] px-1.5 py-0.5 rounded mr-1">{p}</code>
                    ))}
                  </div>
                  <p className="text-[var(--color-text-muted)] opacity-60">{t('ui.AuthConfigPanel.ssoRefresh')}</p>
                  <code className="block font-mono text-[var(--color-text)] bg-[var(--color-bg)] p-2 rounded mt-1">
                    aws sso login --profile {authHint.awsProfiles[0]}
                  </code>
                </>
              ) : (
                <>
                  <p className="text-[var(--color-text-muted)] mb-1">
                    {t('ui.AuthConfigPanel.noSso')}
                  </p>
                  <code className="block font-mono text-[var(--color-text)] bg-[var(--color-bg)] p-2 rounded">
                    aws configure sso
                  </code>
                  <code className="block font-mono text-[var(--color-text)] bg-[var(--color-bg)] p-2 rounded mt-1">
                    aws sso login --profile &lt;your-profile&gt;
                  </code>
                  <p className="text-[var(--color-text-muted)] mt-1.5 opacity-60 text-[11px]">
                    {t('ui.AuthConfigPanel.ssoConfigHint')}
                  </p>
                </>
              )
            )}
          </div>
        </div>
      )}

      {method === 'bedrock_api_key' && (
        <div className="space-y-2">
          <Dropdown
            label={t('ui.AuthConfigPanel.awsRegion')}
            options={AWS_REGION_OPTIONS}
            selectedId={region}
            onChange={setRegion}
            placeholder={t('ui.AuthConfigPanel.selectRegion')}
          />
          <div>
            <label className="block text-xs text-[var(--color-text-muted)] mb-1">{t('ui.AuthConfigPanel.bearerLabel')}</label>
            <input
              type="password"
              value={bearerToken}
              onChange={(e) => { setBearerToken(e.target.value); setVerifyState('idle'); setVerifyResult(null); }}
              placeholder={t('ui.AuthConfigPanel.bearerPlaceholder')}
              autoComplete="off"
              className="w-full px-3 py-2 bg-[var(--color-bg)] border border-[var(--color-border)] rounded-lg text-sm text-[var(--color-text)] placeholder-[var(--color-text-muted)]/40 focus:outline-none focus:border-[var(--color-primary)]"
            />
          </div>
          <p className="text-[11px] text-[var(--color-text-muted)] opacity-70">
            {t('ui.AuthConfigPanel.shortKeyBefore')}<strong>{t('ui.AuthConfigPanel.shortKey')}</strong>{t('ui.AuthConfigPanel.shortKeyAfter')}{' '}
            <code className="text-[var(--color-primary)]">aws bedrock create-api-key</code>{t('ui.AuthConfigPanel.shortKeyEnd')}
          </p>
          <div className="p-2 bg-[color-mix(in_srgb,var(--color-status-warning)_10%,transparent)] border border-[color-mix(in_srgb,var(--color-status-warning)_20%,transparent)] rounded-lg">
            <p className="text-[11px] text-[var(--color-status-warning)] leading-relaxed">
              {t('ui.AuthConfigPanel.longKeyBefore')}<strong>{t('ui.AuthConfigPanel.longKey')}</strong>{t('ui.AuthConfigPanel.longKeyAfter')}
            </p>
          </div>
          <p className="text-[11px] text-[var(--color-text-muted)] opacity-60">
            {t('ui.AuthConfigPanel.storedSecurely')}
          </p>
        </div>
      )}

      {renderVerifySection()}

      {/* One-click deployment-context switch — for an internal employee on a
          machine that hasn't run ada/mwinit yet, or an external user misdetected
          as internal. Auto-detection is a default, not a lock (AC2).
          When detection was LOW-confidence (we only DEFAULTED to external, no
          ~/.ada|~/.midway|SSO signal), surface a prominent confirm-your-
          environment prompt so a pre-mwinit Amazon employee actually finds the
          toggle instead of the tiny dotted link (F3). */}
      {mode === 'onboarding' && authHint?.runMode !== 'hive' && (
        authHint?.detectionConfidence === 'low' ? (
          <div className="rounded-md border border-[var(--color-border)] bg-[var(--color-card)] px-3 py-2 text-xs text-[var(--color-text-muted)]">
            <span className="text-[var(--color-text)]">
              {t('ui.AuthConfigPanel.detectQuestion')}
            </span>{' '}
            <button
              onClick={toggleContext}
              className="text-[var(--color-primary)] hover:underline font-medium"
            >
              {context === 'external' ? t('ui.AuthConfigPanel.iAmInternal') : t('ui.AuthConfigPanel.iAmExternal')}
            </button>
          </div>
        ) : (
          <button
            onClick={toggleContext}
            className="text-xs text-[var(--color-text-muted)] hover:text-[var(--color-text)] transition-colors underline decoration-dotted"
          >
            {context === 'external' ? t('ui.AuthConfigPanel.switchInternal') : t('ui.AuthConfigPanel.switchExternal')}
          </button>
        )
      )}
    </div>
  );
}
