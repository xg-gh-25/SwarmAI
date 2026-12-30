/**
 * HourlyBackup (Settings, This app) — the backups this SwarmAI makes on this machine (backend
 * core/store_backup), in the page's tinted card: the files every hour, the chats, the ToDos and
 * what was learned every day; when the last one of each was, how many there are, what went wrong
 * with the last try, how much disk they take, and what is in none of them. Then the way back: a
 * file out of one (./GetBack), or the chats and ToDos as they were (./GoBack), which open in it.
 */
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { storeBackupService, type StoreBackup } from '../../../services/storeBackup';
import { formatBytes } from '../../../services/updater';
import { isDesktop } from '../../../services/tauri';
import { Act, Fact, type Hue } from '../../look';
import { Lead, OpenFolder, ReadFailed } from '../kit';
import GetBack from './GetBack';
import GoBack, { Coming, NAMES } from './GoBack';
import { dayOf, momentOf } from './when';

const query = { queryKey: ['store-backup'], queryFn: () => storeBackupService.overview(), staleTime: 60_000, retry: false } as const;
const POLL_MS = 2000;
/** never in a backup (backend core/store_backup) */
const KEY_FILES = ['config.json', 'secrets.json'];
export const useHourlyBackup = () => useQuery({ ...query, refetchOnMount: 'always',
  refetchInterval: (q) => (q.state.data?.going_back?.state === 'preparing' ? POLL_MS : false) });

/** The last try of the files' or of a database's backup made none. */
export const backupFailed = (d: StoreBackup) => !!d.last_error || d.databases.some((x) => x.last_error);
/** Made, and none lately failed; not made at all, or not all of it yet; the last one failed. */
const hueOf = (d: StoreBackup): Hue => (backupFailed(d) ? 'error' : d.enabled && d.count > 0 && d.databases.every((x) => x.count > 0) ? 'good' : 'soon');

export default function HourlyBackup() {
  const { t } = useTranslation();
  const { data, isError, refetch } = useHourlyBackup();
  const [open, setOpen] = useState<'file' | 'chats' | null>(null);
  const opener = useRef<{ file: HTMLButtonElement | null; chats: HTMLButtonElement | null }>({ file: null, chats: null });
  /** a file is on its way back: how it ends is shown here, so this stays open */
  const [running, setRunning] = useState(false);
  const close = () => { if (!running && open) { const from = open; setOpen(null); opener.current[from]?.focus(); } };
  const again = () => { void refetch(); };
  if (!data) {
    return (
      <Lead testid="hourly-backup" level={5} hue={isError ? 'error' : undefined} title={t('ui.Settings.hourly')}>
        {isError ? <ReadFailed onRetry={again} testid="hourly-backup-failed">{t('ui.Settings.hourlyUnread')}</ReadFailed>
          : <p>{t('ui.Settings.reading')}</p>}
      </Lead>
    );
  }
  const hue = hueOf(data);
  const door = (what: 'file' | 'chats', id: string, text: string) => (
    <Act ref={(el) => { opener.current[what] = el; }} main={!open && what === 'file'} icon={open === what ? 'expand_less' : 'restore'} aria-expanded={open === what} disabled={running}
      onClick={() => (open === what ? close() : setOpen(what))} data-testid={id}>
      {t(open === what ? 'ui.Settings.getBackClose' : text)}
    </Act>
  );
  const chats = data.databases.some((d) => d.count > 0) && !(data.going_back && data.going_back.state !== 'failed');
  return (
    <Lead testid="hourly-backup" level={5} hue={hue} title={t(hue === 'good' ? 'ui.Settings.hourlyWell' : 'ui.Settings.hourly')} onEscape={open ? close : undefined}
      facts={<><Kept data={data} />{data.going_back && <Coming going={data.going_back} onChanged={again} />}</>}
      more={open === 'file' ? <GetBack snapshots={data.snapshots} onClose={close} onRunning={setRunning} />
        : open === 'chats' && chats && <GoBack databases={data.databases} onClose={close} onStarted={() => { close(); again(); }} />}
      foot={(data.count > 0 || chats) && (
        <>
          {data.count > 0 && door('file', 'hourly-backup-open', 'ui.Settings.getBackFile')}
          {chats && door('chats', 'hourly-backup-chats', 'ui.Settings.goBack')}
        </>
      )}>
      {!data.enabled && <p className="st-warn">{t('ui.Settings.hourlyOff')}</p>}
    </Lead>
  );
}

/** One row each: what is backed up and when last, how much disk, what is not. */
function Kept({ data: d }: { data: StoreBackup }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language ?? 'en';
  /** how often, then the last one; only the last one where none is made */
  const last = (x: Pick<StoreBackup, 'last_at' | 'oldest_at' | 'count'>, often: string, none: string) => [d.enabled && t(often), x.last_at && x.oldest_at
    ? t('ui.Settings.hourlyLast', { time: momentOf(x.last_at, lang), count: x.count, since: dayOf(x.oldest_at, lang) }) : t(d.enabled ? none : 'ui.Settings.hourlyNone')].filter(Boolean).join(' · ');
  const media = d.not_covered.filter((x) => x.media).map((x) => x.path);
  const others = d.not_covered.filter((x) => !x.media).map((x) => x.path);
  return (
    <dl className="st-kept" data-testid="hourly-backup-kept">
      <Fact label={t('ui.Settings.keptFiles')}>
        <div>
          <p>{last(d, 'ui.Settings.keptHourly', 'ui.Settings.hourlyNoneYet')}</p>
          <p className="st-quiet">{t('ui.Settings.hourlyNote')}</p>
          {d.last_error && <p className="st-warn" data-testid="hourly-backup-error">{t(`ui.Settings.hourlyError_${d.last_error}`)}</p>}
        </div>
      </Fact>
      {d.databases.map((x) => (
        <Fact key={x.store} label={t(NAMES[x.store])}>
          <div data-testid={`kept-${x.store}`}>
            <p>{last(x, 'ui.Settings.keptDaily', 'ui.Settings.dbNoneYet')}</p>
            {x.last_error && <p className="st-warn">{t(`ui.Settings.dbError_${x.last_error}`)}</p>}
          </div>
        </Fact>
      ))}
      <Fact label={t('ui.Settings.keptNot')}>
        <div data-testid="kept-not">
          {media.length > 0 && <p>{t('ui.Settings.notMedia')} <span className="st-code">{media.join(', ')}</span></p>}
          <p>{t('ui.Settings.notKeys')} <span className="st-code">{KEY_FILES.join(', ')}</span></p>
          {others.length > 0 && <p>{t('ui.Settings.notFolders')} <span className="st-code">{others.join(', ')}</span></p>}
        </div>
      </Fact>
      <Fact label={t('ui.Settings.keptDisk')}>
        {d.used_bytes != null && <span data-testid="kept-disk">{t('ui.Settings.keptUsed', { size: formatBytes(d.used_bytes) })}</span>}
        <span className="st-quiet">{t(isDesktop() ? 'ui.Settings.hourlyHere' : 'ui.Settings.hourlyThere')} <span className="st-code">{d.path}</span></span>
        <OpenFolder path={d.path} testid="hourly-backup-folder" />
      </Fact>
    </dl>
  );
}
