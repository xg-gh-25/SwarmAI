/**
 * A place in the fleet as the Swarm Out header and the idle hero show it: its tone and its
 * state in words. The one rule for "can this place take a task" (./tone.hiveTone, and the
 * reasons an SSH machine or a Hive takes none): ``ok`` ready, ``attention`` or ``error``
 * when it cannot take a task (or not every task), ``unknown`` when it is stopped or on its
 * way up or down (a stopped Hive starts by itself when needed). Pure.
 */
import type { SwarmOutFleetHive } from '../../services/swarmOut';
import { hiveStatusLabel } from './live';
import { hiveTone, type Tone } from './tone';

export interface Place { tone: Tone; tip: string }

/** A place that cannot take a task: amber or red. */
export const blockedPlace = (p: Place): boolean => p.tone === 'error' || p.tone === 'attention';

export function placeOf(h: SwarmOutFleetHive, t: (k: string, o?: Record<string, unknown>) => string): Place {
  if (h.carrier === 'agentcore') {
    return { tone: h.status === 'ready' ? 'ok' : h.status === 'failed' ? 'error' : 'attention',
      tip: t(`swarmOut.fleet.elastic.${h.status}`, { defaultValue: h.status }) };
  }
  // any Hive whose process table is heading for PID exhaustion (backend core/hive_pids), and an
  // SSH machine whose disk is nearly full, whose Hive restarts in a loop or whose certificate
  // cannot be read, takes no task: the panel's settings say what to do
  if (h.status === 'running' && h.blocked === 'pid_exhaustion') return { tone: 'error', tip: t('swarmOut.pids.degraded') };
  // its sign-in for private work lapsed: it still takes general tasks, so attention, not error
  if (h.carrier === 'ssh' && h.status === 'running' && h.blocked === 'signin_expired') {
    return { tone: 'attention', tip: t('swarmOut.ssh.signinExpired') };
  }
  // no SSH certificate file there: no internal work, general tasks still go to it
  if (h.carrier === 'ssh' && h.status === 'running' && h.blocked === 'cert_missing') {
    return { tone: 'attention', tip: t('swarmOut.ssh.certMissing') };
  }
  if (h.carrier === 'ssh' && h.status === 'running' && h.blocked) {
    return { tone: 'error', tip: t(h.blocked === 'disk_full' ? 'swarmOut.ssh.diskFull'
      : h.blocked === 'cert_unreadable' ? 'swarmOut.ssh.certUnreadable' : 'swarmOut.ssh.crashLoop') };
  }
  // an SSH machine whose SSH certificate ended takes no new task: the person renews it there
  if (h.carrier === 'ssh' && h.status === 'running' && typeof h.cert_valid_until === 'number'
      && h.cert_valid_until * 1000 <= Date.now()) {
    return { tone: 'error', tip: t('swarmOut.ssh.certExpired') };
  }
  const count = { count: h.streaming ?? 0 };
  const tip = h.status !== 'running' ? `${hiveStatusLabel(h.status)}${h.status === 'stopped' ? t('swarmOut.fleet.startsWhenNeeded') : ''}`
    : !h.reachable ? t('swarmOut.fleet.unreachable')
      : h.saturated ? t(h.memory_percent == null ? 'swarmOut.fleet.busy' : 'swarmOut.fleet.full', count)
        : [t('swarmOut.fleet.used', count), h.memory_percent != null ? t('swarmOut.fleet.memory', { percent: Math.round(h.memory_percent) }) : null].filter(Boolean).join(' · ');
  return { tone: hiveTone(h), tip };
}
