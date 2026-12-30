/** FeedSettings — in the settings of External Signals, where another Bot has "add a channel": the feeds it
 *  reads. */
import { useTranslation } from 'react-i18next';
import { FeedEditor } from './FeedEditor';

export function FeedSettings() {
  const { t } = useTranslation();
  return (
    <div className="mt-9">
      <h2 className="mb-3 text-heading font-semibold text-[var(--color-text)]">{t('ui.InboxOverlay.channels.feedsTitle')}</h2>
      <FeedEditor />
    </div>
  );
}
