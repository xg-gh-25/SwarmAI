/**
 * Ec2Row — one resident Hive on EC2: its state and facts, a strip when it is broken, does not
 * answer or runs out of processes (with retry, start, restart or delete), and opened its
 * address, its Brains, how long it keeps running, who can sign in, the app key, its version, and
 * its commands: restart, rename, delete. Restart is stop then start (the person's routes): the one way out of a Hive that
 * hangs while it holds a run, which the agent's restart refuses.
 *
 * Exports: Ec2Row, Ec2Controls
 */
import { useTranslation } from 'react-i18next';
import { useLater } from '../../../../hooks/useCopied';
import { problemOf } from '../../../../services/awsAccount';
import { hiveService, type HiveInstance } from '../../../../services/hive';
import type { SwarmOutFleet } from '../../../../services/swarmOut';
import { openExternal } from '../../../../utils/openExternal';
import { HiveBrains } from '../../../settings/HiveBrains';
import { HiveAccess, HiveRotateKey, hiveUrl, retryPrompt } from '../../../settings/hiveComponents';
import { Act, Fact } from '../../../look';
import { IDLE_MINUTES, idlePolicyLabel } from '../../idlePolicy';
import { machineName, machineNameWithRaw, machineRawName } from '../../where';
import { loadText, pidsDegradedText, residentTone } from './machineState';
import { Commands, CopyButton, Facts, MachineRow, RowFact, ScrollIn, StateTag, Strip, StripRow, worse } from './parts';
import { useRename } from './rename';

export type Confirm = { id: string; what: 'delete' | 'retry' | 'restart' } | null;

/** What the page holds for its rows (../SettingsView). */
export interface Ec2Controls {
  fleet: SwarmOutFleet | null; busy: boolean;
  /** the idle stop a machine without its own has, minutes; null: not read */
  idle: number | null;
  /** the rows the person opened or closed; every row starts closed */
  opened: Map<string, boolean>; toggle: (id: string, now: boolean) => void;
  confirm: Confirm; setConfirm: (c: Confirm) => void;
  act: (run: () => Promise<unknown>) => Promise<void>;
  setError: (e: string | null) => void; load: () => Promise<void>; reloadHives: () => Promise<void>;
}

export function Ec2Row({ h, c }: { h: HiveInstance; c: Ec2Controls }) {
  const { t } = useTranslation();
  const { fleet, busy, idle, opened, toggle, confirm, setConfirm, act, setError, load } = c;
  const later = useLater();
  const st = residentTone(h, fleet, t);
  const doing = loadText(h.name, fleet, t);
  const word = st.word ?? t('swarmOut.fleet.unreachable');
  const broken = h.status === 'error' || h.status === 'failed';
  const unreachable = st.word === null;
  const raw = machineRawName(h);
  // a delete or restart started from a strip opens the row, where it is asked about
  const isOpen = (opened.get(h.id) ?? false) || (confirm?.id === h.id && confirm.what !== 'retry');
  const policy = idlePolicyLabel(t, h.idleStopEffective);
  const own = h.idleStopMinutes ?? null;
  // an own value set outside the choices (through the API) is still shown as set
  const choices = own != null && own > 0 && !IDLE_MINUTES.includes(own) ? [...IDLE_MINUTES, own].sort((a, b) => a - b) : IDLE_MINUTES;
  const url = hiveUrl(h);
  const pids = fleet?.hives.find((x) => x.name === h.name)?.pids ?? null;
  const fleetRow = fleet?.hives.find((x) => x.name === h.name);
  // heading for PID exhaustion (the fleet's `blocked`, which gives the state word), with
  // its numbers when the fleet read its process table
  const pidsBad = h.status === 'running' && (fleetRow?.blocked === 'pid_exhaustion' || !!pids?.degraded);
  const attention = worse([broken && 'error', unreachable && 'error', pidsBad && 'error']);
  const rename = useRename(h, async (alias) => { await hiveService.setAlias(h.id, alias); await c.reloadHives(); });
  const asks = (what: NonNullable<Confirm>['what']) => confirm?.id === h.id && confirm.what === what;
  const cancel = <Act small onClick={() => setConfirm(null)}>{t('swarmOut.setup.cancel')}</Act>;
  return (
    <MachineRow testId="so-hive-row" tone={st.tone} icon="cloud" hue={0} machine={h}
      state={<StateTag tone={st.tone} word={word} testId="so-hive-state" />}
      facts={<Facts testId="so-hive-facts">{[
        // said once: not when it is the name the person gave it
        machineName(h) !== t('swarmOut.board.ec2') && <RowFact key="kind" text={t('swarmOut.board.ec2')} />,
        doing && <RowFact key="load" text={doing} testId="so-hive-load" />,
        h.instanceType && <RowFact key="type" text={h.instanceType} />,
        h.region && <RowFact key="region" text={h.region} />,
        policy && <RowFact key="policy" text={policy} testId="so-hive-idle-policy" />,
      ]}</Facts>}
      attention={attention}
      strips={attention && <>
        {broken && (
          // why it is broken, and the way back: a machine that still exists is started
          // (everything on it stays); one that does not is built again
          <Strip tone="error" testId="so-hive-failed">
            <StripRow text={h.errorMessage || word} textTestId={h.errorMessage ? 'so-hive-error' : undefined}>
              {h.ec2InstanceId ? (
                <Act small icon="play_arrow" disabled={busy} data-testid="so-hive-start" title={t('swarmOut.settings.startNote')}
                  onClick={() => { void act(() => hiveService.startInstance(h.id)); later(() => void load(), 1500); }}>{t('swarmOut.settings.start')}</Act>
              ) : (
                <Act small icon="replay" disabled={busy} data-testid="so-hive-retry" onClick={() => setConfirm({ id: h.id, what: 'retry' })}>{t('common.button.retry')}</Act>
              )}
              <Act small danger icon="delete" disabled={busy} data-testid="so-hive-fail-delete" onClick={() => setConfirm({ id: h.id, what: 'delete' })}>{t('swarmOut.settings.delete')}</Act>
            </StripRow>
            {asks('retry') && (
              <ScrollIn testId="so-hive-retry-confirm" text={retryPrompt(h)} onCancel={() => setConfirm(null)}>
                <Act small main icon="replay" disabled={busy} data-testid="so-hive-retry-go" onClick={() => void act(() => hiveService.retryInstance(h.id))}>{t('swarmOut.setup.retryConfirm')}</Act>
                {cancel}
              </ScrollIn>
            )}
          </Strip>
        )}
        {unreachable && (
          <Strip tone="error" testId="so-hive-unreachable">
            <StripRow text={t('swarmOut.page.hiveUnreachable')}>
              <Act small icon="restart_alt" disabled={busy} data-testid="so-hive-fail-restart" onClick={() => setConfirm({ id: h.id, what: 'restart' })}>{t('swarmOut.settings.restart')}</Act>
            </StripRow>
          </Strip>
        )}
        {pidsBad && (
          <Strip tone="error" testId="so-hive-pids-strip">
            <StripRow textTestId="so-hive-pids-degraded" text={pids?.degraded ? pidsDegradedText(pids, t) : t('swarmOut.pids.degradedNote')} />
          </Strip>
        )}
      </>}
      open={isOpen} toggleTestId="so-hive-toggle"
      // closing a row a question holds open drops the question (else the row looks dead); the
      // retry question stands under the row, open or not, and stays
      onToggle={() => { if (isOpen && confirm?.id === h.id && confirm.what !== 'retry') setConfirm(null); toggle(h.id, isOpen); }}>
      <div data-testid="so-hive-detail">
        <dl>
          {url && (
            <Fact label={t('swarmOut.page.address')}>
              <span className="sh-mono" data-testid="so-hive-url">{url}</span>
              <CopyButton value={url} label={t('swarmOut.page.copyAddress')} testId="so-hive-url-copy" />
              <Act small out data-testid="so-hive-url-open" onClick={() => void openExternal(url).catch((err) => setError(problemOf(err).message))}>{t('swarmOut.page.open')}</Act>
            </Fact>
          )}
          {h.status === 'running' && <Fact label={t('swarmOut.page.brains')}><HiveBrains instanceId={h.id} /></Fact>}
          <Fact label={t('swarmOut.page.keepRunning')}>
            {/* its own idle stop: only a machine the Host stops when idle has one */}
            {h.idleStopSettable ? (
              <span data-testid="so-hive-idle-row">
                <select className="sh-input" value={own == null ? 'default' : String(own)} disabled={busy} data-testid="so-hive-idle"
                  aria-label={t('swarmOut.settings.idle')}
                  onChange={(ev) => { const v = ev.target.value; void act(() => hiveService.setIdleStop(h.id, v === 'default' ? null : Number(v))); }}>
                  <option value="0">{t('swarmOut.settings.alwaysOn')}</option>
                  {choices.map((m) => <option key={m} value={String(m)}>{idlePolicyLabel(t, m)}</option>)}
                  <option value="default">{idle === null ? t('swarmOut.settings.idleDefaultPlain') : t('swarmOut.settings.idleDefaultChoice', { what: idlePolicyLabel(t, idle) })}</option>
                </select>
              </span>
            ) : <span>{policy ?? t('swarmOut.settings.alwaysOn')}</span>}
          </Fact>
          <Fact label={t('swarmOut.page.access')}><div className="sh-whole" data-testid="so-hive-login"><HiveAccess instance={h} /></div></Fact>
          {h.status === 'running' && <Fact label={t('swarmOut.page.appKey')}><HiveRotateKey instance={h} /></Fact>}
          <Fact label={t('swarmOut.settings.version')}>
            <span data-testid="so-hive-version">{[h.version, t('swarmOut.settings.autoUpdate')].filter(Boolean).join(' · ')}</span>
          </Fact>
          {raw && <Fact label={t('swarmOut.page.ownName')}><span className="sh-mono" data-testid="so-machine-raw">{raw}</span></Fact>}
        </dl>
        <Commands asked={<>
          {rename.field}
          {asks('restart') && (
            <ScrollIn testId="so-hive-restart-confirm" text={t('swarmOut.settings.restartNote')} onCancel={() => setConfirm(null)}>
              <Act small main icon="restart_alt" disabled={busy} data-testid="so-hive-restart-go"
                onClick={() => void act(async () => { await hiveService.stopInstance(h.id); await hiveService.startInstance(h.id); })}>{t('swarmOut.settings.restart')}</Act>
              {cancel}
            </ScrollIn>
          )}
          {asks('delete') && (
            <ScrollIn testId="so-hive-delete-confirm" text={t('swarmOut.settings.deleteNote', { name: machineNameWithRaw(h) })} onCancel={() => setConfirm(null)}>
              <Act small danger icon="delete" disabled={busy} data-testid="so-hive-delete-go" onClick={() => void act(() => hiveService.deleteInstance(h.id))}>{t('swarmOut.settings.delete')}</Act>
              {cancel}
            </ScrollIn>
          )}
        </>}>
          <Act small icon="restart_alt" disabled={busy || h.status !== 'running'} data-testid="so-hive-restart"
            title={t(h.status === 'running' ? 'swarmOut.settings.restartNote' : 'swarmOut.settings.restartOff')} onClick={() => setConfirm({ id: h.id, what: 'restart' })}>
            {t('swarmOut.settings.restart')}</Act>
          {rename.button}
          <Act small danger icon="delete" disabled={busy} data-testid="so-hive-delete" onClick={() => setConfirm({ id: h.id, what: 'delete' })}>{t('swarmOut.page.deleteHive')}</Act>
        </Commands>
      </div>
    </MachineRow>
  );
}
