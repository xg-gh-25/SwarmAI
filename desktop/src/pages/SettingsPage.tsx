/** Settings page: the overlay's own chunk around SettingsTabs. `initialTab` is the page a
 *  deep link or the settings list chose, `asked` which request it was (LayoutContext). */
import SettingsTabs from '../components/settings/SettingsTabs';

export default function SettingsPage({ initialTab, asked }: { initialTab?: string; asked?: number }) {
  return <SettingsTabs page={initialTab} asked={asked} />;
}
