/**
 * Settings → General → Voice entry (design docs/design/2026-12-18-computer-use.md §3.5):
 * the transcription engine (`voice_stt_engine`: Amazon Transcribe, or on this machine), and on
 * the desktop the push-to-talk and stop shortcuts (`voice_ptt_shortcut`, `voice_stop_shortcut`).
 * A save first asks the voice entry to register the shortcuts (voice/VoiceEntry) and stores them
 * only when the system accepted them.
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { settingsService } from '../../services/settings';
import { isDesktop } from '../../services/tauri';
import { DEFAULT_SHORTCUTS } from '../../voice/voiceEntryController';
import { SHORTCUTS_CHANGED_EVENT, type ShortcutsChangedDetail } from '../../voice/VoiceEntry';

const ENGINES = ['transcribe', 'sensevoice'] as const;
type Engine = (typeof ENGINES)[number];

type Status = { kind: 'idle' } | { kind: 'saved' } | { kind: 'error'; reason?: string } | { kind: 'unregistered'; reason: string };

/** Ask the voice entry to re-register; resolves with its error, or null (also when it is not mounted). */
function reRegister(ptt: string, stop: string): Promise<string | null> {
  return new Promise((resolve) => {
    let answered = false;
    const done = (error: string | null) => { answered = true; resolve(error); };
    window.dispatchEvent(new CustomEvent<ShortcutsChangedDetail>(SHORTCUTS_CHANGED_EVENT, { detail: { ptt, stop, done } }));
    setTimeout(() => { if (!answered) resolve(null); }, 3000);
  });
}

export default function VoiceEntrySection() {
  const { t } = useTranslation();
  const desktop = isDesktop();
  const [engine, setEngine] = useState<Engine>('transcribe');
  const [ptt, setPtt] = useState(DEFAULT_SHORTCUTS.ptt);
  const [stop, setStop] = useState(DEFAULT_SHORTCUTS.stop);
  const [status, setStatus] = useState<Status>({ kind: 'idle' });
  // the shortcuts the shell holds now: put back when a save the shell already took is refused
  const [held, setHeld] = useState(DEFAULT_SHORTCUTS);

  useEffect(() => {
    let alive = true;
    settingsService.getAPIConfiguration()
      .then((cfg) => {
        if (!alive) return;
        if (ENGINES.includes(cfg.voiceSttEngine as Engine)) setEngine(cfg.voiceSttEngine as Engine);
        const loaded = {
          ptt: typeof cfg.voicePttShortcut === 'string' && cfg.voicePttShortcut ? cfg.voicePttShortcut : DEFAULT_SHORTCUTS.ptt,
          stop: typeof cfg.voiceStopShortcut === 'string' && cfg.voiceStopShortcut ? cfg.voiceStopShortcut : DEFAULT_SHORTCUTS.stop,
        };
        setPtt(loaded.ptt);
        setStop(loaded.stop);
        setHeld(loaded);
      })
      .catch(() => { if (alive) setStatus({ kind: 'error' }); });
    return () => { alive = false; };
  }, []);

  // The shell registers first and the setting is saved only once it took the shortcuts, so the
  // stored value is always one this system can register; a save the backend then refuses puts
  // the shortcuts the shell held back.
  const save = async () => {
    const want = { ptt: ptt.trim(), stop: stop.trim() };
    if (desktop) {
      const reason = await reRegister(want.ptt, want.stop);
      if (reason) { setStatus({ kind: 'unregistered', reason }); return; }
    }
    const next = { voiceSttEngine: engine, ...(desktop ? { voicePttShortcut: want.ptt, voiceStopShortcut: want.stop } : {}) };
    try {
      await settingsService.updateAPIConfiguration(next);
    } catch (e) {
      if (desktop) await reRegister(held.ptt, held.stop);
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setStatus({ kind: 'error', reason: typeof detail === 'string' ? detail : undefined });
      return;
    }
    if (desktop) setHeld(want);
    setStatus({ kind: 'saved' });
  };

  const inputClass = 'flex-1 px-3 py-2 rounded-lg text-sm font-mono bg-[var(--color-bg)] text-[var(--color-text)] border border-[var(--color-border)]';

  return (
    <section className="bg-[var(--color-card)] rounded-lg p-6 border border-[var(--color-border)]" data-testid="voice-entry-settings">
      <h2 className="text-lg font-semibold text-[var(--color-text)] mb-2">{t('settings.voiceEntry.title')}</h2>
      <p className="text-sm text-[var(--color-text-muted)] mb-4">{t('settings.voiceEntry.description')}</p>

      <label className="block text-sm font-medium text-[var(--color-text)] mb-1" htmlFor="voice-engine">{t('settings.voiceEntry.engine')}</label>
      <select
        id="voice-engine"
        value={engine}
        onChange={(e) => { setEngine(e.target.value as Engine); setStatus({ kind: 'idle' }); }}
        className="w-full px-3 py-2 rounded-lg text-sm bg-[var(--color-bg)] text-[var(--color-text)] border border-[var(--color-border)]"
      >
        {ENGINES.map((id) => <option key={id} value={id}>{t(`settings.voiceEntry.engines.${id}`)}</option>)}
      </select>
      <p className="text-xs text-[var(--color-text-muted)] mt-1 mb-4">{t(`settings.voiceEntry.engineHints.${engine}`)}</p>

      {desktop && (
        <div className="space-y-3 mb-4">
          <div className="flex gap-3 items-center">
            <label className="w-40 text-sm text-[var(--color-text)]" htmlFor="voice-ptt">{t('settings.voiceEntry.ptt')}</label>
            <input id="voice-ptt" value={ptt} onChange={(e) => { setPtt(e.target.value); setStatus({ kind: 'idle' }); }} className={inputClass} />
          </div>
          <div className="flex gap-3 items-center">
            <label className="w-40 text-sm text-[var(--color-text)]" htmlFor="voice-stop">{t('settings.voiceEntry.stop')}</label>
            <input id="voice-stop" value={stop} onChange={(e) => { setStop(e.target.value); setStatus({ kind: 'idle' }); }} className={inputClass} />
          </div>
          <p className="text-xs text-[var(--color-text-muted)]">{t('settings.voiceEntry.shortcutHint')}</p>
        </div>
      )}

      <button onClick={save} className="btn-md btn-primary">{t('settings.voiceEntry.save')}</button>
      {status.kind !== 'idle' && (
        <p className={`text-xs mt-2 ${status.kind === 'saved' ? 'text-[var(--color-text-muted)]' : 'text-[var(--color-error)]'}`} data-testid="voice-entry-status">
          {status.kind === 'saved' && t('settings.voiceEntry.saved')}
          {status.kind === 'error' && (status.reason ? t('settings.voiceEntry.errorWithReason', { reason: status.reason }) : t('settings.voiceEntry.error'))}
          {status.kind === 'unregistered' && t('settings.voiceEntry.unregistered', { reason: status.reason })}
        </p>
      )}
    </section>
  );
}
