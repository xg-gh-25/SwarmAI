/**
 * WorkPage — a Bot without a page of its own shape: what it asks the person, what was promised
 * or is waited for, what it keeps track of. With none of these it says so.
 */
import { useTranslation } from 'react-i18next';
import { fmtTs } from '../layout/overlayShell';
import type { BotDetail } from '../../services/bots';
import { Calm, PageHead, Rest, useBots } from './kit';
import { Decisions, Loops, Tracked, asksOf, loopsOf, proposalsOf, trackedOf } from './decisions';

export function WorkPage({ bot }: { bot: BotDetail }) {
  const { t } = useTranslation();
  const { gone } = useBots();
  // changed records are one more thing to decide, in its settings (the line above the page)
  const waiting = asksOf(bot, gone).length + proposalsOf(bot, gone).length + (bot.waits?.records ?? 0);
  const tracked = trackedOf(bot, gone);
  return (
    <>
      <PageHead title={waiting ? t('ui.Bots.long_asks', { count: waiting }) : t('ui.Bots.nothingForYou')}
        sub={bot.last_wake_at ? t('ui.BotsOverlay.workingSince', { time: fmtTs(bot.last_wake_at) }) : bot.keeps} />
      <Decisions bot={bot} />
      <Loops bot={bot} />
      {!waiting && !loopsOf(bot, gone).length && <Calm title={t('ui.Bots.allQuiet')} sub={t('ui.Bots.nothingSub')} />}
      <Rest zone="work-rest" groups={[{ key: 'tracked', icon: 'bookmark', label: t('ui.Bots.restTracked'), count: tracked.length, body: () => <Tracked bot={bot} /> }]} />
    </>
  );
}
