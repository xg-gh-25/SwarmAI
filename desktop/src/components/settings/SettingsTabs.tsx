/**
 * SettingsTabs — the content of one settings page (settingsPages): General, Human settings
 * (every standing setting only the person may change), Channels, Models, the AWS account,
 * Backup, System, About. Which page is chosen comes from outside (`page`: the list beside it,
 * layout/SettingsRail, or a deep link); an id that moved opens where its content went.
 */
import GeneralTab from './GeneralTab';
import HumanSettingsTab from './HumanSettingsTab';
import AIModelsTab from './AIModelsTab';
import ChannelsTab from './ChannelsTab';
import SystemTab from './SystemTab';
import AboutTab from './AboutTab';
import AwsAccountTab from './AwsAccountTab';
import BackupTab from './BackupTab';
import { resolveSettingsTab, type SettingsTabId } from './settingsPages';

const PAGE: Record<SettingsTabId, React.ComponentType> = {
  general: GeneralTab,
  'human-settings': HumanSettingsTab,
  channels: ChannelsTab,
  'ai-models': AIModelsTab,
  'aws-account': AwsAccountTab,
  backup: BackupTab,
  system: SystemTab,
  about: AboutTab,
};

export default function SettingsTabs({ page }: { page?: string }) {
  const id = resolveSettingsTab(page);
  const Page = PAGE[id];
  return (
    // keyed by page: each opens at its top
    <div key={id} className="h-full overflow-y-auto" data-testid="settings-page">
      <div className="mx-auto max-w-3xl p-6"><Page /></div>
    </div>
  );
}
