/**
 * ExpertsView — who checks Swarm's work, by field: what each expert looks at, and whether its
 * file can be used. An expert opens nothing, so its card is no button.
 *
 * @exports ExpertsView
 */
import { useTranslation } from 'react-i18next';
import type { ExpertsByDomain } from '../../../types';
import { Act, Section, Tag } from '../../look';
import { OverlayEmpty } from '../OverlayState';

/** A field not listed is shown by its own key. */
const DOMAIN: Record<string, { labelKey: string; icon: string; hue: number } | undefined> = {
  code: { labelKey: 'ui.CapabilitiesOverlay.domain_code', icon: 'code', hue: 0 },
  content: { labelKey: 'ui.CapabilitiesOverlay.domain_content', icon: 'edit_note', hue: 2 },
};

export function ExpertsView({ experts, read, onRetry }: { experts: ExpertsByDomain; /** it was answered */ read: boolean; onRetry: () => void }) {
  const { t } = useTranslation();
  const domains = Object.entries(experts).sort(([a], [b]) => a.localeCompare(b));
  // SwarmAI ships experts: none at all is most likely a list that could not be read
  if (!domains.length) return !read ? null : (
    <OverlayEmpty testid="cap-experts-empty">{t('ui.CapabilitiesOverlay.noExperts')}<span className="cp-again"><Act small icon="refresh" onClick={onRetry} data-testid="cap-experts-retry">{t('common.button.retry')}</Act></span></OverlayEmpty>
  );
  return (
    <>
      {domains.map(([domain, list]) => (
        <section key={domain} data-testid={`cap-expert-group-${domain}`}>
          <Section icon={DOMAIN[domain]?.icon ?? 'fact_check'} hue={DOMAIN[domain]?.hue ?? 5} title={DOMAIN[domain] ? t(DOMAIN[domain].labelKey) : domain} />
          <div className="lk-doors cp-grid">
            {list.map((e) => (
              <article key={e.expertId} className="lk-card cp-app" data-testid={`cap-expert-${e.expertId}`}>
                <div className="cp-top">
                  <h3>{e.displayNameEn}<small className="sf-note">{e.displayNameZh}</small></h3>
                  <span data-testid={`cap-expert-health-${e.expertId}`} data-valid={e.isValid} title={t(e.isValid ? 'ui.CapabilitiesOverlay.wellFormed' : 'ui.CapabilitiesOverlay.malformedFrontmatter')}>
                    <Tag hue={e.isValid ? 'good' : 'error'}>{t(e.isValid ? 'ui.CapabilitiesOverlay.ready' : 'ui.CapabilitiesOverlay.malformed')}</Tag></span>
                </div>
                <p className="sf-body cp-about">{e.scope}</p>
              </article>
            ))}
          </div>
        </section>
      ))}
      <p className="sf-note cp-end">{t('ui.CapabilitiesOverlay.expertsFooter')}</p>
    </>
  );
}
