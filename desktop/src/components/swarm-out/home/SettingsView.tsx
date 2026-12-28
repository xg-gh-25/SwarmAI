/**
 * SettingsView — the Settings view of Swarm Out: the one place for where tasks run (contract
 * docs/design/2026-12-28-swarm-out-and-settings.md). It holds what the person decides;
 * starting, stopping, updating and keeping Elastic Workers on standby happen by themselves
 * (core/hive_idle, the standby loop). Top to bottom:
 *  - whether work can run and on what, and "Add a machine", the page's main button
 *    (settings/AddMachine);
 *  - Elastic Workers, the tinted card (settings/ElasticRow), then every machine as a row that
 *    opens in place: the Hives on EC2 (settings/Ec2Row) and the person's own over SSH
 *    (settings/SshMachines);
 *  - the AWS account as one setting, with the way to change it (settings/AccountLine);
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
import { Act, Section } from '../../look';
import { AccountCard, AddAccountDialog, DeployHiveDialog } from '../../settings/hiveComponents';
import { reducedMotion } from './grow';
import { AccountLine } from './settings/AccountLine';
import { AddMachine, type AddMode } from './settings/AddMachine';
import { last, useSettingsData } from './settings/data';
import { Ec2Row, type Confirm, type Ec2Controls } from './settings/Ec2Row';
import { ElasticRow, elasticReady } from './settings/ElasticRow';
import { machineCounts } from './settings/machineState';
import { SshMachinesSection } from './settings/SshMachines';

/** Whether work can run now, said as the view's first line, and on what under it. While something
 *  it counts is unread it is being read, and when a read failed and nothing known can take work
 *  it says it could not read, not that nothing can. */
function Verdict({ checking, unreadable, part, elastic, counts, again, children }: {
  /** something on the page could not be read (again) */
  part: boolean;
  /** the way to read again what could not be */
  again?: ReactNode;
  /** beside it: the page's own button */
  children?: ReactNode;
  checking: boolean; unreadable: boolean; elastic: boolean; counts: { ready: number; off: number; broken: number };
}) {
  const { t } = useTranslation();
  const can = elastic || counts.ready > 0 || counts.off > 0;
  const state = checking ? 'checking' : unreadable && !can ? 'unreadable' : can ? 'can' : 'none';
  const parts: ReactNode[] = [];
  if (state === 'unreadable') parts.push(t('swarmOut.page.readsAgain'));
  if (state === 'can' || state === 'none') {
    if (elastic && counts.ready > 0) parts.push(t('swarmOut.page.elasticAnd', { count: counts.ready }));
    else if (elastic) parts.push(t('swarmOut.page.elasticReady'));
    else if (counts.ready > 0) parts.push(t('swarmOut.page.machinesReady', { count: counts.ready }));
    if (counts.off > 0) parts.push(t('swarmOut.page.off', { count: counts.off }));
    if (counts.broken > 0) parts.push(<span data-tone="error">{t('swarmOut.page.broken', { count: counts.broken })}</span>);
    if (!can && counts.broken === 0) parts.push(t('swarmOut.page.noneHint'));
    if (part) parts.push(<span data-testid="so-verdict-part">{t('swarmOut.page.partUnread')}</span>);
  }
  const title = { checking: 'swarmOut.page.checking', unreadable: 'swarmOut.page.unreadable', can: 'swarmOut.page.canRun', none: 'swarmOut.page.none' } as const;
  return (
    <div data-testid="so-verdict" data-state={state}>
      <PlaceHead title={t(title[state])}
        sub={(parts.length > 0 || again) && <span className="sh-parts" data-testid="so-verdict-parts">{[...parts, again].filter(Boolean).map((p, i) => <span key={i}>{p}</span>)}</span>}>
        {children}
      </PlaceHead>
    </div>
  );
}

export function SettingsView({ fleet = null, onConnected }: {
  fleet?: SwarmOutFleet | null;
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
  // the button may still be disabled by what was just asked for: the focus waits for it, and
  // is not taken from what the person went on to meanwhile
  const [closed, setClosed] = useState(0);
  const closeAdd = () => { setAddMode(null); setClosed((n) => n + 1); };
  useEffect(() => { 
    if (!closed || busy) return;
    if (!document.activeElement || document.activeElement === document.body) addRef.current?.focus({ preventScroll: true });
    setClosed(0);
  }, [closed, busy]);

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
    <div ref={root} className="sh-settings" data-testid="swarm-out-settings">
      <Verdict checking={checking} unreadable={read.hives === false || read.elastic === false || ssh.failed} part={unread}
        elastic={elasticReady(elastic)} counts={machineCounts(ec2, sshList, fleet, Date.now(), t)}
        again={offered && <Act small icon="refresh" aria-busy={retrying || undefined} onClick={() => void retry()} data-testid="so-settings-again">{t(retrying ? 'swarmOut.loading' : 'swarmOut.hiveTab.tryAgain')}</Act>}>
        <Act main icon="add" ref={addRef} disabled={busy} aria-expanded={addMode !== null} data-testid="so-machine-add"
          onClick={() => setAddMode((m) => (m ? null : 'choose'))}>{t('swarmOut.home.addMachine')}</Act>
      </Verdict>
      {/* what failed: every action here is one click away from this line */}
      {error && (
        <div ref={errorRef} className="lk-card sh-failed" data-hue="error" role="alert" data-testid="so-settings-error">
          <span className="lk-bar" aria-hidden /><span>{error}</span>
          <Act small icon="close" onClick={() => setError(null)}>{t('swarmOut.setup.dismiss')}</Act>
        </div>
      )}
      {(addMode === 'choose' || addMode === 'ec2') && (
        <AddMachine data={data} mode={addMode} onMode={setAddMode} onClose={closeAdd} onLegacy={() => setDeployLegacy(true)} busy={busy} act={act} />
      )}

      <section data-testid="so-set-elastic">
        <Section icon="bolt" hue={3} title={t('swarmOut.page.elasticSection')} />
        <ElasticRow elastic={elastic} unread={read.elastic === false} accounts={accounts} deployable={legacy.deployable}
          severalAccounts={!swarmaiMode && legacy.deployable.length > 1} busy={busy} act={act} />
      </section>

      <section data-testid="so-set-hives">
        <Section icon="dns" hue={0} title={t('swarmOut.page.machines')} count={ec2.length + sshList.length || undefined} />
        <div className="lk-card lk-rows" data-testid="so-hive-list">
          {ec2.length === 0 && (read.hives !== true || sshUnread || (!ssh.failed && sshList.length === 0 && addMode !== 'ssh')) && (
            <p className="sh-row-note" data-testid="so-hives-none">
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
        <Section icon="key" hue={5} title={t('swarmOut.page.awsAccount')} />
        <AccountLine view={view} onView={(v) => { data.keepView(v); onConnected?.(v); void load(); }} failed={read.account === false} />
      </section>

      {isDesktop() && (others.length > 0 || legacy.canAdd) && (
        <section data-testid="so-set-other-accounts">
          <Section icon="folder_shared" hue={5} title={t(legacy.swarmai ? 'settings.awsAccount.otherHives' : 'settings.awsAccount.hiveAccounts')}>
            {legacy.canAdd && <Act small icon="add" onClick={() => setAddingAccount(true)}>{t('settings.awsAccount.addHiveAccount')}</Act>}
          </Section>
          <div className="lk-card lk-settings">
            {others.length === 0 ? <p className="sh-row-note" data-testid="so-accounts-none">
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
  );
}
