/**
 * VoicePart (Settings, Everyday) — the voice entry (design docs/design/2026-12-18-computer-use.md
 * §3.5): who turns speech into text (`voice_stt_engine`), and on the desktop the push-to-talk
 * and stop shortcuts (`voice_ptt_shortcut`, `voice_stop_shortcut`).
 *
 * A shortcut is first given to the voice entry to register (voice/VoiceEntry) and stored only
 * when the system took it. The stop shortcut is registered only while an app is operated: one
 * the system refuses then is said on the voice overlay. One the
 * backend then refuses gives the voice entry back the ones it held. Two changes never
 * interleave: each starts from the pair the one before it left.
 */
import { useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { isDesktop } from '../../../services/tauri';
import { DEFAULT_SHORTCUTS } from '../../../voice/voiceEntryController';
import { SHORTCUTS_CHANGED_EVENT, type ShortcutsChangedDetail } from '../../../voice/VoiceEntry';
import type { SettingsConfig } from '../../../services/settings';
import { Part, Row, SavedText, Seg, useSave } from '../kit';
import type { Config } from '../settingsData';

const ENGINES = ['transcribe', 'sensevoice'] as const;
type Engine = (typeof ENGINES)[number];
type Shortcuts = typeof DEFAULT_SHORTCUTS;

/** Ask the voice entry to re-register; resolves with its error, or null (also when it is not mounted). */
function reRegister({ ptt, stop }: Shortcuts): Promise<string | null> {
  return new Promise((resolve) => {
    let answered = false;
    const done = (error: string | null) => { answered = true; resolve(error); };
    window.dispatchEvent(new CustomEvent<ShortcutsChangedDetail>(SHORTCUTS_CHANGED_EVENT, { detail: { ptt, stop, done } }));
    setTimeout(() => { if (!answered) resolve(null); }, 3000);
  });
}

const text = (v: unknown, otherwise: string) => (typeof v === 'string' && v ? v : otherwise);
const shortcutsOf = (c: SettingsConfig): Shortcuts => ({
  ptt: text(c.voicePttShortcut, DEFAULT_SHORTCUTS.ptt), stop: text(c.voiceStopShortcut, DEFAULT_SHORTCUTS.stop),
});

export default function VoicePart({ settings: { config, put } }: { settings: Config }) {
  const { t } = useTranslation();
  const stored = config && shortcutsOf(config);
  const engine: Engine = ENGINES.find((e) => e === config?.voiceSttEngine) ?? 'transcribe';
  /** in a browser the machine is the one SwarmAI runs on, not the one the person sits at */
  const here = isDesktop() ? '' : 'Web';
  const engineSave = useSave();
  const pttSave = useSave();
  const stopSave = useSave();
  /** the pair the voice entry holds, once a change was made here */
  const held = useRef<Shortcuts | null>(null);
  const turn = useRef<Promise<unknown>>(Promise.resolve());

  const change = (which: keyof Shortcuts, value: string) => {
    const mine = turn.current.then(async () => {
      const before = held.current ?? stored ?? DEFAULT_SHORTCUTS;
      const want = { ...before, [which]: value };
      if (want.ptt.toLowerCase() === want.stop.toLowerCase()) throw new Error(t(which === 'ptt' ? 'ui.Settings.shortcutIsStop' : 'ui.Settings.shortcutIsPtt'));
      const reason = await reRegister(want);
      if (reason) throw new Error(t('ui.Settings.shortcutTaken', { reason }));
      try {
        await put({ voicePttShortcut: want.ptt, voiceStopShortcut: want.stop });
      } catch (e) {
        await reRegister(before);
        throw e;
      }
      held.current = want;
    });
    turn.current = mine.catch(() => undefined);
    return mine;
  };

  return (
    <Part icon="mic" hue={2} title={t('ui.Settings.voice')} testid="voice-entry-settings">
      <Row title={t('ui.Settings.engine')} note={config && t(`ui.Settings.engineNote_${engine}${engine === 'sensevoice' ? here : ''}`)} save={engineSave.save} testid="voice-engine">
        <Seg testid="voice-engine-pick" label={t('ui.Settings.engine')} value={config ? engine : null} disabled={!config}
          items={ENGINES.map((key) => ({ key, label: t(`ui.Settings.engine_${key}${key === 'sensevoice' ? here : ''}`) }))}
          onChange={(voiceSttEngine) => { void engineSave.run(() => put({ voiceSttEngine })); }} />
      </Row>
      {isDesktop() && (
        <>
          <Row title={t('ui.Settings.ptt')} note={t('ui.Settings.pttNote')} save={pttSave.save} testid="voice-ptt">
            <SavedText testid="voice-ptt-field" label={t('ui.Settings.ptt')} value={stored?.ptt} placeholder={DEFAULT_SHORTCUTS.ptt}
              onSave={(v) => pttSave.run(() => change('ptt', v))} />
          </Row>
          <Row title={t('ui.Settings.stop')} note={t('ui.Settings.stopNote')} save={stopSave.save} testid="voice-stop">
            <SavedText testid="voice-stop-field" label={t('ui.Settings.stop')} value={stored?.stop} placeholder={DEFAULT_SHORTCUTS.stop}
              onSave={(v) => stopSave.run(() => change('stop', v))} />
          </Row>
        </>
      )}
    </Part>
  );
}
