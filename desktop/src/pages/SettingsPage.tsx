/** Settings page: the overlay's own chunk around SettingsTabs. `initialTab` is the page a
 *  deep link or the settings list chose (LayoutContext.settingsTab). */
import SettingsTabs from '../components/settings/SettingsTabs';

export default function SettingsPage({ initialTab }: { initialTab?: string }) {
  return (
    <div className="flex flex-col flex-1 min-h-0">
      <SettingsTabs page={initialTab} />
    </div>
  );
}
