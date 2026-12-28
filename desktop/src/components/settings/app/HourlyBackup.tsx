/**
 * HourlyBackup (Settings, This app) — the backup this SwarmAI makes on this machine every hour
 * (backend core/store_backup), in the page's tinted card: when the last one was, how many there
 * are and where, what went wrong with the last run, and getting a file back from one
 * (./GetBack), which opens in it.
 */
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { storeBackupService, type StoreBackup } from '../../../services/storeBackup';
import { isDesktop } from '../../../services/tauri';
import { Act, type Hue } from '../../look';
import { Lead, OpenFolder, ReadFailed } from '../kit';
import GetBack from './GetBack';
import { dayOf, momentOf } from './when';

const query = { queryKey: ['store-backup'], queryFn: () => storeBackupService.overview(), staleTime: 60_000, retry: false } as const;
export const useHourlyBackup = () => useQuery({ ...query, refetchOnMount: 'always' });

/** Made, and none lately failed; not made at all, or not yet; the last one failed. */
const hueOf = (d: StoreBackup): Hue => (d.last_error ? 'error' : d.enabled && d.count > 0 ? 'good' : 'soon');

export default function HourlyBackup() {
  const { t } = useTranslation();
  const { data, isError, refetch } = useHourlyBackup();
  const [open, setOpen] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  /** a file is on its way back: how it ends is shown here, so this stays open */
  const [running, setRunning] = useState(false);
  const close = () => { if (!running) { setOpen(false); opener.current?.focus(); } };
  if (!data) {
    return (
      <Lead testid="hourly-backup" level={5} hue={isError ? 'error' : undefined} title={t('ui.Settings.hourly')}>
        <p>{t('ui.Settings.hourlyNote')}</p>
        {isError ? <ReadFailed onRetry={() => { void refetch(); }} testid="hourly-backup-failed">{t('ui.Settings.hourlyUnread')}</ReadFailed>
          : <p>{t('ui.Settings.reading')}</p>}
      </Lead>
    );
  }
  const hue = hueOf(data);
  return (
    <Lead testid="hourly-backup" level={5} hue={hue} title={t(hue === 'good' ? 'ui.Settings.hourlyWell' : 'ui.Settings.hourly')} onEscape={open ? close : undefined}
      more={open && <GetBack snapshots={data.snapshots} onClose={close} onRunning={setRunning} />}
      foot={data.count > 0 && (
        <Act ref={opener} main={!open} icon={open ? 'expand_less' : 'restore'} aria-expanded={open} disabled={running} onClick={() => (open ? close() : setOpen(true))} data-testid="hourly-backup-open">
          {t(open ? 'ui.Settings.getBackClose' : 'ui.Settings.getBackFile')}
        </Act>
      )}>
      <Kept data={data} />
    </Lead>
  );
}

/** What there is, and what went wrong last. */
function Kept({ data: d }: { data: StoreBackup }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language ?? 'en';
  const last = d.last_at && d.oldest_at ? t('ui.Settings.hourlyLast', { time: momentOf(d.last_at, lang), count: d.count, since: dayOf(d.oldest_at, lang) })
    : t(d.enabled ? 'ui.Settings.hourlyNoneYet' : 'ui.Settings.hourlyNone');
  return (
    <div data-testid="hourly-backup-kept">
      <p>{t('ui.Settings.hourlyNote')} · {last}</p>
      {!d.enabled && <p className="st-warn">{t('ui.Settings.hourlyOff')}</p>}
      {d.last_error && <p className="st-warn" data-testid="hourly-backup-error">{t(`ui.Settings.hourlyError_${d.last_error}`)}</p>}
      {d.count > 0 && (
        <div className="lk-acts">
          <span>{t(isDesktop() ? 'ui.Settings.hourlyHere' : 'ui.Settings.hourlyThere')} <span className="st-code">{d.path}</span></span>
          <OpenFolder path={d.path} testid="hourly-backup-folder" />
        </div>
      )}
    </div>
  );
}
