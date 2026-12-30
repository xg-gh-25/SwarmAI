/**
 * Head: what stands over each of the three views: its title, the way to the other two, and what holds
 * on all of them; and the one line of a Bot that was brought over from an older one.
 *
 * @exports Head, ByHandNow
 */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { PageHead, StopLine, useBots } from '../../components/bots/kit';
import { Act } from '../../components/look';
import { ViewSwitch } from '../../components/overlay';
import { useSocial, VIEWS, type View } from './api';
import { wasMoved } from './model';
import { nameOf, named } from './words';

/** The title of a view, the way to the other two, and what holds on all three. */
export function Head({ view, title, sub, children }: { view: View; title: string; sub?: ReactNode; children?: ReactNode }) {
  const { t } = useTranslation();
  const { bot, show } = useSocial();
  return (
    <>
      <PageHead title={title} sub={sub}>
        <ViewSwitch label={t('ui.Social.views')} value={view} onChange={show} items={VIEWS.map((key) => ({ key, label: t(`ui.Social.view_${key}`), testid: `social-view-${key}` }))} />
      </PageHead>
      {!bot.here && <StopLine testid="social-not-here">{t('ui.Social.refused_not_here')}</StopLine>}
      {!!bot.set_aside?.length && <StopLine testid="social-set-aside">{t('ui.Publish.setAside', { count: bot.set_aside.length, names: bot.set_aside.join(t('ui.Bots.listSep')) })}</StopLine>}
      {children}
    </>
  );
}

/** Said once after the move: the platform goes out by hand now, why, and where the switch is. */
const READ_KEY = 'swarm.social.byHandRead';
export function ByHandNow() {
  const { t, i18n } = useTranslation();
  const { bot } = useSocial();
  const { openGear, notify, hold, picked } = useBots();
  const c = wasMoved(bot);
  if (!c || picked['social-moved'] === 'read' || localStorage.getItem(READ_KEY)) return null;
  const name = nameOf(c, i18n.language);
  return (
    <div className="bt-stop so-moved" role="status" data-testid="social-by-hand-now">
      <span>{named(t, 'ui.Social.byHandNow', { name })}</span>
      <Act small icon="settings" onClick={() => { hold('social-set', c.id); openGear('settings'); }} data-testid="social-by-hand-settings">{t('ui.Social.byHandSwitch')}</Act>
      <Act small icon="check" onClick={() => { localStorage.setItem(READ_KEY, '1'); hold('social-moved', 'read'); notify(t('ui.Social.byHandRead')); }} data-testid="social-by-hand-read">{t('ui.Social.gotIt')}</Act>
    </div>
  );
}
