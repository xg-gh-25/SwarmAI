/**
 * SettingsRail — the list on the left of the Settings place (settings/settingsPages), in the
 * look of the Bots roster: each page's own mark, its name, and a second line where there is a
 * state to say (settings/useSettingsLines). One way to every setting and to the surfaces that
 * belong with them (Capabilities, Quality, Usage). It is part of the page around the content
 * (OverlayHost), so it stays in place while the content beside it changes.
 *
 * Alt+Up / Alt+Down walk it. It folds to its marks: by its button, which is remembered, and by
 * itself where the page is too narrow for both.
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import '../bots/bots.css';
import '../settings/settings.css';
import { useLayout } from '../../contexts/LayoutContext';
import { useOverlay } from '../../contexts/OverlayContext';
import { isMac } from '../../utils/platform';
import { Ic, isTextField, Mark } from '../bots/kit';
import { SETTINGS_GROUPS, landingOf, pageId, type SettingsPageRef } from '../settings/settingsPages';
import { useSettingsLines } from '../settings/useSettingsLines';
import type { OverlayId } from './overlayIds';
import { PAGE_HOME_EVENT } from './pageBar';

const SLIM_KEY = 'swarm.settings.slim';
const readSlim = () => { try { return localStorage.getItem(SLIM_KEY) === '1'; } catch { return false; } };
/** Under this width of list and page together the list folds by itself. */
const NARROW = 640;
const PAGES = SETTINGS_GROUPS.flatMap((g) => g.pages);
const ALT = isMac() ? '⌥' : 'Alt+';

export function SettingsRail({ active }: { active: OverlayId }) {
  const { t } = useTranslation();
  const { settingsTab, setSettingsTab } = useLayout();
  const { openOverlay } = useOverlay();
  const lines = useSettingsLines();
  const ref = useRef<HTMLElement>(null);
  const [slim, setSlim] = useState(readSlim);
  const [narrow, setNarrow] = useState(false);
  const folded = slim || narrow;

  useEffect(() => {
    const home = () => setSettingsTab(undefined);
    window.addEventListener(PAGE_HOME_EVENT, home);
    return () => window.removeEventListener(PAGE_HOME_EVENT, home);
  }, [setSettingsTab]);
  useLayoutEffect(() => {
    const row = ref.current?.parentElement;
    if (!row || typeof ResizeObserver === 'undefined') return undefined;
    const look = () => setNarrow(row.clientWidth > 0 && row.clientWidth < NARROW);
    look();
    const watch = new ResizeObserver(look);
    watch.observe(row);
    return () => watch.disconnect();
  }, []);

  const current = active === 'settings' ? landingOf(settingsTab).tab : active;
  const open = useMemo(() => (p: SettingsPageRef) => {
    if ('tab' in p) { setSettingsTab(p.tab); openOverlay('settings'); } else openOverlay(p.surface);
  }, [setSettingsTab, openOverlay]);
  useEffect(() => { ref.current?.querySelector('[aria-current]')?.scrollIntoView?.({ block: 'nearest' }); }, [current]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // in a text field Option+Up / Down moves the caret
      if (!e.altKey || (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || e.defaultPrevented || isTextField(e.target)) return;
      const next = PAGES[PAGES.findIndex((p) => pageId(p) === current) + (e.key === 'ArrowDown' ? 1 : -1)];
      if (!next) return;
      e.preventDefault();
      open(next);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [current, open]);
  const fold = () => {
    setSlim(!slim);
    try { localStorage.setItem(SLIM_KEY, slim ? '0' : '1'); } catch { /* a private window: not kept */ }
  };

  return (
    <nav ref={ref} className="bt-roster st-rail" data-slim={folded || undefined} aria-label={t('settings.title')} data-testid="settings-rail">
      <div className="bt-roster-list">
        {SETTINGS_GROUPS.map((g) => (
          <div key={g.labelKey} role="group" aria-label={t(g.labelKey)}>
            <h5 aria-hidden>{t(g.labelKey)}</h5>
            {g.pages.map((p) => {
              const id = pageId(p);
              const name = t(p.labelKey);
              const line = lines[id];
              return (
                <button key={id} type="button" className="bt-row text-left" data-quiet={line ? undefined : ''} data-testid={`settings-page-${id}`}
                  aria-current={id === current ? 'page' : undefined} aria-label={line ? `${name}, ${line}` : name}
                  title={`${line ? `${name}: ${line}` : name} (${ALT}↑ ${ALT}↓)`} onClick={() => open(p)}>
                  <Mark icon={p.icon} hue={p.hue} />
                  <span className="bt-row-text">
                    <span className="bt-row-name">{name}</span>
                    {line && <span className="bt-row-line">{line}</span>}
                  </span>
                </button>
              );
            })}
          </div>
        ))}
      </div>
      {!narrow && (
        <div className="bt-foot">
          <button type="button" onClick={fold} aria-pressed={slim} title={t(slim ? 'ui.Settings.unfold' : 'ui.Settings.fold')}
            aria-label={t(slim ? 'ui.Settings.unfold' : 'ui.Settings.fold')} data-testid="settings-slim">
            <Ic n={slim ? 'left_panel_open' : 'left_panel_close'} />
          </button>
        </div>
      )}
    </nav>
  );
}
