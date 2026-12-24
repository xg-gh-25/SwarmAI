/**
 * Settings → General → System notifications: the switch (this machine's), when they are
 * sent, and, when the system refuses them, where to allow them. The system is asked again
 * whenever the window gets the focus: the person may come back from its settings.
 * Nothing in the web UI, which has no notifications.
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  notificationsOn, notificationsSupported, readNotificationPermission, setNotificationsOn,
} from '../../services/systemNotifications';
import { detectOs } from '../../utils/platform';

export default function NotificationsSection() {
  const { t } = useTranslation();
  const supported = notificationsSupported();
  const [on, setOn] = useState(notificationsOn);
  const [denied, setDenied] = useState(false);

  useEffect(() => {
    if (!supported) return undefined;
    let alive = true;
    const read = () => { void readNotificationPermission().then((p) => { if (alive) setDenied(p === 'denied'); }); };
    read();
    window.addEventListener('focus', read);
    return () => { alive = false; window.removeEventListener('focus', read); };
  }, [supported]);

  if (!supported) return null;
  const blocked = on && denied;
  const toggle = () => { setNotificationsOn(!on); setOn(!on); };
  return (
    <section className="bg-[var(--color-card)] rounded-lg p-6 border border-[var(--color-border)]" data-testid="notifications-settings">
      <div className="flex items-start gap-4">
        <div className="flex-1 min-w-0">
          <h2 className="text-lg font-semibold text-[var(--color-text)] mb-2">{t('settings.notifications.title')}</h2>
          <p id="notifications-when" className="text-sm text-[var(--color-text-muted)]">{t('settings.notifications.description')}</p>
        </div>
        <button type="button" role="switch" aria-checked={on} aria-label={t('settings.notifications.title')}
          aria-describedby="notifications-when notifications-blocked" className="so-switch mt-1" onClick={toggle} />
      </div>
      {/* always there: a screen reader announces a change of a status, not a new one */}
      <p id="notifications-blocked" role="status"
        className={`text-sm text-[color-mix(in_srgb,var(--color-status-warning)_60%,var(--color-text))] ${blocked ? 'mt-3' : ''}`}>
        {blocked && t('settings.notifications.denied', { where: t(`settings.notifications.where.${detectOs()}`) })}
      </p>
    </section>
  );
}
