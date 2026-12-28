/**
 * EverydayPage (Settings, Everyday) — how it looks (language, theme, accent colour), the voice
 * entry, the two folders and system notifications. Every change is saved when it is made; there
 * is no save button. Language, theme, accent and notifications are this window's own (kept in
 * it, at once); the voice entry and the folders are the app's settings.
 */
import { useTranslation } from 'react-i18next';
import { ACCENT_PRESETS, useTheme } from '../../../contexts/ThemeContext';
import { LANGUAGE_STORAGE_KEY } from '../../../i18n';
import { Icon } from '../../look';
import { Part, ReadFailed, Row, Seg, SetPage, type Landing } from '../kit';
import { useConfig } from '../settingsData';
import FoldersPart from './FoldersPart';
import NotificationsPart from './NotificationsPart';
import VoicePart from './VoicePart';

export default function EverydayPage({ at }: { at?: Landing }) {
  const { t, i18n } = useTranslation();
  const { theme, setTheme, accentColor, setAccentColor } = useTheme();
  const settings = useConfig();
  // stored so the next launch starts in this language (read by i18n/index.ts)
  const setLanguage = (lang: 'zh' | 'en') => {
    void i18n.changeLanguage(lang);
    localStorage.setItem(LANGUAGE_STORAGE_KEY, lang);
  };
  return (
    <SetPage at={at} title={t('ui.Settings.general')} sub={t('ui.Settings.generalSub')}>
      {settings.failed && <ReadFailed onRetry={settings.reload} testid="config-failed">{t('ui.Settings.configFailed')}</ReadFailed>}
      <Part icon="palette" hue={0} title={t('ui.Settings.looks')}>
        <Row title={t('ui.Settings.language')}>
          <Seg testid="language" label={t('ui.Settings.language')} value={i18n.language?.startsWith('zh') ? 'zh' : 'en'} onChange={setLanguage}
            items={[{ key: 'zh', label: t('ui.Settings.language_zh') }, { key: 'en', label: t('ui.Settings.language_en') }]} />
        </Row>
        <Row title={t('ui.Settings.theme')}>
          <Seg testid="theme" label={t('ui.Settings.theme')} value={theme} onChange={setTheme}
            items={(['light', 'dark', 'system'] as const).map((key) => ({ key, label: t(`ui.Settings.theme_${key}`) }))} />
        </Row>
        <Row title={t('ui.Settings.accent')} note={t('ui.Settings.accentNote')}>
          <span className="st-dots" role="group" aria-label={t('ui.Settings.accent')}>
            {ACCENT_PRESETS.map((p) => (
              <button key={p.id} type="button" aria-pressed={accentColor === p.id} aria-label={t(p.labelKey)} title={t(p.labelKey)}
                style={{ backgroundColor: p.color }} onClick={() => setAccentColor(p.id)} data-testid={`accent-${p.id}`}>
                {accentColor === p.id && <Icon n="check" size="xs" />}
              </button>
            ))}
          </span>
        </Row>
      </Part>
      <VoicePart settings={settings} />
      <FoldersPart settings={settings} />
      <NotificationsPart />
    </SetPage>
  );
}
