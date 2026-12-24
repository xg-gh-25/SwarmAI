/**
 * SwarmOutWelcome — the Swarm Out tab's own empty state (the Swarm Out welcome /
 * new-session design, ① and ②).
 *
 * It answers one question: what can I do here. The fleet, what waits on the person
 * and the runs are on the dashboard to the left; this side repeats none of them.
 *
 * - Three starters (ChatStarter, shared with the app's welcome screen). A click puts the sentence into the input, after anything already
 *   typed, and never sends it: the person finishes it and sends.
 * - With no running Hive the dispatch starter becomes the one notice: why nothing can
 *   be dispatched, and a button that opens the Hive card. Asking about results and
 *   breaking an idea into tasks need no Hive, so those two stay.
 * - The four steps a dispatch goes through, in one line.
 *
 * The fleet is read from /api/swarm-out/fleet every 30 s, only while shown (this module
 * loads no locale module itself: TabView imports it).
 */
import { useEffect, useState } from 'react';
import { openSwarmOutSettings } from '../common/settingsEvents';
import { useTranslation } from 'react-i18next';
import { ChatStarter } from '../../pages/chat/components/ChatStarter';
import { swarmOutService, type SwarmOutFleet } from '../../services/swarmOut';

const FLEET_POLL_MS = 30_000;

/** The fleet while shown; the last answer is kept when a read fails. */
function useFleetWhileShown(hidden: boolean): SwarmOutFleet | null {
  const [fleet, setFleet] = useState<SwarmOutFleet | null>(null);
  useEffect(() => {
    if (hidden) return undefined;
    let alive = true;
    const load = () => { swarmOutService.fleet().then((f) => { if (alive) setFleet(f); }).catch(() => {}); };
    load();
    const id = window.setInterval(load, FLEET_POLL_MS);
    return () => { alive = false; window.clearInterval(id); };
  }, [hidden]);
  return fleet;
}

/** Hive statuses that take a task now or by being started (a dispatch starts a stopped
 *  one), and Elastic Workers statuses that take one (ready, or updating back to ready). */
const EC2_TAKES = new Set(['running', 'stopped', 'stopping', 'starting', 'updating']);
const ELASTIC_TAKES = new Set(['ready', 'upgrading']);
/** an SSH machine takes a task while it runs (the Host never starts or stops it; it only
 *  starts its stopped Hive again: 'restarting') */
const SSH_TAKES = new Set(['running', 'updating', 'restarting']);

/** Whether there is anywhere to send a task: a Hive that runs or can be started, or
 *  Elastic Workers that is ready. Nothing waits on the person to start a machine. */
export function canDispatch(fleet: SwarmOutFleet | null): boolean | null {
  if (!fleet) return null;
  return fleet.hives.some((h) => (h.carrier === 'agentcore' ? ELASTIC_TAKES : h.carrier === 'ssh' ? SSH_TAKES : EC2_TAKES).has(h.status));
}

export function SwarmOutWelcome({ hidden = false }: { hidden?: boolean }) {
  const { t } = useTranslation();
  const fleet = useFleetWhileShown(hidden);
  const can = canDispatch(fleet);
  const steps = [t('swarmOut.welcome.step1'), t('swarmOut.welcome.step2'), t('swarmOut.welcome.step3'), t('swarmOut.welcome.step4')];
  return (
    <div className="flex flex-col h-full chat-scroll-gutter" data-testid="swarm-out-welcome">
      <div className="chat-column flex flex-col pt-[34px] pb-4">
        <div className="w-10 h-10 rounded-[11px] flex items-center justify-center mb-3 text-[var(--color-brand)]"
          style={{ background: 'color-mix(in srgb, var(--color-brand) 16%, transparent)' }} aria-hidden>
          <span className="material-symbols-outlined icon-lg">hive</span>
        </div>
        <h2 className="m-0 text-[22px] font-semibold tracking-[-0.01em] text-[var(--color-text)]">{t('needYou.source.swarm_out')}</h2>
        <p className="mt-1 mb-[22px] text-[14px] text-[var(--color-text-secondary)]">{t('swarmOut.welcome.why')}</p>
        <div className="grid gap-2">
          {can === false ? (
            <div className="flex items-center gap-3 px-3.5 py-3 rounded-[10px] border" data-testid="swarm-out-welcome-nohive"
              style={{ borderColor: 'color-mix(in srgb, var(--color-status-warning) 45%, var(--color-border))',
                background: 'color-mix(in srgb, var(--color-status-warning) 8%, transparent)' }}>
              <div className="flex-1 min-w-0">
                <div className="text-[13.5px] font-medium text-[var(--color-text)]">{t('swarmOut.welcome.noHive')}</div>
                <div className="text-[12px] text-[var(--color-text-muted)]">{t('swarmOut.welcome.noHiveNone')}</div>
              </div>
              <button type="button" onClick={openSwarmOutSettings} data-testid="swarm-out-welcome-open-hive"
                className="btn-md bg-[var(--color-text)] text-[var(--color-bg)] font-semibold">
                {t('swarmOut.welcome.openSettings')}
              </button>
            </div>
          ) : (
            <ChatStarter icon="north_east" text={t('swarmOut.welcome.dispatch')} hint={t('swarmOut.welcome.dispatchHint')}
              strong testId="swarm-out-start-dispatch" />
          )}
          <ChatStarter icon="schedule" text={t('swarmOut.welcome.results')} testId="swarm-out-start-results" />
          <ChatStarter icon="call_split" text={t('swarmOut.welcome.breakDown')} testId="swarm-out-start-break" />
        </div>
        <div className="mt-[22px] flex flex-wrap items-center gap-y-1 text-[12px] text-[var(--color-text-muted)]" data-testid="swarm-out-welcome-steps">
          {steps.map((s, i) => (
            <span key={s} className="whitespace-nowrap">
              {i > 0 && <span className="mx-2 text-[var(--color-text-dim)]" aria-hidden>→</span>}{s}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
