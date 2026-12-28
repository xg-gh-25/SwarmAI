/**
 * SettingsView — the Settings view of Swarm Out: the one place for where tasks run (contract
 * docs/design/2026-12-28-swarm-out-and-settings.md). It holds what the person decides;
 * starting, stopping, updating and keeping Elastic Workers on standby happen by themselves
 * (core/hive_idle, the standby loop). Top to bottom:
 *  - whether work can run and on what, and "Add a machine" (settings/AddMachine);
 *  - Elastic Workers (settings/ElasticRow), then every machine as a row that opens in place:
 *    the Hives on EC2 (settings/Ec2Row) and the person's own over SSH (settings/SshMachines);
 *  - the AWS account in one line, with the way to change it (settings/AccountLine);
 *  - the Hives in other accounts (desktop only).
 * What it reads is settings/data. A refusal of any action is said on top.
 *
 * Exports: SettingsView
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { problemOf, type AwsAccountView } from '../../../services/awsAccount';
import { hiveAccountView, type SshMachine } from '../../../services/hive';
import type { SwarmOutFleet } from '../../../services/swarmOut';
import { isDesktop } from '../../../services/tauri';
import { PlaceHead } from '../../places/kit';
import { AccountCard, AddAccountDialog, DeployHiveDialog } from '../../settings/hiveComponents';
import { TONE_VAR } from '../tone';
import { reducedMotion } from './grow';
import { AccountLine } from './settings/AccountLine';
import { AddMachine, type AddMode } from './settings/AddMachine';
import { last, useSettingsData } from './settings/data';
import { Ec2Row, type Confirm, type Ec2Controls } from './settings/Ec2Row';
import { ElasticRow, elasticReady } from './settings/ElasticRow';
import { machineCounts } from './settings/machineState';
import { Compact, link, muted } from './settings/parts';
import { SshMachinesSection } from './settings/SshMachines';

/** Can work run now, and on what. A stopped EC2 Hive counts as able: a task starts it. What
 *  needs the person is the one coloured part. It never says "nothing" on a guess: while a part
 *  it counts is unread it is being read, and when a read failed and nothing known can take work
 *  it says it could not read, not that nothing can. */
function Verdict({ checking, unreadable, part, elastic, counts, children }: {
  /** something on the page could not be read (again) */
  part: boolean;
  /** beside it: the way to read again what could not be */
  children?: ReactNode;
  checking: boolean; unreadable: boolean; elastic: boolean; counts: { ready: number; off: number; broken: number };
}) {
  const { t } = useTranslation();
  const can = elastic || counts.ready > 0 || counts.off > 0;
  if (checking) return <span data-testid="so-verdict" data-state="checking">{t('swarmOut.loading')}</span>;
  if (unreadable && !can) return <span data-testid="so-verdict" data-state="unreadable">{t('swarmOut.page.unreadable')} {children}</span>;
  const parts: ReactNode[] = [];
  if (elastic && counts.ready > 0) parts.push(t('swarmOut.page.elasticAnd', { count: counts.ready }));
  else if (elastic) parts.push(t('swarmOut.page.elasticReady'));
  else if (counts.ready > 0) parts.push(t('swarmOut.page.machinesReady', { count: counts.ready }));
  if (counts.off > 0) parts.push(t('swarmOut.page.off', { count: counts.off }));
  if (counts.broken > 0) parts.push(<span style={{ color: TONE_VAR.error }}>{t('swarmOut.page.broken', { count: counts.broken })}</span>);
  if (!can && counts.broken === 0) parts.push(t('swarmOut.page.noneHint'));
  if (part) parts.push(<span data-testid="so-verdict-part">{t('swarmOut.page.partUnread')}</span>);
  return (
    <span data-testid="so-verdict" data-state={can ? 'can' : 'none'}>
      <span style={can ? undefined : { color: TONE_VAR.attention }}>{t(can ? 'swarmOut.page.canRun' : 'swarmOut.page.none')}</span>
      {parts.map((p, i) => <span key={i}> · {p}</span>)} {children}
    </span>
  );
}

export function SettingsView({ fleet = null, onConnected, compact = false }: {
  fleet?: SwarmOutFleet | null;
  /** the panel is narrow */
  compact?: boolean;
  /** the account was connected or changed here (the Runs view follows it) */
  onConnected?: (view: AwsAccountView) => void;
}) {
  const { t } = useTranslation();
  const data = useSettingsData();
  const { view, elastic, instances, accounts, idle, read, load, reloadHives } = data;
  const [ssh, setSsh] = useState<{ list: SshMachine[] | null; failed: boolean }>({ list: last.machines, failed: false });
  const onMachines = useCallback((list: SshMachine[] | null, failed: boolean) => setSsh({ list, failed }), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const errorRef = useRef<HTMLDivElement>(null);
  useEffect(() => { if (error) errorRef.current?.scrollIntoView?.({ block: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth' }); }, [error]);
  // rows the person opened (id -> open). Kept as a choice: a poll changing a row's tone never
  // closes it under the person (and with it a one-time password on screen)
  const [opened, setOpened] = useState<Map<string, boolean>>(new Map());
  const [confirm, setConfirm] = useState<Confirm>(null);
  const [addMode, setAddMode] = useState<AddMode>(null);
  const [addingAccount, setAddingAccount] = useState(false);
  const [deployLegacy, setDeployLegacy] = useState(false);
  const addRef = useRef<HTMLButtonElement>(null);
  const closeAdd = () => { setAddMode(null); addRef.current?.focus(); };

  const act = async (run: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await run(); setConfirm(null); } catch (e) { setError(problemOf(e).message); }
    finally { setBusy(false); void load(); }
  };
  const swarmaiMode = !!view?.hive && view.hive.state !== 'unavailable';
  const legacy = hiveAccountView(accounts);
  const others = legacy.swarmai ? legacy.shown.filter((a) => a.role !== 'swarmai') : legacy.shown;
  const ec2 = instances.filter((i) => i.status !== 'deleted');
  const sshList = ssh.list ?? [];
  const sshUnread = ssh.list === null && !ssh.failed;
  // a part the answer counts is not read yet: a list, or a running machine's first probe
  const unread = Object.values(read).includes(false) || ssh.failed;
  const [again, setAgain] = useState(0);
  const checking = read.hives === undefined || read.elastic === undefined || sshUnread
    || (!ssh.failed && sshList.some((m) => m.status === 'running' && m.reachable == null));
  // read again on demand: the button says so while it does, and when nothing is left to read
  // again it is gone and the focus is on the head
  const [retrying, setRetrying] = useState(false);
  const retry = async () => { if (retrying) return; setRetrying(true); setAgain((n) => n + 1); await load(); setRetrying(false); };
  const root = useRef<HTMLDivElement>(null);
  const offered = unread && !checking;
  useEffect(() => {
    if (offered || again === 0 || (document.activeElement && document.activeElement !== document.body)) return;
    root.current?.querySelector<HTMLElement>('[data-testid="place-title"]')?.focus({ preventScroll: true });
  }, [offered, again]);
  const rows: Ec2Controls = { fleet, busy, idle, opened, toggle: (id, now) => setOpened((s) => new Map(s).set(id, !now)),
    confirm, setConfirm, act, setError, load, reloadHives };
  return (
    <Compact.Provider value={compact}>
    <div ref={root} className="sh-settings" data-testid="swarm-out-settings" data-compact={compact || undefined}>
      <PlaceHead title={t('swarmOut.view.settings')} sub={<Verdict checking={checking} unreadable={read.hives === false || read.elastic === false || ssh.failed} part={unread}
        elastic={elasticReady(elastic)} counts={machineCounts(ec2, sshList, fleet, Date.now(), t)}>
        {offered && <button type="button" className="bt-link" aria-busy={retrying || undefined} onClick={() => void retry()} data-testid="so-settings-again">{t(retrying ? 'swarmOut.loading' : 'swarmOut.hiveTab.tryAgain')}</button>}</Verdict>}>
        <button type="button" className="btn-md btn-secondary" ref={addRef} disabled={busy} aria-expanded={addMode !== null} data-testid="so-machine-add"
          onClick={() => setAddMode((m) => (m ? null : 'choose'))}>{t('swarmOut.home.addMachine')}</button>
      </PlaceHead>
      {/* what failed: every action here is one click away from this line */}
      {error && (
        <div ref={errorRef} className="bt-stop" data-tone="error" role="alert" data-testid="so-settings-error">
          <span>{error}</span>
          <button type="button" className="bt-link" onClick={() => setError(null)}>{t('swarmOut.setup.dismiss')}</button>
        </div>
      )}
      {(addMode === 'choose' || addMode === 'ec2') && (
        <AddMachine data={data} mode={addMode} onMode={setAddMode} onClose={closeAdd} onLegacy={() => setDeployLegacy(true)} busy={busy} act={act} />
      )}

      <section data-testid="so-set-elastic">
        <h3 className="sh-zone">{t('swarmOut.page.elasticSection')}</h3>
        <ElasticRow elastic={elastic} unread={read.elastic === false} accounts={accounts} deployable={legacy.deployable}
          severalAccounts={!swarmaiMode && legacy.deployable.length > 1} busy={busy} act={act} />
      </section>

      <section data-testid="so-set-hives">
        <h3 className="sh-zone">{t('swarmOut.page.machines')}</h3>
        <div className="sh-machines" data-testid="so-hive-list">
          {ec2.length === 0 && (read.hives !== true || sshUnread || (!ssh.failed && sshList.length === 0 && addMode !== 'ssh')) && (
            <p className={`text-body ${muted}`} data-testid="so-hives-none">
              {read.hives === undefined || (read.hives && sshUnread) ? t('swarmOut.loading')
                : read.hives ? t('swarmOut.page.noMachines') : t('swarmOut.setup.hivesUnreadable')}
            </p>
          )}
          {ec2.map((h) => <Ec2Row key={h.id} h={h} c={rows} />)}
          <SshMachinesSection onError={setError} onMachines={onMachines} fleet={fleet} again={again}
            adding={addMode === 'ssh'} onAddingChange={(v) => { if (v) setAddMode('ssh'); else closeAdd(); }} />
        </div>
      </section>

      <section>
        <h3 className="sh-zone">{t('swarmOut.page.awsAccount')}</h3>
        <AccountLine view={view} onView={(v) => { data.keepView(v); onConnected?.(v); void load(); }} failed={read.account === false} />
      </section>

      {isDesktop() && (others.length > 0 || legacy.canAdd) && (
        <section data-testid="so-set-other-accounts">
          <h3 className="sh-zone">{legacy.swarmai ? t('settings.awsAccount.otherHives') : t('settings.awsAccount.hiveAccounts')}
            {legacy.canAdd && <button type="button" className={`text-small ${link}`} onClick={() => setAddingAccount(true)}>{t('settings.awsAccount.addHiveAccount')}</button>}</h3>
          <div className="flex flex-col gap-2">
            {others.length === 0 ? <p className={`m-0 text-body ${muted}`} data-testid="so-accounts-none">
              {t(read.accounts ? 'settings.awsAccount.noHiveAccounts' : read.accounts === false ? 'swarmOut.page.accountsUnread' : 'swarmOut.loading')}</p>
              : others.map((a) => <AccountCard key={a.id} account={a} onDelete={() => void load()} />)}
          </div>
        </section>
      )}

      {deployLegacy && (
        <DeployHiveDialog accounts={legacy.deployable} onClose={() => { setDeployLegacy(false); closeAdd(); }}
          onDeployed={() => { setDeployLegacy(false); closeAdd(); void load(); }} />
      )}
      {addingAccount && <AddAccountDialog onClose={() => setAddingAccount(false)} onSaved={() => { setAddingAccount(false); void load(); }} />}
    </div>
    </Compact.Provider>
  );
}
