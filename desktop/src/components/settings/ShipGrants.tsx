/**
 * ShipGrants (Settings, Who may do what) — whether SwarmAI sends each repository's landed work
 * on its own. The grant most repositories follow is one line (the reply's `rules.ship_grant`),
 * its repositories behind a disclosure; the ones whose grant differs are always listed. Each
 * repository keeps its switch, the setting's one editor (PUT /ship/grant); a refusal shows the
 * route's own text and the switch stays.
 *
 * @exports ShipGrants
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { extractErrorResponse } from '../../services/api';
import type { HumanRule, HumanSetting } from '../../services/humanSettings';
import { shipService } from '../../services/ship';
import { markAnswered } from '../ship/shipState';
import { Row } from './kit';

const BY = { toolkit: 'settings.human.grant.byToolkit', person: 'settings.human.grant.byPerson' } as Record<string, string>;

export function ShipGrants({ rows, rule, reload }: { rows: HumanSetting[]; rule?: HumanRule; reload: () => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const grants = rows.filter((r) => r.key === 'ship_grant');
  const list = (some: HumanSetting[]) => some.map((s) => <Grant key={s.id} s={s} reload={reload} />);
  if (!grants.length) return <p className="st-quiet">{t('settings.human.noRepositories')}</p>;
  // an older daemon sends no rule: every repository is listed
  if (!rule) return <div>{list(grants)}</div>;
  const follows = grants.filter((r) => r.follows_rule === true);
  const differ = grants.filter((r) => r.follows_rule !== true);
  const grant = t('settings.human.grant.ruleBy', { what: t(rule.value === 'auto' ? 'settings.human.grant.ruleAuto' : 'settings.human.grant.ruleOff'),
    by: t(BY[rule.source] ?? 'settings.human.grant.byDefault') });
  return (
    <>
      <Row testid="human-grant-rule"
        title={<span data-testid="human-grant-rule-text">{t('settings.human.grant.rule', { count: rule.count, grant })}</span>}
        more={open && <div data-testid="human-grant-rule-list">{list(follows)}</div>}>
        <button type="button" className="bt-link" aria-expanded={open} data-testid="human-grant-rule-toggle" onClick={() => setOpen(!open)}>
          {open ? t('settings.human.grant.hideRule') : t('settings.human.grant.showRule', { count: follows.length })}
        </button>
      </Row>
      {differ.length > 0 && (
        <div className="st-differ" data-testid="human-grant-differ">
          <p className="st-quiet">{t('settings.human.grant.differ', { count: differ.length })}</p>
          {list(differ)}
        </div>
      )}
    </>
  );
}

function Grant({ s, reload }: { s: HumanSetting; reload: () => void }) {
  const { t } = useTranslation();
  const path = s.scope.path ?? '';
  const name = s.scope.name ?? path;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const auto = s.value === 'auto';
  // where it sends: while granted, what the grant recorded (a person's grant with none recorded
  // asks them to grant again); while off, what a grant would record, sent back with the grant so
  // an origin changed since is refused. An older daemon sends no ship_url and shows nothing.
  const url = s.ship_url;
  const write = async (ship: 'auto' | 'off') => {
    setBusy(true); setError(null);
    try {
      await shipService.setGrant(path, ship, ship === 'auto' ? url : undefined);
      markAnswered(path);          // the Brain page's one-time question is answered here
      reload();
    } catch (e) {
      setError(extractErrorResponse(e).message);
    } finally { setBusy(false); }
  };
  // not granted and no URL a grant would record: the daemon refuses a grant naming none, so
  // the switch cannot turn it on (an older daemon sends no ship_url: the switch works)
  const noUrl = !auto && url === null;
  const sends = url ? t(auto ? 'settings.human.grant.sendsTo' : 'settings.human.grant.wouldSend', { url })
    : auto && s.source === 'person' && url === null ? t('settings.human.grant.confirmUrl')
      : noUrl ? t('settings.human.grant.noUrl') : null;
  const from = s.source === 'toolkit' ? t('settings.human.grant.fromToolkit') : s.is_default ? t('settings.human.isDefault') : null;
  return (
    <Row testid={`human-grant-${name}`} title={name} note={(
      <>
        <p className="st-code">{path}</p>
        {sends && <p data-testid={`human-grant-url-${name}`}>{sends}</p>}
        {from && <p>{from}</p>}
        {error && <p role="alert" className="st-warn" data-testid={`human-repo-error-${name}`}>{error}</p>}
      </>
    )}>
      <span data-testid={`human-grant-${name}-value`}>{auto ? t('settings.human.grant.auto') : t('settings.human.grant.off')}</span>
      <button type="button" role="switch" aria-checked={auto} aria-label={t('settings.human.grant.switch', { name })}
        className="so-switch" disabled={busy || noUrl} data-testid={`human-grant-switch-${name}`}
        onClick={() => { void write(auto ? 'off' : 'auto'); }} />
    </Row>
  );
}
