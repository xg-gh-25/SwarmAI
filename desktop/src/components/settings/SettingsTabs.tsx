/**
 * SettingsTabs — the content of one settings page (settingsPages): Everyday, Who may do what,
 * Channels, Account and model, This app. Which page is chosen comes from outside (`page`: the
 * list beside it, layout/SettingsRail, or a deep link); an older id opens the page that holds
 * its content, at that part. `asked` counts the requests, so the same link clicked again goes
 * to its part again.
 */
import { useMemo, type ComponentType } from 'react';
import './settings.css';
import EverydayPage from './everyday/EverydayPage';
import AllowPage from './AllowPage';
import ChannelsPage from './ChannelsPage';
import AccountPage from './account/AccountPage';
import AppPage from './app/AppPage';
import { landingOf, type SettingsTabId } from './settingsPages';
import type { Landing } from './kit';

const PAGE: Record<SettingsTabId, ComponentType<{ at?: Landing }>> = {
  general: EverydayPage,
  'human-settings': AllowPage,
  channels: ChannelsPage,
  account: AccountPage,
  app: AppPage,
};

export default function SettingsTabs({ page, asked = 0 }: { page?: string; asked?: number }) {
  const { tab, part } = landingOf(page);
  const at = useMemo(() => ({ part, asked }), [part, asked]);
  const Page = PAGE[tab];
  // keyed by page: each opens at its top
  return <div key={tab} className="st" data-testid="settings-page" data-page={tab}><Page at={at} /></div>;
}
