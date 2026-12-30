/**
 * WindowSays: what the Chrome window of a platform has to say, where it is on: it waits for a sign-in, it
 * is opening, or it ended before its work was done. Nothing where no window is used.
 *
 * @exports WindowSays
 */
import { useTranslation } from 'react-i18next';
import { StopLine } from '../../components/bots/kit';
import { socialService } from '../publishing/social';
import { windowErrorText } from '../publishing/words';
import { useSocial } from './api';

export function WindowSays() {
  const { t } = useTranslation();
  const { bot, run, name } = useSocial();
  return <>{bot.channels.map((c) => {
    const w = c.way === 'window' ? c.window_state : null;
    if (!w) return null;
    const e = w.error;
    const alone = (e?.code === 'closed_early' || e?.code === 'crashed') && !w.note_id;
    const what = w.for === 'read' ? 'read' : 'home';
    const signIn = w.open && w.for !== 'upload' && w.steps.some((s) => s.id === 'sign_in' && s.state === 'now');
    if (signIn) return <StopLine key={c.id} testid="social-sign-in" action={t('ui.Publish.toFront')} onAction={() => { void run('front', () => socialService.window(c.id, 'front')); }}>{name(c.id)}{t('ui.Bots.colon')}{t('ui.Publish.signInWaits')}</StopLine>;
    if (e && e.code !== 'not_here') return <StopLine key={c.id} testid="social-window-error" tone={e.code === 'closed_early' ? 'warning' : 'error'}>{name(c.id)}{t('ui.Bots.colon')}{alone ? t(`ui.Publish.window_gone_${what}`) : windowErrorText(e, t)}</StopLine>;
    return w.open && w.busy && w.for !== 'upload' ? <p key={c.id} className="bt-note" role="status">{t(`ui.Publish.window_busy_${what}`)}</p> : null;
  })}</>;
}
