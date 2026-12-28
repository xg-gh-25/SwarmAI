/**
 * NotificationsRow (Settings, Everyday) — system notifications: the switch (this machine's),
 * when they are sent, and, when the system refuses them, where to allow them. The system is
 * asked again whenever the window gets the focus: the person may come back from its settings.
 * Nothing in the web UI, which has no notifications.
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  notificationsOn, notificationsSupported, readNotificationPermission, setNotificationsOn,
} from '../../../services/systemNotifications';
import { detectOs } from '../../../utils/platform';
import { Row } from '../kit';

export default function NotificationsRow() {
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
  const toggle = () => { setNotificationsOn(!on); setOn(!on); };
  return (
    <Row testid="notifications-settings" title={t('ui.Settings.notifications')} note={(
      <>
        <p id="notifications-when">{t('ui.Settings.notificationsNote')}</p>
        {/* always there: a screen reader announces a change of a status, not a new one */}
        <p id="notifications-blocked" role="status" className="st-warn">
          {on && denied && t('ui.Settings.notificationsDenied', { where: t(`ui.Settings.notificationsWhere_${detectOs()}`) })}
        </p>
      </>
    )}>
      <button type="button" role="switch" aria-checked={on} aria-label={t('ui.Settings.notifications')}
        aria-describedby="notifications-when notifications-blocked" className="so-switch" onClick={toggle} />
    </Row>
  );
}
