/**
 * HourlyBackup (Settings, This app) — the backup this SwarmAI makes on this machine every hour
 * (backend core/store_backup): when the last one was, how many there are and where, what went
 * wrong with the last run, and getting a file back from one (./GetBack), which opens under it.
 */
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { storeBackupService, type StoreBackup } from '../../../services/storeBackup';
import { isDesktop } from '../../../services/tauri';
import { OpenFolder, ReadFailed, Row } from '../kit';
import GetBack from './GetBack';
import { dayOf, momentOf } from './when';

const query = { queryKey: ['store-backup'], queryFn: () => storeBackupService.overview(), staleTime: 60_000, retry: false } as const;
export const useHourlyBackup = () => useQuery({ ...query, refetchOnMount: 'always' });

export default function HourlyBackup() {
  const { t } = useTranslation();
  const { data, isError, refetch } = useHourlyBackup();
  const [open, setOpen] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  /** a file is on its way back: how it ends is shown here, so this stays open */
  const [running, setRunning] = useState(false);
  const close = () => { if (!running) { setOpen(false); opener.current?.focus(); } };
  const title = t(isDesktop() ? 'ui.Settings.hourly' : 'ui.Settings.hourlyWeb');
  if (!data) {
    return (
      <Row testid="hourly-backup" title={title} note={t('ui.Settings.hourlyNote')}
        below={isError && <ReadFailed onRetry={() => { void refetch(); }} testid="hourly-backup-failed">{t('ui.Settings.hourlyUnread')}</ReadFailed>}>
        {!isError && <span className="st-quiet">{t('ui.Settings.reading')}</span>}
      </Row>
    );
  }
  return (
    <Row testid="hourly-backup" title={title} onEscape={open ? close : undefined} note={(
      <>
        <p>{t('ui.Settings.hourlyNote')}</p>
        <Kept data={data} />
      </>
    )} more={open && <GetBack snapshots={data.snapshots} onClose={close} onRunning={setRunning} />}>
      {data.count > 0 && (
        <button ref={opener} type="button" className="btn-md btn-secondary" aria-expanded={open} disabled={running} onClick={() => (open ? close() : setOpen(true))} data-testid="hourly-backup-open">
          {t(open ? 'ui.Settings.getBackClose' : 'ui.Settings.getBack')}
        </button>
      )}
    </Row>
  );
}

/** What there is, and what went wrong last. */
function Kept({ data: d }: { data: StoreBackup }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language ?? 'en';
  return (
    <div data-testid="hourly-backup-kept">
      {d.last_at && d.oldest_at ? (
        <p>{t('ui.Settings.hourlyLast', { time: momentOf(d.last_at, lang), count: d.count, since: dayOf(d.oldest_at, lang) })}</p>
      ) : <p>{t(d.enabled ? 'ui.Settings.hourlyNoneYet' : 'ui.Settings.hourlyNone')}</p>}
      {!d.enabled && <p className="st-warn">{t('ui.Settings.hourlyOff')}</p>}
      {d.last_error && <p className="st-warn" data-testid="hourly-backup-error">{t(`ui.Settings.hourlyError_${d.last_error}`)}</p>}
      {d.count > 0 && <p><span className="st-code">{d.path}</span> <OpenFolder path={d.path} testid="hourly-backup-folder" /></p>}
    </div>
  );
}
