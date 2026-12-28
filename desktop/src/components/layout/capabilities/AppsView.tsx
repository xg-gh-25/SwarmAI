/**
 * AppsView — the apps that come with SwarmAI: what each does, whether it works on this computer,
 * whose work it is based on (opened outside the app) and its version. An app is used from a chat,
 * so there is nothing to turn on or off here; the registry's own states and the names of its
 * host profiles are never shown.
 *
 * @exports AppsView
 */
import { useTranslation } from 'react-i18next';
import type { AppCatalogEntry, AppHostProfile, UpstreamSourceEntry } from '../../../services/apps';
import { BUILTIN_APP_BINDING_DIGEST } from '../../../generated/appBindings';
import { openExternal } from '../../../utils/openExternal';
import { webUrl } from '../../inbox/parts';
import { Act, Icon, Tag, type Hue } from '../../look';
import { OverlayEmpty } from '../OverlayState';

const HUES = 6;

/** What its tag says; `updated`: it was made for another version of SwarmAI. Supported nowhere is
 *  not this computer's fault: it is not finished yet. */
function stateOf(app: AppCatalogEntry, profile: AppHostProfile | null | undefined): { hue: Hue; key: string } {
  if (app.bindingMapDigest !== BUILTIN_APP_BINDING_DIGEST) return { hue: 'error', key: 'ui.CapabilitiesOverlay.bindingsMismatch' };
  if (app.profileAccounting.some((x) => x.profile === profile && x.supported)) return { hue: 'good', key: 'ui.CapabilitiesOverlay.declaredCompatible' };
  return app.profileAccounting.some((x) => x.supported) ? { hue: 'error', key: 'ui.CapabilitiesOverlay.blocked' } : { hue: 'soon', key: 'ui.CapabilitiesOverlay.notYet' };
}

export function AppsView({ apps, profile, loading }: { apps: AppCatalogEntry[]; profile?: AppHostProfile | null; loading: boolean }) {
  const { t } = useTranslation();
  if (!apps.length) return loading ? null : <OverlayEmpty testid="cap-apps-empty">{t('ui.CapabilitiesOverlay.noApps')}</OverlayEmpty>;
  return (
    <>
      <div className="lk-doors cp-grid">
        {apps.map((app, i) => {
          const state = stateOf(app, profile);
          const from = app.sourceTier === 'external' ? app.upstreamSource?.sources ?? [] : [];
          return (
            <article key={app.appId} className="lk-card cp-app" data-testid={`cap-app-${app.appId}`}>
              <div className="cp-top">
                <span className="lk-mark" data-hue={i % HUES}><Icon n="extension" size="xs" /></span>
                <h3>{app.displayName}</h3>
                <Tag hue={state.hue} data-testid={`cap-app-works-${app.appId}`}>{t(state.key)}</Tag>
              </div>
              <p className="sf-body cp-about">{app.description}</p>
              {app.bindingMapDigest !== BUILTIN_APP_BINDING_DIGEST && <p className="sf-note" data-tone="error">{t('ui.CapabilitiesOverlay.installLatest')}</p>}
              <div className="cp-foot">
                {from.length > 0
                  ? <div className="cp-from" data-testid={`cap-app-upstream-${app.appId}`}>{from.map((s) => <Source key={s.id} s={s} />)}</div>
                  : <span className="sf-note">{t('ui.CapabilitiesOverlay.madeBySwarm')}</span>}
                <span className="sf-note cp-version">{t('ui.CapabilitiesOverlay.appVersion', { version: app.version })}</span>
              </div>
            </article>
          );
        })}
      </div>
      <p className="sf-note cp-end">{t('ui.CapabilitiesOverlay.appsHint')}</p>
    </>
  );
}

/** The repository, its licence and the commit it was taken at. */
function Source({ s }: { s: UpstreamSourceEntry }) {
  const { t } = useTranslation();
  const url = webUrl(s.repository);
  const name = url ? new URL(url).pathname.replace(/^\/|\/$|\.git$/g, '') : s.repository;
  const at = `${s.license} · ${s.commit.slice(0, 7)}`;
  return (
    <span className="cp-source">
      {url ? <Act small out title={`${s.repository} @ ${s.commit}`} aria-label={t('ui.CapabilitiesOverlay.openSource', { name })} onClick={() => { void openExternal(url); }}><span className="lk-cut">{name}</span></Act>
        : <span className="sf-note">{name}</span>}
      <small className="sf-note">{at}</small>
    </span>
  );
}
