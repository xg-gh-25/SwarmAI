/**
 * ConnectionsView — the tool servers (MCP) a chat can use, with a switch each. It is a list of
 * what is set up, not of what is connected right now: "enabled" says that a chat may load it,
 * and its note says when it is loaded. One that does not run on this system says so and has no
 * switch; one that installs something first (computer use) is on only once that worked.
 *
 * `useConnections` belongs to the page, not to this view: an install goes on while another view
 * is looked at.
 *
 * @exports ConnectionsView, useConnections
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { mcpConfigService, type ConfigEntry } from '../../../services/mcpConfig';
import { computerUseService } from '../../../services/computerUse';
import { Act, Icon, Section, Setting, Switch, Tag } from '../../look';
import { whyUnread } from '../../settings/SurfaceFrame';
import { invalidateOverlay, overlayQuery, type CapabilitiesMain } from '../overlayQueries';
import { OverlayEmpty, OverlayError } from '../OverlayState';

const TIER: Record<ConfigEntry['tier'], { icon: string; labelKey: string } | undefined> = {
  always: { icon: 'bolt', labelKey: 'ui.CapabilitiesOverlay.mcpTierAlways' },
  ondemand: { icon: 'bedtime', labelKey: 'ui.CapabilitiesOverlay.mcpTierOnDemand' },
  channel: { icon: 'cell_tower', labelKey: 'ui.CapabilitiesOverlay.mcpTierChannel' },
};

const switchOf = (id: string) => `[data-testid="cap-toggle-${CSS.escape(id)}"]`;

/** Whatever is stored for it: what does not run here is not on. */
const isOn = (m: ConfigEntry) => m.enabled && m.available !== false;

const reasonOf = (e: unknown): string => {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? detail : String((e as Error)?.message ?? e);
};

interface Connections { toggle: (m: ConfigEntry) => Promise<void>; installing: Record<string, boolean>; failed: Record<string, string> }

export function useConnections(): Connections {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [installing, setInstalling] = useState<Record<string, boolean>>({});
  const [failed, setFailed] = useState<Record<string, string>>({});
  const toggle = useCallback(async (m: ConfigEntry) => {
    if (m.available === false) return;
    const target = !m.enabled;
    const show = (enabled: boolean) => qc.setQueryData(overlayQuery.capabilities().queryKey, (d: CapabilitiesMain | undefined) =>
      d && { ...d, mcps: d.mcps.map((x) => (x.id === m.id ? { ...x, enabled } : x)) });
    setFailed(({ [m.id]: _, ...rest }) => rest);
    if (target && m.install === 'computer_use') {
      setInstalling((p) => ({ ...p, [m.id]: true }));
      try {
        await computerUseService.install();
      } catch (e) {
        setFailed((p) => ({ ...p, [m.id]: t('ui.CapabilitiesOverlay.installFailed', { reason: reasonOf(e) }) }));
        return;
      } finally {
        setInstalling((p) => ({ ...p, [m.id]: false }));
      }
    }
    show(target);
    try {
      await (m.layer === 'catalog' ? mcpConfigService.updateCatalogEntry(m.id, { enabled: target }) : mcpConfigService.updateDevEntry(m.id, { enabled: target }));
    } catch (e) {
      // not written: put back what the backend holds, whether or not the list can be read again
      show(m.enabled);
      setFailed((p) => ({ ...p, [m.id]: t('ui.CapabilitiesOverlay.toggleFailed', { reason: reasonOf(e) }) }));
      void invalidateOverlay(qc, 'capabilities');
    }
  }, [qc, t]);
  return { toggle, installing, failed };
}

export function ConnectionsView({ mcps, unread, loading, at, onRetry }: { mcps: ConfigEntry[]; /** why the list could not be read */ unread?: unknown; loading: boolean; at: Connections; onRetry: () => void }) {
  const { t } = useTranslation();
  // a connection switched on or off moves to the other group, and one that installs has no switch
  // meanwhile: the keyboard goes back to its switch once that is drawn again, until the person is
  // somewhere else. Only the keyboard takes the page along; under a pointer nothing moves.
  const list = useRef<HTMLDivElement>(null), used = useRef<{ id: string; byKey: boolean } | null>(null);
  useEffect(() => {
    if (!used.current || document.activeElement !== document.body) return;
    list.current?.querySelector<HTMLElement>(switchOf(used.current.id))?.focus({ preventScroll: !used.current.byKey });
  }, [mcps, at.installing]);
  useEffect(() => {
    const elsewhere = (e: Event) => { if (used.current && !(e.target as Element | null)?.closest?.(switchOf(used.current.id))) used.current = null; };
    document.addEventListener('pointerdown', elsewhere, true);
    document.addEventListener('focusin', elsewhere);
    return () => { document.removeEventListener('pointerdown', elsewhere, true); document.removeEventListener('focusin', elsewhere); };
  }, []);
  const flip = (m: ConfigEntry, byKey: boolean) => { used.current = { id: m.id, byKey }; void at.toggle(m); };
  const on = mcps.filter(isOn);
  const off = mcps.filter((m) => !isOn(m));
  if (!on.length && !off.length && unread) return <OverlayError testid="cap-conn-error" message={whyUnread(unread, t('ui.CapabilitiesOverlay.viewConnections'), t)} onRetry={onRetry} />;
  if (!on.length && !off.length) return loading ? null : (
    <OverlayEmpty testid="cap-conn-empty">{t('ui.CapabilitiesOverlay.noConnections')}<span className="cp-again"><Act small icon="refresh" onClick={onRetry}>{t('common.button.retry')}</Act></span></OverlayEmpty>
  );
  return (
    <div ref={list}>
      <Group id="enabled" icon="link" hue="good" title={t('ui.CapabilitiesOverlay.connEnabled')} entries={on} at={at} onFlip={flip} />
      <Group id="off" icon="link_off" title={t('ui.CapabilitiesOverlay.connOff')} entries={off} at={at} onFlip={flip} />
      <p className="sf-note cp-end">{t('ui.CapabilitiesOverlay.connectionsFooter')}</p>
    </div>
  );
}

function Group({ id, icon, hue, title, entries, at, onFlip }: { id: string; icon: string; hue?: 'good'; title: string; entries: ConfigEntry[]; at: Connections; onFlip: (m: ConfigEntry, byKey: boolean) => void }) {
  const { t } = useTranslation();
  if (!entries.length) return null;
  return (
    <section data-testid={`cap-conn-${id}`}>
      <Section icon={icon} hue={hue} title={title} count={entries.length} />
      <div className="lk-card lk-settings">
        {entries.map((m) => {
          const tier = TIER[m.tier];
          return (
            <Setting key={m.id} name={m.name} note={m.description} below={<>
              {tier && <small className="cp-when"><span data-testid={`cap-conn-tier-${m.id}`} data-tier={m.tier}><Icon n={tier.icon} size="xs" /></span>{t(tier.labelKey)}</small>}
              {at.failed[m.id] && <small className="sf-note" data-tone="error" role="alert" data-testid={`cap-install-error-${m.id}`}>{at.failed[m.id]}</small>}
            </>}>
              {m.available === false ? <Tag hue="off" data-testid={`cap-unavailable-${m.id}`}>{t('ui.CapabilitiesOverlay.notAvailable')}</Tag>
                : at.installing[m.id] ? <Tag hue="run" icon="downloading" data-testid={`cap-installing-${m.id}`}>{t('ui.CapabilitiesOverlay.installing')}</Tag> : (
                  <>
                    <Tag hue={m.enabled ? 'good' : 'off'} data-testid={`cap-conn-state-${m.id}`}>{t(m.enabled ? 'ui.CapabilitiesOverlay.statusEnabled' : 'ui.CapabilitiesOverlay.statusOff')}</Tag>
                    <Switch on={m.enabled} onClick={(e) => onFlip(m, e.detail === 0)} aria-label={t('ui.CapabilitiesOverlay.toggleName', { name: m.name })} data-testid={`cap-toggle-${m.id}`} />
                  </>
                )}
            </Setting>
          );
        })}
      </div>
    </section>
  );
}
