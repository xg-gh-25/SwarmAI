/**
 * data — what the Settings view reads: the AWS account, Elastic Workers, the resident Hives,
 * the Hives' other accounts and the idle default. Each request fills its own part as it
 * answers (a slow one, the Elastic Workers status read live from AWS, never holds the others),
 * and is read again every 10 s while something is on its way or could not be read, not while
 * the panel is hidden.
 *
 * ``last`` is what the view read last: opened again it starts from it and refreshes
 * underneath. Every read and write replaces its own part, so it never falls behind what is
 * shown. ./SshMachines keeps its machines there too.
 *
 * Exports: useSettingsData, SettingsData, last, leftBehind, forgetSettingsForTests
 */
import { useCallback, useContext, useEffect, useState } from 'react';
import { awsAccountService, type AwsAccountView, type ElasticStatus } from '../../../../services/awsAccount';
import { hiveService, type HiveAccount, type HiveInstance, type SshLeft, type SshMachine } from '../../../../services/hive';
import { settingsService } from '../../../../services/settings';
import { PanelHiddenContext } from '../../openSession';
import { CHANGING } from './machineState';

/** which part was read (true), could not be (false), or has not answered yet (absent) */
type Read = { account?: boolean; hives?: boolean; elastic?: boolean; accounts?: boolean; idle?: boolean };

export const last: {
  view: AwsAccountView | null; elastic: ElasticStatus | null; instances: HiveInstance[] | null;
  accounts: HiveAccount[] | null; idle: number | null; read: Read; machines: SshMachine[] | null;
} = { view: null, elastic: null, instances: null, accounts: null, idle: null, read: {}, machines: null };

/** What each removed SSH machine left behind, until the person has read it: its row is gone, so
 *  nothing else can say it. Kept outside the view, which may be closed or opened again while a
 *  removal still runs (minutes, for a machine that does not answer). */
export interface LeftBehind { id: string; name: string; parts: SshLeft[] }
let left: LeftBehind[] = [];
const leftHeard = new Set<() => void>();
export const leftBehind = {
  get: () => left,
  set: (next: LeftBehind[]) => { left = next; leftHeard.forEach((f) => f()); },
  subscribe: (f: () => void) => { leftHeard.add(f); return () => { leftHeard.delete(f); }; },
};

/** Tests start each case from an empty view. */
export function forgetSettingsForTests(): void {
  leftBehind.set([]);
  Object.assign(last, { view: null, elastic: null, instances: null, accounts: null, idle: null, read: {}, machines: null });
}

export interface SettingsData {
  view: AwsAccountView | null; elastic: ElasticStatus | null; instances: HiveInstance[]; accounts: HiveAccount[];
  idle: number | null; read: Read;
  keepView: (v: AwsAccountView) => void; keepIdle: (minutes: number) => void;
  load: () => Promise<void>; reloadHives: () => Promise<void>;
}

export function useSettingsData(): SettingsData {
  const [view, setView] = useState<AwsAccountView | null>(last.view);
  const [elastic, setElastic] = useState<ElasticStatus | null>(last.elastic);
  const [instances, setInstances] = useState<HiveInstance[]>(last.instances ?? []);
  const [read, setRead] = useState<Read>(last.read);
  const [accounts, setAccounts] = useState<HiveAccount[]>(last.accounts ?? []);
  const [idle, setIdle] = useState<number | null>(last.idle);
  const keepView = useCallback((v: AwsAccountView) => { last.view = v; setView(v); }, []);
  const keepIdle = useCallback((n: number) => { last.idle = n; setIdle(n); }, []);
  const keepHives = useCallback((list: HiveInstance[]) => { last.instances = list; setInstances(list); }, []);
  const reloadHives = useCallback(async () => { keepHives(await hiveService.listInstances()); }, [keepHives]);
  const load = useCallback(async () => {
    const mark = (part: keyof Read, ok: boolean) => { last.read = { ...last.read, [part]: ok }; setRead(last.read); };
    await Promise.allSettled([
      awsAccountService.get().then((v) => { keepView(v); mark('account', true); }, () => mark('account', false)),
      awsAccountService.elasticStatus().then((e) => { last.elastic = e; setElastic(e); mark('elastic', true); }, () => mark('elastic', false)),
      hiveService.listInstances().then((list) => { keepHives(list); mark('hives', true); }, () => mark('hives', false)),
      hiveService.listAccounts().then((a) => { last.accounts = a; setAccounts(a); mark('accounts', true); }, () => mark('accounts', false)),
      settingsService.getAPIConfiguration().then((cfg) => {
        const m = cfg.hiveIdleStopMinutes;
        keepIdle(typeof m === 'number' ? m : 120); mark('idle', true);
      }, () => mark('idle', false)),
    ]);
  }, [keepHives, keepIdle, keepView]);
  useEffect(() => { void load(); }, [load]);
  // while something changes (a Hive being built or deleted, Elastic Workers turning on)
  const changing = instances.some((i) => CHANGING.includes(i.status))
    || (elastic?.hives ?? []).some((h) => ['enabling', 'upgrading', 'disabling'].includes(h.status))
    || (elastic?.standby === true && (elastic?.hives.length ?? 0) === 0);
  const unread = Object.values(read).includes(false);
  const hidden = useContext(PanelHiddenContext);
  useEffect(() => {
    if (hidden || (!changing && !unread)) return undefined;
    const timer = setInterval(() => { void load(); }, 10000);
    return () => clearInterval(timer);
  }, [changing, unread, hidden, load]);
  return { view, elastic, instances, accounts, idle, read, keepView, keepIdle, load, reloadHives };
}
