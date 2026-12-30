/**
 * GetBack (Settings, This app) — a file or folder out of the hourly backup, in three steps:
 * when (the backups by day and hour), what (walking the folders of that one; what is gone from
 * the workspace is marked), then what will happen: what is there now stays beside it, under
 * which name. Afterwards it says where it went. Nothing is written before the last click, and
 * nothing is ever overwritten (backend core/store_restore).
 *
 * Focus follows: each step starts at its own title.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { backupRefusal, storeBackupService, type BackupEntry, type GotBack, type StoreBackup } from '../../../services/storeBackup';
import { formatBytes } from '../../../services/updater';
import { plugins } from '../../bots/botPlugin';
import { OverlayLoading } from '../../layout/OverlayState';
import { Act, Chevron, Fact, Go, Icon, Tag } from '../../look';
import { ReadFailed, reasonOf } from '../kit';
import { dayOf, hourOf, momentOf } from './when';

export type Snapshot = StoreBackup['snapshots'][number];
type Lang = { t: (key: string, values?: Record<string, unknown>) => string };

const REFUSED = new Set(['no_backup', 'not_in_backup', 'whole_store', 'in_the_way', 'no_space', 'set_aside', 'failed']);
function whyNot(e: unknown, { t }: Lang): string {
  const code = backupRefusal(e);
  return code && REFUSED.has(code) ? t(`ui.Settings.getBackNo_${code}`) : reasonOf(e);
}

const storeNames = (): Record<string, string> => ({
  '.context': 'ui.Settings.storeContext', Projects: 'ui.Settings.storeProjects', 'Knowledge/Library': 'ui.Settings.storeLibrary',
  Attachments: 'ui.Settings.storeAttachments',
  ...Object.assign({}, ...plugins().map((p) => p.storeNames)),
});
/** The store *path* is in: a folder in Knowledge or Services is one, any other top folder is. */
const storeOf = (path: string) => /^(?:(?:Knowledge|Services)\/)?[^/]+/.exec(path)?.[0] ?? '';
/** A store is one step of the way, though the library is two folders deep. */
function stepsOf(path: string): string[] {
  const store = storeOf(path);
  if (!store) return [];
  const rest = path.slice(store.length + 1).split('/').filter(Boolean);
  return [store, ...rest.map((_, i) => `${store}/${rest.slice(0, i + 1).join('/')}`)];
}
/** The file name the backend gives what is kept; the time in it is known only afterwards. */
const keptAs = (name: string) => `${name}.before-restore-…`;
const nameOf = (path: string, { t }: Lang) => {
  const known = storeNames()[path];
  return known ? t(known) : storeOf(path) === path ? path : path.slice(path.lastIndexOf('/') + 1);
};

export default function GetBack({ snapshots, onClose, onRunning }: { snapshots: Snapshot[]; onClose: () => void; onRunning: (yes: boolean) => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  // what is in the workspace has changed: the lists that say what is gone are read again
  const finished = (got: GotBack) => { qc.removeQueries({ queryKey: ['store-backup-files'] }); setDone(got); };
  const [from, setFrom] = useState<Snapshot | null>(null);
  const [path, setPath] = useState('');
  const [chosen, setChosen] = useState<BackupEntry | null>(null);
  const [done, setDone] = useState<GotBack | null>(null);
  const head = useRef<HTMLHeadingElement>(null);
  const step = done ? 'done' : chosen ? 'confirm' : from ? `what:${path}` : 'when';
  useEffect(() => { head.current?.focus({ preventScroll: true }); }, [step]);
  const again = () => { setDone(null); setChosen(null); };
  const title = (text: string) => <h6 ref={head} tabIndex={-1}>{text}</h6>;
  return (
    <div className="st-back" data-testid="get-back" data-step={step.split(':')[0]}>
      {done ? <Done got={done} title={title} onMore={again} onClose={onClose} />
        : chosen && from ? <Confirm from={from} entry={chosen} title={title} onCancel={() => setChosen(null)} onRunning={onRunning} onDone={finished} />
          : from ? <What from={from} path={path} title={title} onPath={setPath} onChoose={setChosen} onBack={() => { setFrom(null); setPath(''); }} />
            : <When snapshots={snapshots} title={title(t('ui.Settings.getBackWhen'))} onPick={setFrom} />}
    </div>
  );
}

type Title = (text: string) => React.ReactNode;

/** The times there is one of, by day. */
export function When({ snapshots, title, onPick }: { snapshots: Snapshot[]; title: React.ReactNode; onPick: (s: Snapshot) => void }) {
  const { i18n } = useTranslation();
  const lang = i18n.language ?? 'en';
  const days = useMemo(() => {
    const by = new Map<string, Snapshot[]>();
    for (const s of snapshots) {
      const day = new Date(s.at).toDateString();
      by.set(day, [...(by.get(day) ?? []), s]);
    }
    return [...by.values()];
  }, [snapshots]);
  return (
    <>
      {title}
      {days.map((of) => (
        <div key={of[0].name} className="st-day" role="group" aria-label={dayOf(of[0].at, lang)}>
          <span>{dayOf(of[0].at, lang)}</span>
          <span className="lk-seg">
            {of.map((s) => (
              <button key={s.name} type="button" onClick={() => onPick(s)} aria-label={`${dayOf(s.at, lang)} ${hourOf(s.at, lang)}`} data-testid={`backup-${s.name}`}>{hourOf(s.at, lang)}</button>
            ))}
          </span>
        </div>
      ))}
    </>
  );
}

function What({ from, path, title, onPath, onChoose, onBack }: {
  from: Snapshot; path: string; title: Title; onPath: (p: string) => void; onChoose: (e: BackupEntry) => void; onBack: () => void;
}) {
  const { t, i18n } = useTranslation();
  const { data, isError, error, refetch } = useQuery({
    queryKey: ['store-backup-files', from.name, path], queryFn: () => storeBackupService.files(from.name, path), staleTime: 60_000, retry: false,
  });
  const steps = stepsOf(path);
  return (
    <>
      {title(t('ui.Settings.getBackWhat', { time: momentOf(from.at, i18n.language ?? 'en') }))}
      <nav className="st-path" aria-label={t('ui.Settings.getBackWay')}>
        <Act small icon="arrow_back" onClick={onBack} data-testid="backup-back">{t('ui.Settings.getBackOther')}</Act>
        {path ? <Go onClick={() => onPath('')} data-testid="backup-top">{t('ui.Settings.getBackTop')}</Go> : <span>{t('ui.Settings.getBackTop')}</span>}
        {steps.map((p, i) => (i < steps.length - 1
          ? <Go key={p} onClick={() => onPath(p)}>{nameOf(p, { t })}</Go> : <span key={p}>{nameOf(p, { t })}</span>))}
      </nav>
      {isError && !data && <ReadFailed onRetry={() => { void refetch(); }} testid="backup-files-failed">{whyNot(error, { t })}</ReadFailed>}
      {!data && !isError && <OverlayLoading testid="backup-files-loading" />}
      {data && !data.entries.length && <p className="st-quiet" data-testid="backup-files-empty">{t('ui.Settings.getBackEmpty')}</p>}
      {data && data.entries.length > 0 && (
        <ul className="st-files" data-testid="backup-files">
          {data.entries.map((e) => <Line key={e.path} e={e} onPath={onPath} onChoose={onChoose} />)}
        </ul>
      )}
      {data?.cut && <p className="st-quiet" data-testid="backup-files-cut">{t('ui.Settings.getBackCut', { shown: data.entries.length, total: data.total })}</p>}
    </>
  );
}

function Line({ e, onPath, onChoose }: { e: BackupEntry; onPath: (p: string) => void; onChoose: (e: BackupEntry) => void }) {
  const { t } = useTranslation();
  const name = nameOf(e.path, { t });
  const what = (
    <>
      <Icon n={e.kind === 'folder' ? 'folder' : e.kind === 'link' ? 'link' : 'description'} />
      <span className="lk-say"><span>{name}</span></span>
      {!e.exists && <Tag hue="soon">{t('ui.Settings.getBackGone')}</Tag>}
      {e.size != null && <small>{formatBytes(e.size)}</small>}
    </>
  );
  return (
    <li>
      {e.kind === 'folder'
        ? <button type="button" className="lk-row text-left" onClick={() => onPath(e.path)} data-testid={`backup-enter-${e.path}`}>{what}<Chevron /></button>
        : <span className="lk-row">{what}</span>}
      {storeOf(e.path) !== e.path && (
        <Act small icon="restore" onClick={() => onChoose(e)} aria-label={t('ui.Settings.getBackNamed', { name })} data-testid={`backup-choose-${e.path}`}>{t('ui.Settings.getBack')}</Act>
      )}
    </li>
  );
}

function Confirm({ from, entry, title, onCancel, onRunning, onDone }: {
  from: Snapshot; entry: BackupEntry; title: Title; onCancel: () => void; onRunning: (yes: boolean) => void; onDone: (got: GotBack) => void;
}) {
  const { t, i18n } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const go = async () => {
    setBusy(true); setError(''); onRunning(true);
    try { onDone(await storeBackupService.restore(from.name, entry.path)); }
    catch (e) { setError(whyNot(e, { t })); setBusy(false); } finally { onRunning(false); }
  };
  return (
    <div data-testid="backup-confirm">
      {title(t('ui.Settings.getBackAsk', { name: entry.name, time: momentOf(from.at, i18n.language ?? 'en') }))}
      <dl>
        <Fact label={t('ui.Settings.getBackTo')}><span className="st-code">{entry.path}</span></Fact>
        <Fact label={t('ui.Settings.getBackNow')}>
          {entry.exists ? <span>{t('ui.Settings.getBackKeeps')} <span className="st-code">{keptAs(entry.name)}</span></span> : t('ui.Settings.getBackFree')}
        </Fact>
      </dl>
      {entry.kind === 'folder' && <p className="st-quiet">{t('ui.Settings.getBackLeft')}</p>}
      {error && <p role="alert" className="st-failed" data-testid="backup-refused">{error}</p>}
      <div className="lk-acts st-acts">
        <Act main icon="restore" disabled={busy} onClick={() => { void go(); }} data-testid="backup-go">{busy ? t('ui.Settings.getBackGoing') : t('ui.Settings.getBackGo')}</Act>
        <Act disabled={busy} onClick={onCancel} data-testid="backup-cancel">{t('common.button.cancel')}</Act>
      </div>
    </div>
  );
}

function Done({ got, title, onMore, onClose }: { got: GotBack; title: Title; onMore: () => void; onClose: () => void }) {
  const { t } = useTranslation();
  return (
    <div data-testid="backup-done">
      {title(t('ui.Settings.getBackDone'))}
      <dl>
        <Fact label={t('ui.Settings.getBackAt')}><span className="st-code">{got.restored}</span></Fact>
        {got.kept_as.length > 0 && <Fact label={t('ui.Settings.getBackKept')}>{got.kept_as.map((k) => <span key={k} className="st-code">{k}</span>)}</Fact>}
      </dl>
      <div className="lk-acts st-acts">
        <Act main icon="check" onClick={onClose} data-testid="backup-finish">{t('ui.Settings.getBackFinish')}</Act>
        <Act icon="restore" onClick={onMore} data-testid="backup-more">{t('ui.Settings.getBackMore')}</Act>
      </div>
    </div>
  );
}
