/**
 * GoBack (Settings, This app) — chats and ToDos, or what was learned, as they were in one of the
 * copies: which of the two, when, then what will happen. The copy is got ready beside the one in
 * use and takes its place at the next start (backend core/store_restore.go_back); `Coming` says
 * how far it is, and takes the choice back.
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { backupRefusal, storeBackupService, type Database, type DatabaseBackup, type GoingBack } from '../../../services/storeBackup';
import { isDesktop } from '../../../services/tauri';
import { Act, Fact } from '../../look';
import { reasonOf } from '../kit';
import { When, type Snapshot } from './GetBack';
import { momentOf } from './when';

export const NAMES: Record<Database, string> = { 'data.db': 'ui.Settings.dbChats', 'ingestion.db': 'ui.Settings.dbLearned' };

export default function GoBack({ databases, onClose, onStarted }: { databases: DatabaseBackup[]; onClose: () => void; onStarted: () => void }) {
  const { t, i18n } = useTranslation();
  const some = databases.filter((d) => d.count > 0);
  const [store, setStore] = useState<Database>(some[0].store);
  const [from, setFrom] = useState<Snapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const head = useRef<HTMLHeadingElement>(null);
  useEffect(() => { head.current?.focus({ preventScroll: true }); }, [from]);
  const title = (text: string) => <h6 ref={head} tabIndex={-1}>{text}</h6>;
  const name = t(NAMES[store]);
  const go = async () => {
    if (!from) return;
    setBusy(true); setError('');
    try { await storeBackupService.goBack(store, from.name); onStarted(); } catch (e) {
      setError(backupRefusal(e) === 'no_backup' ? t('ui.Settings.getBackNo_no_backup') : reasonOf(e)); setBusy(false);
    }
  };
  if (!from) {
    return (
      <div className="st-back" data-testid="go-back">
        {some.length > 1 && (
          <div className="lk-seg st-which" role="group" aria-label={t('ui.Settings.goBackWhich')}>
            {some.map((d) => <button key={d.store} type="button" aria-pressed={d.store === store} onClick={() => setStore(d.store)} data-testid={`go-back-${d.store}`}>{t(NAMES[d.store])}</button>)}
          </div>
        )}
        <When snapshots={some.find((d) => d.store === store)?.copies ?? []} title={title(t('ui.Settings.getBackWhen'))} onPick={setFrom} />
      </div>
    );
  }
  return (
    <div className="st-back" data-testid="go-back-confirm">
      {title(t('ui.Settings.goBackAsk', { name, time: momentOf(from.at, i18n.language ?? 'en') }))}
      <dl>
        <Fact label={t('ui.Settings.goBackSince')}>{t('ui.Settings.goBackSinceNote')}</Fact>
        <Fact label={t('ui.Settings.goBackWhen')}>{t(isDesktop() ? 'ui.Settings.goBackWhenHere' : 'ui.Settings.goBackWhenThere')}</Fact>
      </dl>
      {error && <p role="alert" className="st-failed" data-testid="go-back-refused">{error}</p>}
      <div className="lk-acts st-acts">
        <Act main icon="restore" disabled={busy} onClick={() => { void go(); }} data-testid="go-back-go">{t('ui.Settings.goBackGo')}</Act>
        <Act disabled={busy} onClick={() => setFrom(null)}>{t('ui.Settings.getBackOther')}</Act>
        <Act disabled={busy} onClick={onClose} data-testid="go-back-cancel">{t('common.button.cancel')}</Act>
      </div>
    </div>
  );
}

/** What was chosen: being got ready, waiting for the next start, or why it could not be. */
export function Coming({ going, onChanged }: { going: GoingBack; onChanged: () => void }) {
  const { t, i18n } = useTranslation();
  const [error, setError] = useState('');
  const values = { name: t(NAMES[going.store]), time: going.at ? momentOf(going.at, i18n.language ?? 'en') : '' };
  const stay = async () => {
    setError('');
    try { await storeBackupService.stay(going.store); onChanged(); } catch (e) { setError(reasonOf(e)); }
  };
  const said = going.state === 'preparing' ? 'ui.Settings.goingPreparing' : going.state === 'failed' ? `ui.Settings.goingFailed_${going.code}`
    : isDesktop() ? 'ui.Settings.goingHere' : 'ui.Settings.goingThere';
  return (
    <div role="status" className="st-coming" data-state={going.state} data-testid="going-back">
      <p>{t(said, values)}</p>
      {error && <p role="alert" className="st-failed">{error}</p>}
      {going.state !== 'preparing' && (
        <div className="lk-acts"><Act small onClick={() => { void stay(); }} data-testid="going-back-stay">{t(going.state === 'waiting' ? 'ui.Settings.goingStay' : 'ui.Settings.goingOk')}</Act></div>
      )}
    </div>
  );
}
