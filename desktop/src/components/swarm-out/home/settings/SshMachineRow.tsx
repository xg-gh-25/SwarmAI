/**
 * SshMachineRow — one machine of the person's own, reached over SSH (a Cloud Desktop, a dev
 * box), running a Hive in a container the Host installed. The row says its state and its
 * facts, and a strip only when it needs something, with the one thing to do (renew its
 * certificate, update it, look at ssh's error). Opened: `ssh <host>` with copy and, on the
 * desktop, a new terminal of the App with it typed; its Brains; the tasks it takes; its AWS
 * identity when it could not renew itself; its size and version; rename and remove.
 *
 * Exports: SshMachineRow, SshControls
 */
import { useTranslation } from 'react-i18next';
import { hiveService, type SshMachine } from '../../../../services/hive';
import type { SwarmOutFleet } from '../../../../services/swarmOut';
import { isDesktop } from '../../../../services/tauri';
import { runInTerminal } from '../../../common/settingsEvents';
import { HiveBrains } from '../../../settings/HiveBrains';
import { Act, Fact, Switch } from '../../../look';
import { machineName, machineNameWithRaw, machineRawName } from '../../where';
import { certEndsSoon, clock, cpuMem, HOST_CERT_WARN_S, hostCertEnded, loadText, pidsDegradedText, PRIVATE_ONLY, SELF_EXPLAINED, sshCommand, sshTone, timeLeft } from './machineState';
import { Commands, CopyButton, Facts, MachineRow, RowFact, ScrollIn, StateTag, Strip, StripRow, worse } from './parts';
import { useRename } from './rename';

/** What the list holds for its rows (./SshMachines). */
export interface SshControls {
  now: number; busy: boolean; fleet: SwarmOutFleet | null;
  /** the rows that are open, and the one that asks before it is removed */
  open: Set<string>; confirm: string | null;
  setConfirm: (id: string | null) => void; toggle: (id: string) => void;
  /** run a command: one at a time, its refusal said on top, the list read again */
  act: (run: () => Promise<unknown>) => Promise<void>;
  /** remove the machine, and say what could not be cleared */
  remove: (m: SshMachine) => Promise<void>;
  load: () => Promise<void>;
  isExpired: (m: SshMachine) => boolean;
  /** a renewal was started here and its certificate has not shown yet */
  startedHere: (id: string) => boolean; startRenew: (m: SshMachine) => void; copiedId: string | null;
}

export function SshMachineRow({ m, c }: { m: SshMachine; c: SshControls }) {
  const { t } = useTranslation();
  const { now, busy, open, confirm, setConfirm, toggle, act, remove, load, isExpired, startedHere, startRenew, copiedId } = c;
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
  const raw = machineRawName(m);
  const identityEnded = typeof m.config.not_after === 'number' && m.config.not_after * 1000 <= now;
  const rename = useRename(m, async (alias) => { await hiveService.setAlias(m.id, alias); await load(); });
  const certTime = typeof m.cert_valid_until === 'number' ? clock(m.cert_valid_until) : null;
  return (
    <MachineRow testId="so-ssh-row" tone={st.tone} icon="dns" hue={2} machine={m}
      state={<StateTag tone={st.tone} word={st.word} testId="so-ssh-state" />}
      facts={<Facts testId="so-ssh-facts">{[
        name !== t('swarmOut.board.ssh') && <RowFact key="kind" text={t('swarmOut.board.ssh')} />,
        doing && <RowFact key="load" text={doing} testId="so-ssh-load" />,
        typeof m.free_gb === 'number' && <RowFact key="free" text={t('swarmOut.page.factFree', { n: m.free_gb })} warn={m.blocked === 'disk_full'} />,
        certTime && <RowFact key="cert" text={t(expired ? 'swarmOut.page.factCertEnded' : 'swarmOut.page.factCert', { time: certTime })} warn={expired || soon} testId="so-ssh-facts-cert" />,
      ]}</Facts>}
      attention={attention}
      strips={attention && <>
        {m.status === 'error' && (
          <Strip tone="error" testId="so-ssh-failed">
            <StripRow text={m.error_message || st.word} textTestId={m.error_message ? 'so-ssh-error' : undefined}>
              <Act small icon="replay" disabled={busy} data-testid="so-ssh-retry" onClick={() => void act(() => hiveService.retrySsh(m.id))}>{t('common.button.retry')}</Act>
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
                text={m.renews_itself ? t('swarmOut.ssh.renewsItself') : expired ? t('swarmOut.ssh.renew') : missing ? t('swarmOut.ssh.certMissingRenew')
                  : t('swarmOut.ssh.certEnds', { time: clock(end), left })}>
                {m.config.ssh_host && !m.renews_itself && <>
                  <Act small icon={isDesktop() ? 'terminal' : 'content_copy'} data-testid="so-ssh-renew-go" title={sshCommand(m.config.ssh_host)} onClick={() => startRenew(m)}>
                    {!isDesktop() ? (copiedId === m.id ? t('swarmOut.setup.copied') : t('swarmOut.ssh.renewCopy'))
                      : t('swarmOut.ssh.openTerminal')}
                  </Act>
                  {started && (
                    <Act small icon="refresh" data-testid="so-ssh-renew-check" onClick={() => void load()}>{t('swarmOut.ssh.checkAgain')}</Act>
                  )}
                </>}
              </StripRow>
              {started && <div className="sh-note" data-testid="so-ssh-renew-started">{missing ? t('swarmOut.ssh.renewStartedMissing') : t('swarmOut.ssh.renewStartedShell')}</div>}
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
                <Act small icon="system_update_alt" disabled={busy} data-testid="so-ssh-update" onClick={() => void act(() => hiveService.updateSsh(m.id))}>{t('swarmOut.ssh.updateNow')}</Act>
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
                <Act small icon="system_update_alt" disabled={busy} data-testid="so-ssh-update" onClick={() => void act(() => hiveService.updateSsh(m.id))}>{t('swarmOut.ssh.updateNow')}</Act>
              </StripRow>
            )}
          </Strip>
        )}
      </>}
      open={isOpen} toggleTestId="so-ssh-toggle"
      // closing a row a question holds open drops the question (else the row looks dead)
      onToggle={() => { if (isOpen && confirm === m.id) setConfirm(null); toggle(m.id); }}>
      <div data-testid="so-ssh-detail">
        {m.status === 'running' && m.blocked === 'cert_missing' && <p className="sh-note" data-testid="so-ssh-blocked">{t('swarmOut.ssh.certMissingDetail')}</p>}
        {tunnelInDrawer && <p className="sh-note sh-mono" data-tone="error" data-testid="so-ssh-tunnel">{m.tunnel_error}</p>}
        {m.status === 'running' && m.error_message && <p className="sh-note">{m.error_message}</p>}
        <dl>
          {command && (
            <Fact label={t('swarmOut.page.address')}>
              <span className="sh-mono" data-testid="so-ssh-command">{command}</span>
              <CopyButton value={command} label={t('swarmOut.page.copyCommand')} testId="so-ssh-copy" />
              {isDesktop() && <Act small icon="terminal" data-testid="so-ssh-connect" onClick={() => runInTerminal(command, name)}>{t('swarmOut.page.connectInTerminal')}</Act>}
            </Fact>
          )}
          {m.status === 'running' && <Fact label={t('swarmOut.page.brains')}><HiveBrains instanceId={m.id} /></Fact>}
          <Fact label={t('swarmOut.page.tasks')}>
            {([['private', 'taskPrivate', 'reachesPrivate', 'reaches_private'], ['general', 'taskGeneral', 'generalTasks', 'general_tasks']] as const).map(([id, name_, why, option]) => {
              const on = m.config[option] !== false;
              return (
                <label key={id} className="sh-takes" title={t(`swarmOut.ssh.${why}`)}>{t(`swarmOut.page.${name_}`)}
                  <Switch on={on} aria-label={t(`swarmOut.page.${name_}`)} disabled={busy} data-testid={`so-ssh-${id}`} onClick={() => void act(() => hiveService.setSshOptions(m.id, { [option]: !on }))} />
                </label>
              );
            })}
          </Fact>
          {/* its own AWS identity renews itself: said only when it did not */}
          {(m.config.renew_error || identityEnded) && (
            <Fact label={t('swarmOut.page.identity')}>
              <span className="sh-whole">
                {identityEnded && <span className="sh-line" data-tone="error" data-testid="so-ssh-aws-identity">{t('swarmOut.ssh.identityExpired')}</span>}
                {m.config.renew_error && <span className="sh-line" data-tone="soon" data-testid="so-ssh-renew-error">{t('swarmOut.ssh.renewFailed', { why: m.config.renew_error })}</span>}
              </span>
            </Fact>
          )}
          {spec && <Fact label={t('swarmOut.page.spec')}><span data-testid="so-ssh-facts-spec">{spec}</span></Fact>}
          <Fact label={t('swarmOut.settings.version')}>
            <span data-testid="so-ssh-version">{[m.version, t('swarmOut.settings.autoUpdate')].filter(Boolean).join(' · ')}</span>
          </Fact>
          {raw && <Fact label={t('swarmOut.page.ownName')}><span className="sh-mono" data-testid="so-machine-raw">{raw}</span></Fact>}
        </dl>
        <Commands asked={<>
          {rename.field}
          {confirm === m.id && (
            <ScrollIn testId="so-ssh-delete-confirm" text={t('swarmOut.ssh.deleteNote', { name: machineNameWithRaw(m) })} onCancel={() => setConfirm(null)}>
              <Act small danger icon="link_off" disabled={busy} data-testid="so-ssh-delete-go" onClick={() => void remove(m)}>{t('swarmOut.page.remove')}</Act>
              <Act small onClick={() => setConfirm(null)}>{t('swarmOut.setup.cancel')}</Act>
            </ScrollIn>
          )}
        </>}>
          {rename.button}
          <Act small danger icon="link_off" disabled={busy} data-testid="so-ssh-delete" onClick={() => setConfirm(m.id)}>{t('swarmOut.page.removeSsh')}</Act>
        </Commands>
      </div>
    </MachineRow>
  );
}
