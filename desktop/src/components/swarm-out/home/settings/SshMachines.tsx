/**
 * SshMachinesSection — the person's own machines, reached over SSH, as rows of the page's one
 * machine list (./SshMachineRow), and the form that connects one: only the SSH host is asked,
 * and it says that tasks there run with the person's identity.
 *
 * It starts from what it read last (./data) and tells the page (``onMachines``). The internal
 * toolkit renews a machine's certificate by itself where it knows how (backend
 * hive/ssh_provisioner.mint_due); an ended one opens a shell on the machine, and the rows are
 * read every few seconds until the new certificate shows (RENEW_WATCH_MS at most). A running
 * machine not probed yet is asked again every few seconds until its probe answers, and a list
 * that could not be read every 10 s; nothing is asked while the panel is hidden.
 *
 * Exports: SshMachinesSection
 */
import { useCallback, useContext, useEffect, useState, useSyncExternalStore } from 'react';
import { useTranslation } from 'react-i18next';
import { problemOf } from '../../../../services/awsAccount';
import { hiveService, type SshMachine } from '../../../../services/hive';
import type { SwarmOutFleet } from '../../../../services/swarmOut';
import { isDesktop } from '../../../../services/tauri';
import { copyToClipboard } from '../../../../utils/clipboard';
import { runInTerminal } from '../../../common/settingsEvents';
import { PanelHiddenContext } from '../../openSession';
import { Act } from '../../../look';
import { machineName } from '../../where';
import { last, leftBehind } from './data';
import { CHANGING, sshCommand } from './machineState';
import { Strip, StripRow } from './parts';
import { SshMachineRow } from './SshMachineRow';

/** How long the rows are read again every few seconds after a renewal was started here. */
const RENEW_WATCH_MS = 10 * 60_000;

export function SshMachinesSection({ onError, onMachines, fleet = null, adding = false, onClose, again = 0 }: {
  onError: (message: string | null) => void;
  onMachines?: (machines: SshMachine[] | null, failed: boolean) => void;
  fleet?: SwarmOutFleet | null;
  /** the form that connects a machine is open (the page's "Add a machine" opens it) */
  adding?: boolean;
  /** close that form: a machine was added, or not after all */
  onClose?: () => void;
  /** a larger number asks for the machines again */
  again?: number;
}) {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<SshMachine[] | null>(last.machines);
  const left = useSyncExternalStore(leftBehind.subscribe, leftBehind.get);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [confirm, setConfirm] = useState<string | null>(null);
  const [host, setHost] = useState('');
  const [now, setNow] = useState(() => Date.now());
  // machines whose renewal was started here (id -> when): read again until it shows
  const [renewing, setRenewing] = useState<Record<string, number>>({});
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { const got = await hiveService.listSsh(); last.machines = got; setMachines(got); setFailed(false); } catch { setFailed(true); }
    setNow(Date.now());
  }, []);
  // a removal that left something may have ended in an earlier opening of this view: read again
  useEffect(() => { void load(); }, [load, again, left]);
  const hidden = useContext(PanelHiddenContext);
  useEffect(() => { onMachines?.(machines, failed); }, [machines, failed, onMachines]);
  const changing = (machines ?? []).some((m) => CHANGING.includes(m.status) || (m.status === 'running' && m.reachable === false));
  // a running machine whose probe has not answered yet: its answer comes within seconds
  const unknown = (machines ?? []).some((m) => m.status === 'running' && m.reachable == null);
  const isExpired = (m: SshMachine) => typeof m.cert_valid_until === 'number' && m.cert_valid_until * 1000 <= now;
  // a renewal started here and not seen yet: the machine's next probe (within about half a
  // minute) shows the new certificate, so the cards are read every few seconds for a while
  // a renewal counts as started for RENEW_WATCH_MS: a certificate that ends again later
  // (hours after a renewal that worked) shows its renew button, never an old "started"
  const startedHere = (key: string) => renewing[key] != null && now - renewing[key] < RENEW_WATCH_MS;
  const watching = (machines ?? []).some((m) => startedHere(m.id) && (isExpired(m) || m.blocked === 'cert_missing'));
  useEffect(() => {
    if (hidden || (!changing && !unknown && !watching && !failed)) return undefined;
    const timer = setInterval(() => { void load(); }, unknown || watching ? 3000 : 10000);
    return () => clearInterval(timer);
  }, [changing, unknown, watching, failed, hidden, load]);
  // a certificate ending within a few hours shows the time left: the clock moves every minute
  // while any running machine's certificate has not ended (so one enters that window, and turns
  // red once it ends, without reading the list again)
  const ending = (machines ?? []).some((m) => m.status === 'running' && typeof m.cert_valid_until === 'number'
    && m.cert_valid_until * 1000 > now);
  useEffect(() => {
    if (!ending) return undefined;
    const timer = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(timer);
  }, [ending]);
  const startRenew = (m: SshMachine) => {
    if (!m.config.ssh_host) return;
    const command = sshCommand(m.config.ssh_host);
    if (!isDesktop()) {               // no terminal here: the command to run, copied
      void copyToClipboard(command).then((ok) => { if (ok) { setCopiedId(m.id); window.setTimeout(() => setCopiedId(null), 1500); } });
      return;
    }
    runInTerminal(command, machineName(m));
    setRenewing((r) => ({ ...r, [m.id]: Date.now() }));
  };

  const act = async (run: () => Promise<unknown>) => {
    setBusy(true); onError(null);
    try { await run(); setConfirm(null); } catch (e) { onError(problemOf(e).message); }
    finally { setBusy(false); void load(); }
  };
  // the machine leaves the list either way; what stayed behind is said until it was read (./data)
  const remove = (m: SshMachine) => act(async () => {
    const parts = await hiveService.removeSsh(m.id);
    if (parts.length > 0) leftBehind.set([...leftBehind.get(), { id: m.id, name: machineName(m), parts }]);
  });
  const toggle = (id: string) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const add = () => act(async () => {
    // only the host: the install finds the AWS profile and the directories on the machine
    await hiveService.addSsh({ ssh_host: host.trim() });
    onClose?.();
    setHost('');
  });
  const list = machines ?? [];
  const c = { now, fleet, busy, open, confirm, setConfirm, toggle, act, remove, load, isExpired, startedHere, startRenew, copiedId };
  return (
    // its rows are the page's list's own (display: contents)
    <div className="contents" data-testid="so-set-ssh">
      {/* an empty or loading part says nothing (the list says it once); what cannot be read is
          said here */}
      {list.length === 0 && failed && <p className="sh-row-note" data-testid="so-ssh-none">{t('swarmOut.ssh.unreadable')}</p>}
      {left.length > 0 && (
        <div className="sh-strips pt-2">
          {left.map((l) => (
            <Strip key={l.id} tone="attention" testId="so-ssh-left">
              <StripRow text={t('swarmOut.ssh.removedLeft', { name: l.name })}>
                <Act small icon="close" data-testid="so-ssh-left-close" onClick={() => leftBehind.set(leftBehind.get().filter((x) => x !== l))}>{t('swarmOut.setup.dismiss')}</Act>
              </StripRow>
              {l.parts.map(({ part, name, why }) => <StripRow key={part} text={t(`swarmOut.ssh.left_${part}`, { name, why })} />)}
            </Strip>
          ))}
        </div>
      )}
      {list.map((m) => <SshMachineRow key={m.id} m={m} c={c} />)}
      {adding && (
        <div className="sh-form" data-testid="so-ssh-form">
          <label><span>{t('swarmOut.ssh.host')}</span>
            <input className="sh-input" value={host} placeholder={t('swarmOut.ssh.hostPlaceholder')} data-testid="so-ssh-host" autoFocus
              onChange={(ev) => setHost(ev.target.value)} />
            <small data-testid="so-ssh-found-note">{t('swarmOut.ssh.foundNote')}</small></label>
          <p data-tone="soon" data-testid="so-ssh-identity">{t('swarmOut.ssh.identityNote')}</p>
          <div className="lk-acts">
            <Act main icon="link" data-testid="so-ssh-add-go" disabled={busy || !host.trim()} onClick={() => void add()}>{t('swarmOut.ssh.addConfirm')}</Act>
            <Act onClick={onClose}>{t('swarmOut.setup.cancel')}</Act>
          </div>
        </div>
      )}
    </div>
  );
}
