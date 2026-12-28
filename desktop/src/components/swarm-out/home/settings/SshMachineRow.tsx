/**
 * SshMachineRow — one machine of the person's own, reached over SSH (a Cloud Desktop, a dev
 * box), running a Hive in a container the Host installed. The row says its state and its
 * facts, and a strip only when it needs something, with the one thing to do (renew its
 * certificate, update it, look at ssh's error). Opened: `ssh <host>` with copy and, on the
 * desktop, a new terminal of the App with it typed; the tasks it takes; its AWS identity when
 * it could not renew itself; its version; remove.
 *
 * Exports: SshMachineRow, SshControls
 */
import { useTranslation } from 'react-i18next';
import { hiveService, type SshMachine } from '../../../../services/hive';
import type { SwarmOutFleet } from '../../../../services/swarmOut';
import { isDesktop } from '../../../../services/tauri';
import { runInTerminal } from '../../../common/settingsEvents';
import { HiveBrains } from '../../../settings/HiveBrains';
import { TONE_VAR } from '../../tone';
import { machineName, machineNameWithRaw } from '../../where';
import { AliasName } from './AliasName';
import { certEndsSoon, clock, cpuMem, HOST_CERT_WARN_S, hostCertEnded, loadText, pidsDegradedText, PRIVATE_ONLY, SELF_EXPLAINED, sshCommand, sshTone, timeLeft } from './machineState';
import { barBtn, CommandBar, CopyButton, danger, Drawer, Fact, Facts, Field, link, MachineRow, muted, plainBtn, primaryBtn, ScrollIn, StateMark, Strip, StripRow, worse } from './parts';

/** The colour of the `ssh` in a command. */
const AGENT_COLOR = 'var(--line-judge)';

/** What the list holds for its rows (./SshMachines). */
export interface SshControls {
  now: number; busy: boolean; fleet: SwarmOutFleet | null;
  /** the rows that are open, and the one that asks before it is removed */
  open: Set<string>; confirm: string | null;
  setConfirm: (id: string | null) => void; toggle: (id: string) => void;
  /** run a command: one at a time, its refusal said on top, the list read again */
  act: (run: () => Promise<unknown>) => Promise<void>;
  load: () => Promise<void>;
  isExpired: (m: SshMachine) => boolean;
  /** a renewal was started here and its certificate has not shown yet */
  startedHere: (id: string) => boolean; startRenew: (m: SshMachine) => void; copiedId: string | null;
}

export function SshMachineRow({ m, c }: { m: SshMachine; c: SshControls }) {
  const { t } = useTranslation();
  const { now, busy, open, confirm, setConfirm, toggle, act, load, isExpired, startedHere, startRenew, copiedId } = c;
  const st = sshTone(m, now, t);
  const name = machineName(m);
  const isOpen = open.has(m.id) || confirm === m.id;
  const expired = isExpired(m);
  const soon = certEndsSoon(m, now);
  // no certificate file at all: put one there the way an ended one is renewed
  const missing = m.status === 'running' && m.blocked === 'cert_missing' && !expired;
  const hostEnd = m.host_cert_valid_until;
  const hostEnded = hostCertEnded(m, now);
  const hostSoon = !hostEnded && m.status === 'running' && m.reachable === true && typeof hostEnd === 'number'
    && hostEnd * 1000 > now && hostEnd * 1000 - now < HOST_CERT_WARN_S * 1000;
  // heading for PID exhaustion: its strip says why from its process table, or the word
  // alone when the table was not read (the state word and the tone come from `blocked`)
  const pidsBad = m.status === 'running' && (m.blocked === 'pid_exhaustion' || !!m.pids?.degraded);
  const unreachable = m.status === 'running' && m.reachable === false && !hostEnded && !expired
    && !(m.blocked && SELF_EXPLAINED.includes(m.blocked));
  // what the machine lacks, said in its own strip (no certificate file: the renew strip
  // says it, the drawer says why). A lapsed sign-in keeps only private tasks away, which
  // says nothing while the machine does not answer at all: the unreachable strip says it
  const blocked = m.status === 'running' && m.blocked && m.blocked !== 'pid_exhaustion' && m.blocked !== 'cert_missing'
    && !(unreachable && PRIVATE_ONLY.includes(m.blocked)) ? m.blocked : null;
  // ssh's own error, when no strip says the machine is unreachable (an ended certificate
  // or a blocked reason explains it): kept in the drawer, still readable
  const tunnelInDrawer = m.status === 'running' && m.reachable === false && !!m.tunnel_error && !unreachable;
  const attention = worse([
    m.status === 'error' && 'error',
    (hostEnded || hostSoon) && (hostEnded ? 'error' : 'attention'),
    (expired || missing || soon) && (expired ? 'error' : 'attention'),
    blocked && (PRIVATE_ONLY.includes(blocked) ? 'attention' : 'error'),
    pidsBad && 'error',
    unreachable && 'error',
  ]);
  const command = m.config.ssh_host ? sshCommand(m.config.ssh_host) : null;
  const spec = cpuMem(m.instance_type);
  const doing = loadText(m.name, c.fleet, t);
  const certTime = typeof m.cert_valid_until === 'number' ? clock(m.cert_valid_until) : null;
  return (
    <MachineRow testId="so-ssh-row" tone={st.tone} icon="dns" hue={2} name={name}
      title={<AliasName machine={m} carrier={t('swarmOut.board.ssh')} onSave={async (alias) => { await hiveService.setAlias(m.id, alias); await load(); }} />}
      state={<StateMark tone={st.tone} word={st.word} testId="so-ssh-state" />}
      bar={command && (
        <CommandBar actions={<>
          <CopyButton value={command} testId="so-ssh-copy" />
          {isDesktop() && (
            <button type="button" className={barBtn} data-testid="so-ssh-connect" onClick={() => runInTerminal(command, name)}>
              {t('swarmOut.page.connectInTerminal')} ↗</button>
          )}
        </>}>
          {/* `ssh <host>`: its first word takes the agent colour */}
          <span data-testid="so-ssh-command"><span style={{ color: AGENT_COLOR }}>{command.slice(0, 3)}</span>{command.slice(3)}</span>
        </CommandBar>
      )}
      facts={<Facts testId="so-ssh-facts">{[
        doing && <Fact key="load" text={doing} value={doing} testId="so-ssh-load" />,
        spec && <Fact key="spec" text={spec} value={spec} testId="so-ssh-facts-spec" />,
        typeof m.free_gb === 'number' && (
          <Fact key="free" text={t('swarmOut.page.factFree', { n: m.free_gb })} value={`${m.free_gb} GB`} warn={m.blocked === 'disk_full'} />),
        certTime && (
          <Fact key="cert" text={expired ? t('swarmOut.page.factCertEnded', { time: certTime }) : t('swarmOut.page.factCert', { time: certTime })}
            value={certTime} warn={expired || soon} testId="so-ssh-facts-cert" />),
      ]}</Facts>}
      attention={attention}
      strips={attention && <>
        {m.status === 'error' && (
          <Strip tone="error" testId="so-ssh-failed">
            <StripRow text={m.error_message || st.word} textTestId={m.error_message ? 'so-ssh-error' : undefined}>
              <button type="button" className={primaryBtn} disabled={busy} data-testid="so-ssh-retry"
                onClick={() => void act(() => hiveService.retrySsh(m.id))}>{t('common.button.retry')}</button>
            </StripRow>
          </Strip>
        )}
        {/* this computer cannot log in (its certificate ended), or will soon: it is renewed on
            this computer, and the list, read again while the machine is away, shows it back */}
        {(hostEnded || hostSoon) && (
          <Strip tone={hostEnded ? 'error' : 'attention'} testId="so-ssh-host-cert">
            <StripRow textTestId="so-ssh-host-cert-note" text={t(hostEnded ? 'swarmOut.ssh.hostCertEnded' : 'swarmOut.ssh.hostCertEnds', { time: clock(hostEnd as number) })} />
          </Strip>
        )}
        {/* its own certificate ended, ends within a few hours (with the time left), or is
            missing as a file: renewed the same way, from here */}
        {(expired || missing || soon) && (() => {
          const started = startedHere(m.id);
          const end = m.cert_valid_until as number;
          const left = !expired && !missing ? timeLeft(end, now, t) : '';
          return (
            <Strip tone={expired ? 'error' : 'attention'} testId="so-ssh-renew-box">
              <StripRow textTestId={expired ? 'so-ssh-renew' : missing ? 'so-ssh-cert-missing' : 'so-ssh-cert-soon'}
                text={expired ? t('swarmOut.ssh.renew') : missing ? t('swarmOut.ssh.certMissingRenew')
                  : t('swarmOut.ssh.certEnds', { time: clock(end), left })}>
                {m.config.ssh_host && <>
                  <button type="button" className={started ? plainBtn : primaryBtn}
                    data-testid="so-ssh-renew-go" title={sshCommand(m.config.ssh_host)} onClick={() => startRenew(m)}>
                    {!isDesktop() ? (copiedId === m.id ? t('swarmOut.setup.copied') : t('swarmOut.ssh.renewCopy'))
                      : t('swarmOut.ssh.openTerminal')}
                  </button>
                  {started && (
                    <button type="button" className={primaryBtn} data-testid="so-ssh-renew-check" onClick={() => void load()}>
                      {t('swarmOut.ssh.checkAgain')}</button>
                  )}
                </>}
              </StripRow>
              {started && <div className={`text-small ${muted}`} data-testid="so-ssh-renew-started">{missing ? t('swarmOut.ssh.renewStartedMissing') : t('swarmOut.ssh.renewStartedShell')}</div>}
            </Strip>
          );
        })()}
        {blocked && (
          // a lapsed sign-in still lets general tasks in: attention, not error
          <Strip tone={PRIVATE_ONLY.includes(blocked) ? 'attention' : 'error'} testId="so-ssh-blocked-strip">
            {/* a loop after a failed update: the version put back may be unable to run */}
            {blocked === 'crash_loop' && m.error_message && <StripRow textTestId="so-ssh-update-failed" text={m.error_message} />}
            <StripRow textTestId="so-ssh-blocked"
              text={blocked === 'disk_full' ? t('swarmOut.ssh.diskFullDetail', { free: m.free_gb ?? 0 })
                : blocked === 'cert_unreadable' ? t('swarmOut.ssh.certUnreadableDetail')
                  : blocked === 'signin_expired' ? t('swarmOut.ssh.signinExpiredDetail')
                    : t('swarmOut.ssh.crashLoopDetail', { count: m.restarts ?? 0 })}>
              {(blocked === 'disk_full' || blocked === 'crash_loop') && (
                // a full disk or a Hive in a restart loop: an update clears the Hive's build
                // cache first and puts a new container in place (a certificate is renewed on
                // the machine: no update helps)
                <button type="button" className={primaryBtn} disabled={busy} data-testid="so-ssh-update"
                  onClick={() => void act(() => hiveService.updateSsh(m.id))}>{t('swarmOut.ssh.updateNow')}</button>
              )}
            </StripRow>
          </Strip>
        )}
        {pidsBad && (
          <Strip tone="error" testId="so-ssh-pids-strip">
            <StripRow textTestId="so-hive-pids-degraded" text={m.pids?.degraded ? pidsDegradedText(m.pids, t) : t('swarmOut.pids.degradedNote')} />
          </Strip>
        )}
        {unreachable && (
          <Strip tone="error" testId="so-ssh-unreachable">
            <StripRow textTestId="so-ssh-tunnel"
              text={m.tunnel_error ? t('swarmOut.page.sshUnreachableWhy', { why: m.tunnel_error }) : t('swarmOut.page.sshUnreachable')} />
            {/* its Hive is silent, not its connection, after an update that failed: the
                version put back may be unable to run, so why, and the update again */}
            {!m.tunnel_error && m.error_message && (
              <StripRow textTestId="so-ssh-update-failed" text={m.error_message}>
                <button type="button" className={primaryBtn} disabled={busy} data-testid="so-ssh-update"
                  onClick={() => void act(() => hiveService.updateSsh(m.id))}>{t('swarmOut.ssh.updateNow')}</button>
              </StripRow>
            )}
          </Strip>
        )}
      </>}
      open={isOpen} toggleTestId="so-ssh-toggle"
      // closing a drawer a confirm holds open drops the confirm (else the toggle looks dead)
      onToggle={() => { if (isOpen && confirm === m.id) setConfirm(null); toggle(m.id); }}
      brains={m.status === 'running' ? <HiveBrains instanceId={m.id} summary /> : null}
      drawer={
        <Drawer testId="so-ssh-detail">
          {m.status === 'running' && m.blocked === 'cert_missing' && (
            <p className={`m-0 break-words ${muted}`} data-testid="so-ssh-blocked">{t('swarmOut.ssh.certMissingDetail')}</p>)}
          {tunnelInDrawer && <p className="m-0 break-words font-mono" style={{ color: TONE_VAR.error }} data-testid="so-ssh-tunnel">{m.tunnel_error}</p>}
          {m.status === 'running' && m.error_message && <p className={`m-0 break-words ${muted}`}>{m.error_message}</p>}
          <Field label={t('swarmOut.page.tasks')}>
            <div className="flex flex-col gap-1.5">
              <label className="inline-flex items-center gap-2" title={t('swarmOut.ssh.reachesPrivate')}>
                <input type="checkbox" checked={m.config.reaches_private !== false} disabled={busy} data-testid="so-ssh-private"
                  onChange={(ev) => void act(() => hiveService.setSshOptions(m.id, { reaches_private: ev.target.checked }))} />
                {t('swarmOut.page.taskPrivate')}
              </label>
              <label className="inline-flex items-center gap-2" title={t('swarmOut.ssh.generalTasks')}>
                <input type="checkbox" checked={m.config.general_tasks !== false} disabled={busy} data-testid="so-ssh-general"
                  onChange={(ev) => void act(() => hiveService.setSshOptions(m.id, { general_tasks: ev.target.checked }))} />
                {t('swarmOut.page.taskGeneral')}
              </label>
            </div>
          </Field>
          {/* its own AWS identity renews itself: said only when it did not */}
          {(m.config.renew_error || (typeof m.config.not_after === 'number' && m.config.not_after * 1000 <= now)) && (
            <Field label={t('swarmOut.page.identity')}>
              <span className="flex flex-col gap-1">
                {typeof m.config.not_after === 'number' && m.config.not_after * 1000 <= now && (
                  <span style={{ color: TONE_VAR.error }} data-testid="so-ssh-aws-identity">{t('swarmOut.ssh.identityExpired')}</span>
                )}
                {m.config.renew_error && (
                  <span className="break-words" style={{ color: TONE_VAR.attention }} data-testid="so-ssh-renew-error">{t('swarmOut.ssh.renewFailed', { why: m.config.renew_error })}</span>
                )}
              </span>
            </Field>
          )}
          <Field label={t('swarmOut.settings.version')}>
            <span data-testid="so-ssh-version">{[m.version, t('swarmOut.settings.autoUpdate')].filter(Boolean).join(' · ')}</span>
          </Field>
          <div className="flex flex-wrap items-center gap-3 pt-1">
            <button type="button" className={danger} disabled={busy} data-testid="so-ssh-delete"
              onClick={() => setConfirm(m.id)}>{t('swarmOut.page.removeSsh')}</button>
            {confirm === m.id && (
              <ScrollIn testId="so-ssh-delete-confirm">
                <span className="text-[var(--color-text-secondary)]">{t('swarmOut.ssh.deleteNote', { name: machineNameWithRaw(m) })}</span>
                <button type="button" className="btn-sm btn-danger disabled:opacity-50" disabled={busy} data-testid="so-ssh-delete-go"
                  onClick={() => void act(() => hiveService.removeSsh(m.id))}>{t('swarmOut.settings.delete')}</button>
                <button type="button" className={link} onClick={() => setConfirm(null)}>{t('swarmOut.setup.cancel')}</button>
              </ScrollIn>
            )}
          </div>
        </Drawer>
      } />
  );
}
