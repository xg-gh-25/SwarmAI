/**
 * SettingsRail — the grouped list on the left of the Settings place (settingsPages): one
 * way to every setting, and to the surfaces that belong with them (Capabilities, Quality,
 * Usage). It is part of the page around the content (OverlayHost), so it stays in place
 * while the content beside it changes.
 */
import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useLayout } from '../../contexts/LayoutContext';
import { useOverlay } from '../../contexts/OverlayContext';
import { SETTINGS_GROUPS, resolveSettingsTab, type SettingsPageRef } from '../settings/settingsPages';
import type { OverlayId } from './overlayIds';
import { PAGE_HOME_EVENT } from './pageBar';

export function SettingsRail({ active }: { active: OverlayId }) {
  const { t } = useTranslation();
  const { settingsTab, setSettingsTab } = useLayout();
  const { openOverlay } = useOverlay();
  useEffect(() => {
    const home = () => setSettingsTab(undefined);
    window.addEventListener(PAGE_HOME_EVENT, home);
    return () => window.removeEventListener(PAGE_HOME_EVENT, home);
  }, [setSettingsTab]);
  const open = (p: SettingsPageRef) => {
    if ('tab' in p) { setSettingsTab(p.tab); openOverlay('settings'); } else openOverlay(p.surface);
  };
  const isOn = (p: SettingsPageRef) => ('tab' in p
    ? active === 'settings' && resolveSettingsTab(settingsTab) === p.tab : active === p.surface);
  return (
    <nav className="page-rail w-48" aria-label={t('settings.title')} data-testid="settings-rail">
      {SETTINGS_GROUPS.map((g) => (
        <div key={g.labelKey} className="mb-4">
          <div className="px-2.5 pb-1.5 text-meta font-semibold text-[var(--color-text-dim)]">{t(g.labelKey)}</div>
          {g.pages.map((p) => {
            const id = 'tab' in p ? p.tab : p.surface;
            return (
              <button key={id} type="button" className="page-rail-item" aria-current={isOn(p) ? 'page' : undefined}
                data-testid={`settings-page-${id}`} onClick={() => open(p)}>{t(p.labelKey)}</button>
            );
          })}
        </div>
      ))}
    </nav>
  );
}
