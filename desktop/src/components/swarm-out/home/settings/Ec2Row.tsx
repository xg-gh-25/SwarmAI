/**
 * Ec2Row — one resident Hive on EC2: its state and facts, a strip when it is broken, does not
 * answer or runs out of processes (with retry, start, restart or delete), and opened its
 * address, its Brains, how long it keeps running, who can sign in, the app key, its version
 * and delete. Restart is stop then start (the person's routes): the one way out of a Hive that
 * hangs while it holds a run, which the agent's restart refuses.
 *
 * Exports: Ec2Row, Ec2Controls
 */
import { useTranslation } from 'react-i18next';
import { problemOf } from '../../../../services/awsAccount';
import { hiveService, type HiveInstance } from '../../../../services/hive';
import type { SwarmOutFleet } from '../../../../services/swarmOut';
import { openExternal } from '../../../../utils/openExternal';
import { HiveBrains } from '../../../settings/HiveBrains';
import { HiveAccess, HiveRotateKey, hiveUrl, retryPrompt } from '../../../settings/hiveComponents';
import { IDLE_MINUTES, idlePolicyLabel } from '../../idlePolicy';
import { machineName, machineNameWithRaw } from '../../where';
import { AliasName } from './AliasName';
import { loadText, pidsDegradedText, residentTone } from './machineState';
import { barBtn, CommandBar, CopyButton, danger, Drawer, Fact, Facts, Field, link, MachineRow, primaryBtn, quiet, ScrollIn, select, StateMark, Strip, StripRow, worse } from './parts';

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
  const st = residentTone(h, fleet, t);
  const doing = loadText(h.name, fleet, t);
  const word = st.word ?? t('swarmOut.fleet.unreachable');
  const broken = h.status === 'error' || h.status === 'failed';
  const unreachable = st.word === null;
  const name = machineName(h);
  // a delete or restart started from a strip opens the drawer, where it is confirmed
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
  return (
    <MachineRow testId="so-hive-row" tone={st.tone} icon="cloud" hue={0} name={name}
      title={<AliasName machine={h} carrier={t('swarmOut.board.ec2')} onSave={async (alias) => { await hiveService.setAlias(h.id, alias); await c.reloadHives(); }} />}
      state={<StateMark tone={st.tone} word={word} testId="so-hive-state" />}
      bar={url && (
        <CommandBar actions={<>
          <CopyButton value={url} testId="so-hive-url-copy" />
          <button type="button" className={barBtn} data-testid="so-hive-url-open"
            onClick={() => void openExternal(url).catch((err) => setError(problemOf(err).message))}>{t('swarmOut.page.open')} ↗</button>
        </>}>
          <span data-testid="so-hive-url">{url}</span>
        </CommandBar>
      )}
      facts={<Facts testId="so-hive-facts">{[
        doing && <Fact key="load" text={doing} value={doing} testId="so-hive-load" />,
        h.instanceType && <Fact key="type" text={h.instanceType} value={h.instanceType} />,
        h.region && <Fact key="region" text={h.region} value={h.region} />,
        policy && <Fact key="policy" text={policy} value={policy} testId="so-hive-idle-policy" />,
      ]}</Facts>}
      attention={attention}
      strips={attention && <>
        {broken && (
          // why it is broken, and the way back: a machine that still exists is started
          // (everything on it stays); one that does not is built again
          <Strip tone="error" testId="so-hive-failed">
            <StripRow text={h.errorMessage || word} textTestId={h.errorMessage ? 'so-hive-error' : undefined}>
              {h.ec2InstanceId ? (
                <button type="button" className={primaryBtn} disabled={busy} data-testid="so-hive-start"
                  title={t('swarmOut.settings.startNote')}
                  onClick={() => { void act(() => hiveService.startInstance(h.id)); window.setTimeout(() => void load(), 1500); }}>
                  {t('swarmOut.settings.start')}</button>
              ) : (
                <button type="button" className={primaryBtn} disabled={busy} data-testid="so-hive-retry"
                  onClick={() => setConfirm({ id: h.id, what: 'retry' })}>{t('common.button.retry')}</button>
              )}
              <button type="button" className={`text-small ${danger}`} disabled={busy} data-testid="so-hive-fail-delete"
                onClick={() => setConfirm({ id: h.id, what: 'delete' })}>{t('swarmOut.settings.delete')}</button>
            </StripRow>
            {confirm?.id === h.id && confirm.what === 'retry' && (
              <ScrollIn testId="so-hive-retry-confirm">
                <span className="text-[var(--color-text-secondary)] whitespace-pre-line">{retryPrompt(h)}</span>
                <button type="button" className={primaryBtn} disabled={busy} data-testid="so-hive-retry-go"
                  onClick={() => void act(() => hiveService.retryInstance(h.id))}>{t('swarmOut.setup.retryConfirm')}</button>
                <button type="button" className={link} onClick={() => setConfirm(null)}>{t('swarmOut.setup.cancel')}</button>
              </ScrollIn>
            )}
          </Strip>
        )}
        {unreachable && (
          <Strip tone="error" testId="so-hive-unreachable">
            <StripRow text={t('swarmOut.page.hiveUnreachable')}>
              <button type="button" className={primaryBtn} disabled={busy} data-testid="so-hive-fail-restart"
                onClick={() => setConfirm({ id: h.id, what: 'restart' })}>{t('swarmOut.settings.restart')}</button>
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
      // closing a drawer a confirm holds open drops the confirm (else the toggle looks dead)
      onToggle={() => { if (isOpen && confirm?.id === h.id) setConfirm(null); toggle(h.id, isOpen); }}
      brains={h.status === 'running' ? <HiveBrains instanceId={h.id} summary /> : null}
      drawer={
        <Drawer testId="so-hive-detail">
          <Field label={t('swarmOut.page.keepRunning')} testId={h.idleStopSettable ? 'so-hive-idle-row' : undefined}>
            <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1">
              {/* its own idle stop: only a machine the Host stops when idle has one */}
              {h.idleStopSettable ? (
                <select className={select} value={own == null ? 'default' : String(own)} disabled={busy} data-testid="so-hive-idle"
                  aria-label={t('swarmOut.settings.idle')}
                  onChange={(ev) => { const v = ev.target.value; void act(() => hiveService.setIdleStop(h.id, v === 'default' ? null : Number(v))); }}>
                  <option value="0">{t('swarmOut.settings.alwaysOn')}</option>
                  {choices.map((m) => <option key={m} value={String(m)}>{idlePolicyLabel(t, m)}</option>)}
                  <option value="default">{idle === null ? t('swarmOut.settings.idleDefaultPlain') : t('swarmOut.settings.idleDefaultChoice', { what: idlePolicyLabel(t, idle) })}</option>
                </select>
              ) : <span>{policy ?? t('swarmOut.settings.alwaysOn')}</span>}
              {confirm?.id === h.id && confirm.what === 'restart' ? (
                <ScrollIn testId="so-hive-restart-confirm">
                  <span className="text-[var(--color-text-secondary)]">{t('swarmOut.settings.restartNote')}</span>
                  <button type="button" className={primaryBtn} disabled={busy} data-testid="so-hive-restart-go"
                    onClick={() => void act(async () => { await hiveService.stopInstance(h.id); await hiveService.startInstance(h.id); })}>
                    {t('swarmOut.settings.restart')}</button>
                  <button type="button" className={link} onClick={() => setConfirm(null)}>{t('swarmOut.setup.cancel')}</button>
                </ScrollIn>
              ) : (
                <button type="button" className={quiet} disabled={busy || h.status !== 'running'} data-testid="so-hive-restart"
                  title={t('swarmOut.settings.restartNote')} onClick={() => setConfirm({ id: h.id, what: 'restart' })}>
                  {t('swarmOut.settings.restart')}</button>
              )}
            </span>
          </Field>
          <Field label={t('swarmOut.page.access')} testId="so-hive-login"><HiveAccess instance={h} extras={false} /></Field>
          {h.status === 'running' && <Field label={t('swarmOut.page.appKey')}><HiveRotateKey instance={h} /></Field>}
          <Field label={t('swarmOut.settings.version')}>
            <span data-testid="so-hive-version">{[h.version, t('swarmOut.settings.autoUpdate')].filter(Boolean).join(' · ')}</span>
          </Field>
          <div className="flex flex-wrap items-center gap-3 pt-1">
            <button type="button" className={danger} disabled={busy} data-testid="so-hive-delete"
              onClick={() => setConfirm({ id: h.id, what: 'delete' })}>{t('swarmOut.page.deleteHive')}</button>
            {confirm?.id === h.id && confirm.what === 'delete' && (
              <ScrollIn testId="so-hive-delete-confirm">
                <span className="text-[var(--color-text-secondary)]">{t('swarmOut.settings.deleteNote', { name: machineNameWithRaw(h) })}</span>
                <button type="button" className="btn-sm btn-danger disabled:opacity-50" disabled={busy} data-testid="so-hive-delete-go"
                  onClick={() => void act(() => hiveService.deleteInstance(h.id))}>{t('swarmOut.settings.delete')}</button>
                <button type="button" className={link} onClick={() => setConfirm(null)}>{t('swarmOut.setup.cancel')}</button>
              </ScrollIn>
            )}
          </div>
        </Drawer>
      } />
  );
}
