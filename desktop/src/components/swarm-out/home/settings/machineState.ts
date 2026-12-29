/**
 * machineState — what a machine's record says about it, for the Settings view: its tone and
 * its word, why it takes no task, how long its certificates last, the command that reaches it,
 * and how many machines can take work. Pure.
 *
 * Exports: CHANGING, residentTone, sshTone, machineCounts, pidsDegradedText, hostCertEnded,
 *   certEndsSoon, timeLeft, loadText, clock, sshCommand, cpuMem, HOST_CERT_WARN_S, CERT_SOON_S,
 *   PRIVATE_ONLY, SELF_EXPLAINED
 */
import type { HiveInstance, SshMachine } from '../../../../services/hive';
import type { HivePids, SwarmOutFleet } from '../../../../services/swarmOut';
import { hiveStatusLabel } from '../../live';
import type { Tone } from '../../tone';

/** a machine on its way from one state to another: read again until it is there */
export const CHANGING = ['pending', 'provisioning', 'installing', 'deleting', 'updating', 'starting', 'stopping', 'restarting'];

/** A resident Hive's tone: its record's state, and for a running one whether the panel's
 *  fleet poll reached it and whether its process table is heading for PID exhaustion. */
export function residentTone(h: HiveInstance, fleet: SwarmOutFleet | null, t: (k: string, o?: Record<string, unknown>) => string): { tone: Tone; word: string | null } {
  if (h.status === 'error' || h.status === 'failed') return { tone: 'error', word: hiveStatusLabel(h.status) };
  if (h.status !== 'running') return { tone: CHANGING.includes(h.status) ? 'attention' : 'unknown', word: hiveStatusLabel(h.status) };
  const f = fleet?.hives.find((x) => x.name === h.name);
  // up but not answering: its word is "cannot be reached" (null here, said by the caller)
  if (f && f.reachable === false) return { tone: 'error', word: null };
  if (f?.blocked === 'pid_exhaustion') return { tone: 'error', word: t('swarmOut.pids.degraded') };
  if (f?.saturated) return { tone: 'attention', word: hiveStatusLabel(h.status) };
  // ready is said of one that answered; until the poll has asked it, its record's own word
  return { tone: 'ok', word: f?.reachable ? t('swarmOut.page.ready') : hiveStatusLabel(h.status) };
}

type T = (k: string, o?: Record<string, unknown>) => string;
const num = (n: number) => n.toLocaleString();

/** Why a degraded Hive takes no new task, with its numbers and what Swarm does about it;
 *  '' when it is not degraded. */
export function pidsDegradedText(p: HivePids, t: T): string {
  if (!p.degraded) return '';
  const why = p.degraded === 'zombies_growing'
    ? t('swarmOut.pids.zombiesGrowing', {
      zombies: num(p.zombies),
      rate: p.zombies_per_h != null && p.zombies_per_h > 0 ? t('swarmOut.pids.rate', { n: num(Math.round(p.zombies_per_h)) }) : '',
    })
    : t('swarmOut.pids.runningOut', {
      used: num(p.in_use), limit: p.limit != null ? num(p.limit) : '?',
      left: p.hours_left != null ? t('swarmOut.pids.left', { h: p.hours_left }) : '',
    });
  return `${why} ${p.recycle_again_at == null ? t('swarmOut.pids.willRestart')
    : t('swarmOut.pids.spent', { count: p.recycles, time: clock(p.recycle_again_at) })}`;
}

/** ssh's own words when it refused this computer's login (key or certificate not accepted). */
const LOGIN_REFUSED = /permission denied|publickey|certificate/i;

/** This computer's own SSH certificate (the one ssh logs in to the machine with) has ended,
 *  the machine does not answer, and ssh says the login was refused: why it disconnected, and
 *  what to renew. Any other outage (the Hive down, a network error) is not blamed on it, and
 *  neither is a machine not probed yet: a computer may hold an unrelated old certificate. */
export const hostCertEnded = (m: SshMachine, now: number) =>
  m.status === 'running' && m.reachable === false && LOGIN_REFUSED.test(m.tunnel_error ?? '')
  && typeof m.host_cert_valid_until === 'number' && m.host_cert_valid_until * 1000 <= now;

/** How long before this computer's certificate ends its card says so. */
export const HOST_CERT_WARN_S = 3600;
/** How long before the machine's own SSH certificate ends its card says so (a strip, and its
 *  certificate fact in amber), with the time left,
 *  so it is renewed before its tasks lose git (a sign-in certificate lasts some 10-20 hours;
 *  backend core/carriers/ssh CERT_WARN_S, the last hour, is when Needs You says it too while a
 *  task runs there). */
export const CERT_SOON_S = 3 * 3600;

/** The machine's own SSH certificate ends within CERT_SOON_S (and has not ended). */
export const certEndsSoon = (m: SshMachine, now: number) =>
  m.status === 'running' && !m.renews_itself && typeof m.cert_valid_until === 'number'
  && m.cert_valid_until * 1000 > now && m.cert_valid_until * 1000 - now < CERT_SOON_S * 1000;

/** The time left until *end* (Unix seconds) in words: "2 h 5 min", or "40 min" under an hour
 *  (at least 1 min). */
export function timeLeft(end: number, now: number, t: (k: string, o?: Record<string, unknown>) => string): string {
  const min = Math.max(1, Math.floor((end * 1000 - now) / 60_000));
  if (min < 60) return t('swarmOut.ssh.leftMinutes', { m: min });
  return min % 60 ? t('swarmOut.ssh.leftHours', { h: Math.floor(min / 60), m: min % 60 })
    : t('swarmOut.ssh.leftHoursOnly', { h: min / 60 });
}

/** The reasons that keep only private and named tasks away (backend core/carriers/ssh
 *  PRIVATE_ONLY): a lapsed sign-in, no SSH certificate file. General tasks still go there. */
export const PRIVATE_ONLY: ReadonlyArray<SshMachine['blocked']> = ['signin_expired', 'cert_missing'];

/** An SSH machine's tone and state word (design 2026-11-24-swarm-out-ssh-machine §8). */
export function sshTone(m: SshMachine, now: number, t: (k: string, o?: Record<string, unknown>) => string): { tone: Tone; word: string } {
  if (m.status === 'error' || m.status === 'failed') return { tone: 'error', word: hiveStatusLabel(m.status) };
  if (m.status !== 'running') return { tone: CHANGING.includes(m.status) ? 'attention' : 'unknown', word: hiveStatusLabel(m.status) };
  // what the machine itself lacks (the Host's look at it over SSH): it says why its Hive does
  // not answer, and a nearly full disk takes no task even while the Hive answers
  if (m.blocked === 'disk_full') return { tone: 'error', word: t('swarmOut.ssh.diskFull') };
  if (m.blocked === 'crash_loop') return { tone: 'error', word: t('swarmOut.ssh.crashLoop') };
  if (m.blocked === 'pid_exhaustion') return { tone: 'error', word: t('swarmOut.pids.degraded') };
  if (typeof m.cert_valid_until === 'number' && m.cert_valid_until * 1000 <= now) return { tone: 'error', word: t('swarmOut.ssh.certExpired') };
  if (m.blocked === 'cert_unreadable') return { tone: 'error', word: t('swarmOut.ssh.certUnreadable') };
  // the sign-in its private tasks need lapsed there: general tasks still go to it
  if (m.blocked === 'signin_expired' && m.reachable !== false) return { tone: 'attention', word: t('swarmOut.ssh.signinExpired') };
  // no SSH certificate file there: it can clone no internal repository, general tasks still go
  if (m.blocked === 'cert_missing' && m.reachable !== false) return { tone: 'attention', word: t('swarmOut.ssh.certMissing') };
  // this computer cannot log in: its own certificate ended (only said while the machine does
  // not answer: a computer may hold an unrelated old certificate)
  if (hostCertEnded(m, now)) return { tone: 'error', word: t('swarmOut.ssh.hostCertExpired') };
  if (m.reachable === false) return { tone: 'error', word: t('swarmOut.fleet.unreachable') };
  // its certificate ends within a few hours (CERT_SOON_S): still taking tasks, to be renewed soon
  if (m.reachable && certEndsSoon(m, now)) return { tone: 'attention', word: t('swarmOut.page.ready') };
  return m.reachable ? { tone: 'ok', word: t('swarmOut.page.ready') } : { tone: 'unknown', word: hiveStatusLabel(m.status) };
}

/** "13:33", or "11/25 13:33" when not today, local time. */
export const clock = (s: number) => {
  const d = new Date(s * 1000);
  const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  return d.toDateString() === new Date().toDateString() ? hm : `${d.getMonth() + 1}/${d.getDate()} ${hm}`;
};

/** One shell word: kept as it is when it holds only safe characters, else single-quoted. */
const shellWord = (s: string) => (/^[A-Za-z0-9@%_+=:,./-]+$/.test(s) ? s : `'${s.replace(/'/g, `'\\''`)}'`);

/** The command that opens a shell on an SSH machine from this computer's terminal: where its
 *  certificate is renewed too, with whatever sign-in the person's organisation uses there. */
export const sshCommand = (host: string): string => `ssh ${shellWord(host)}`;

/** CPU and memory from an SSH machine's description from its install ("x86_64 · 4 vCPU ·
 *  15 GB" → "4 vCPU · 15 GB"); the whole description when it names neither; null for none. */
export function cpuMem(desc: string | null | undefined): string | null {
  if (!desc || desc === 'ssh') return null;
  const parts = desc.split('·').map((p) => p.trim()).filter(Boolean);
  const sized = parts.filter((p) => /\b(v?cpus?|cores?|[kmgt]i?b)\b/i.test(p));
  return (sized.length ? sized : parts).join(' · ') || null;
}

/** The blocked reasons that say by themselves why a machine does not answer: an unreachable
 *  strip next to theirs would only repeat it. */
export const SELF_EXPLAINED: ReadonlyArray<SshMachine['blocked']> = ['disk_full', 'crash_loop', 'cert_unreadable', 'pid_exhaustion'];

/** How many places can take work now, counted from what the page already read. */
export function machineCounts(ec2: HiveInstance[], ssh: SshMachine[], fleet: SwarmOutFleet | null, now: number,
  t: (k: string, o?: Record<string, unknown>) => string): { ready: number; off: number; broken: number } {
  let ready = 0; let off = 0; let broken = 0;
  for (const h of ec2) {
    const { tone } = residentTone(h, fleet, t);
    if (tone === 'error') broken += 1;
    else if (h.status === 'running') ready += 1;
    else if (h.status === 'stopped') off += 1;
  }
  for (const m of ssh) {
    const { tone } = sshTone(m, now, t);
    if (tone === 'error') broken += 1;
    // answering and not blocked: it takes work, also while its certificate ends within the hour
    else if (m.status === 'running' && m.reachable === true) ready += 1;
    // a stopped SSH machine is not started by a task (unlike an EC2 Hive): it counts nowhere
  }
  return { ready, off, broken };
}

/** What runs on a machine now, as the fleet's last look at it said ("2 running · Memory in use
 *  40%", its memory alone while nothing runs, or that a new task queues); null while it is off, silent or not read. */
export function loadText(name: string, fleet: SwarmOutFleet | null, t: T): string | null {
  const f = fleet?.hives.find((x) => x.name === name);
  if (!f || f.status !== 'running' || !f.reachable) return null;
  const count = { count: f.streaming ?? 0 };
  if (f.saturated) return t(f.memory_percent == null ? 'swarmOut.fleet.busy' : 'swarmOut.fleet.full', count);
  return [f.streaming || f.memory_percent == null ? t('swarmOut.fleet.used', count) : null, f.memory_percent != null ? t('swarmOut.fleet.memory', { percent: Math.round(f.memory_percent) }) : null].filter(Boolean).join(' · ');
}
