/**
 * NotificationsPart (Settings, Everyday) — system notifications: the switch (this machine's),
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
import { Switch } from '../../look';
import { Part, Row } from '../kit';

export default function NotificationsPart() {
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
    <Part icon="notifications" hue={5} title={t('ui.Settings.notifications')}>
      <Row testid="notifications-settings" title={t('ui.Settings.notificationsUse')} note={<span id="notifications-when">{t('ui.Settings.notificationsNote')}</span>}
        below={(
          // always there: a screen reader announces a change of a status, not a new one
          <p id="notifications-blocked" role="status" className="st-quiet st-warn">
            {on && denied && t('ui.Settings.notificationsDenied', { where: t(`ui.Settings.notificationsWhere_${detectOs()}`) })}
          </p>
        )}>
        <Switch on={on} aria-label={t('ui.Settings.notificationsUse')} aria-describedby="notifications-when notifications-blocked" onClick={toggle} />
      </Row>
    </Part>
  );
}
