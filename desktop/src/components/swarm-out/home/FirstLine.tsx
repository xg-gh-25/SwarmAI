/**
 * FirstLine — what the Runs view says first: whether the person has to do anything and how
 * many runs are at work, in runs, counted by ./homeModel. Under it where they are and what
 * else moves; then, only while it is so, which machine cannot take work.
 *
 * It never says "nothing" of what was not read: until everything is, the line says what is
 * known and that the rest is being read, or could not be.
 *
 * Exports: FirstLine, Machines
 */
import { useTranslation } from 'react-i18next';
import type { ReactNode } from 'react';
import type { SwarmOutFleet } from '../../../services/swarmOut';
import { openSwarmOutSettings } from '../../common/settingsEvents';
import { Go } from '../../look';
import { PlaceHead } from '../../places/kit';
import { blockedPlace, placeOf } from '../places';
import { machineName, machineRawName } from '../where';
import type { HomeCounts } from './homeModel';
import { ReadNote } from './ReadNote';

/** The machines a task can go to now: the ready ones, and the EC2 Hives that are off (a task
 *  starts them; nothing starts an SSH machine). */
const free = (fleet: SwarmOutFleet | null, t: (k: string, o?: Record<string, unknown>) => string) =>
  (fleet?.hives ?? []).filter((h) => placeOf(h, t).tone === 'ok' || (h.status === 'stopped' && h.carrier !== 'ssh' && h.carrier !== 'agentcore'));

export function FirstLine({ counts, known, failed, stale = false, fleet, guided, onChats }: {
  counts: HomeCounts; known: boolean; failed: boolean;
  /** everything was read once, and the last read failed */
  stale?: boolean;
  fleet: SwarmOutFleet | null;
  /** there is nowhere to send a task yet: the setup guide says what to do */
  guided: boolean;
  /** go to the card of what runs in chats */
  onChats: () => void;
}) {
  const { t } = useTranslation();
  const { waiting, running, onHive, inChats, review, swarm, stopped, others } = counts;
  const rest = t(stale ? 'swarmOut.home.first.stale' : failed ? 'swarmOut.home.first.restUnread' : 'swarmOut.home.first.restReading');
  const behind = review + swarm;
  const title = waiting > 0 ? t('swarmOut.home.first.waits', { count: waiting })
    : running > 0 ? t(known ? 'swarmOut.home.first.runs' : 'swarmOut.home.first.runsOnly', { count: running })
      : !known ? t(failed ? 'swarmOut.home.first.unread' : 'swarmOut.home.first.reading')
        : behind > 0 ? t('swarmOut.home.first.back', { count: behind })
          : stopped > 0 ? t('swarmOut.home.first.stopped', { count: stopped }) : t('swarmOut.home.first.none');
  const parts: ReactNode[] = [];
  // while something waits the first line does not say how many run
  if (waiting > 0 && running > 0) parts.push(t('swarmOut.home.first.also', { count: running }));
  if (onHive > 0 && waiting === 0) parts.push(t('swarmOut.home.first.onHive', { count: onHive }));
  if (inChats > 0) parts.push(<Go down onClick={onChats} data-testid="sh-to-chats">{t('swarmOut.home.first.inChats', { count: inChats })}</Go>);
  if (review > 0) parts.push(t('swarmOut.home.first.review', { count: review }));
  if (swarm > 0) parts.push(t('swarmOut.home.first.swarm', { count: swarm }));
  // (said by the title when it is all there is and all was read)
  if (stopped > 0 && (!known || waiting > 0 || running > 0 || behind > 0)) parts.push(t('swarmOut.home.first.stopped', { count: stopped }));
  if (others > 0) parts.push(t('swarmOut.home.first.others', { count: others }));
  if (known && !guided && waiting + running + behind + stopped + others === 0) {
    const n = free(fleet, t).length;
    if (n > 0) parts.push(t('swarmOut.home.first.free', { count: n }));
    parts.push(t('swarmOut.home.first.sayIt'));
  }
  // the title is of a number, or a number stands here: what it does not have is said
  if (!known && (waiting > 0 || running > 0 || parts.length > 0)) parts.push(rest);
  return (
    <div className="sh-first" data-testid="sh-first" data-waiting={waiting} data-running={running} data-known={known || undefined}>
      <PlaceHead title={title}
        sub={parts.length > 0 && <span className="sh-parts">{parts.map((p, i) => <span key={i}>{p}</span>)}</span>} />
    </div>
  );
}

/** The machines that cannot take work, or not all of it: which, why, and the way to fix it. */
export function Machines({ fleet, failed, onAgain }: { fleet: SwarmOutFleet | null; failed: boolean; onAgain: () => void }) {
  const { t } = useTranslation();
  if (!fleet) return failed ? <ReadNote testid="so-fleet-failed" text={t('swarmOut.fleet.failed')} onAgain={onAgain} /> : null;
  const bad = fleet.hives.map((h) => ({ h, p: placeOf(h, t) })).filter((x) => blockedPlace(x.p));
  if (!bad.length) return null;
  return (
    <ul className="lk-card lk-rows sh-blocked" data-testid="sh-blocked">
      {bad.map(({ h, p }) => (
        <li key={h.name} className="lk-row" data-hue={p.tone === 'error' ? 'error' : 'soon'} data-tone={p.tone} data-testid="sh-blocked-place" data-name={machineName(h)}>
          <span className="lk-bar" aria-hidden />
          <span className="lk-say"><span title={machineRawName(h)}><b>{machineName(h)}</b> {p.tip}</span></span>
          <Go onClick={openSwarmOutSettings} aria-label={t('swarmOut.home.fixIt', { name: machineName(h) })}>{t('swarmOut.view.settings')}</Go>
        </li>
      ))}
    </ul>
  );
}
