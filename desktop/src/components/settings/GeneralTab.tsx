/**
 * General settings tab: Language + Theme + Accent + the repository workspace.
 *
 * Extracted from SettingsPage.tsx — same UI, scoped to its own tab. The repository
 * workspace (`repos_dir`) is where `artifact_cli bind --url` clones a Brain's code
 * repository (backend core/repo_placement.py). The in-place markers
 * (`worktree_inplace_markers`, InplaceMarkersEditor) are edited here: folder layouts the
 * internal toolkit does not declare (a toolkit's code host profiles carry their own), saved
 * through PUT /settings, which only the person may call. The worktree folder
 * (`worktree_base`) is its own section (WorktreeBaseSection).
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { settingsService } from '../../services/settings';
import { useTheme, ACCENT_PRESETS } from '../../contexts/ThemeContext';
import { LANGUAGE_STORAGE_KEY } from '../../i18n';
import WorktreeBaseSection from './WorktreeBaseSection';
import { InplaceMarkersEditor } from './InplaceMarkersEditor';

export default function GeneralTab() {
  const { t, i18n } = useTranslation();
  const { theme, setTheme, accentColor, setAccentColor } = useTheme();

  // Stored so the next launch starts in this language (read by i18n/index.ts).
  const handleLanguageChange = (lang: 'zh' | 'en') => {
    i18n.changeLanguage(lang);
    localStorage.setItem(LANGUAGE_STORAGE_KEY, lang);
  };

  const [reposDir, setReposDir] = useState('');
  const [reposStatus, setReposStatus] = useState<'idle' | 'saved' | 'error'>('idle');
  // the markers as the settings read returned them; undefined until read, null when it failed
  const [markers, setMarkers] = useState<unknown>(undefined);

  useEffect(() => {
    let alive = true;
    settingsService.getAPIConfiguration()
      .then((cfg) => {
        if (!alive) return;
        setReposDir(typeof cfg.reposDir === 'string' ? cfg.reposDir : '');
        setMarkers(Array.isArray(cfg.worktreeInplaceMarkers) ? cfg.worktreeInplaceMarkers : []);
      })
      .catch(() => { if (alive) { setReposStatus('error'); setMarkers(null); } });
    return () => { alive = false; };
  }, []);
  const saveReposDir = async () => {
    try {
      const cfg = await settingsService.updateAPIConfiguration({ reposDir: reposDir.trim() });
      setReposDir(typeof cfg.reposDir === 'string' ? cfg.reposDir : reposDir);
      setReposStatus('saved');
    } catch {
      setReposStatus('error');
    }
  };

  return (
    <div className="space-y-6">
      {/* Language */}
      <section className="bg-[var(--color-card)] rounded-lg p-6 border border-[var(--color-border)]">
        <h2 className="text-lg font-semibold text-[var(--color-text)] mb-2">{t('settings.language.title')}</h2>
        <p className="text-sm text-[var(--color-text-muted)] mb-4">{t('settings.language.description')}</p>
        <div className="flex gap-3">
          {(['zh', 'en'] as const).map((lang) => (
            <button
              key={lang}
              onClick={() => handleLanguageChange(lang)}
              className={`flex-1 px-4 py-3 rounded-lg text-sm font-medium transition-colors flex items-center justify-center gap-2 ${
                i18n.language === lang
                  ? 'bg-[var(--color-primary)] text-white'
                  : 'bg-[var(--color-bg)] text-[var(--color-text-muted)] border border-[var(--color-border)] hover:border-[var(--color-text-muted)]'
              }`}
            >
              {i18n.language === lang && <span className="material-symbols-outlined icon-xs">check</span>}
              {t(`settings.language.${lang}`)}
            </button>
          ))}
        </div>
      </section>

      {/* Theme */}
      <section className="bg-[var(--color-card)] rounded-lg p-6 border border-[var(--color-border)]">
        <h2 className="text-lg font-semibold text-[var(--color-text)] mb-2">{t('settings.theme.title')}</h2>
        <p className="text-sm text-[var(--color-text-muted)] mb-4">{t('settings.theme.description')}</p>
        <div className="flex gap-3">
          {([
            { id: 'light', icon: 'light_mode' },
            { id: 'dark', icon: 'dark_mode' },
            { id: 'system', icon: 'contrast' },
          ] as const).map((opt) => (
            <button
              key={opt.id}
              onClick={() => setTheme(opt.id)}
              className={`flex-1 px-4 py-3 rounded-lg text-sm font-medium transition-colors flex items-center justify-center gap-2 ${
                theme === opt.id
                  ? 'bg-[var(--color-primary)] text-white'
                  : 'bg-[var(--color-bg)] text-[var(--color-text-muted)] border border-[var(--color-border)] hover:border-[var(--color-text-muted)]'
              }`}
            >
              {theme === opt.id && <span className="material-symbols-outlined icon-xs">check</span>}
              <span className="material-symbols-outlined icon-xs">{opt.icon}</span>
              {t(`settings.theme.${opt.id}`)}
            </button>
          ))}
        </div>
      </section>

      {/* Repository workspace */}
      <section className="bg-[var(--color-card)] rounded-lg p-6 border border-[var(--color-border)]">
        <h2 className="text-lg font-semibold text-[var(--color-text)] mb-2">{t('settings.reposDir.title')}</h2>
        <p className="text-sm text-[var(--color-text-muted)] mb-4">{t('settings.reposDir.description')}</p>
        <div className="flex gap-3 items-center">
          <input
            aria-label={t('settings.reposDir.title')}
            value={reposDir}
            onChange={(e) => { setReposDir(e.target.value); setReposStatus('idle'); }}
            placeholder="~/SwarmAI-Repos"
            className="flex-1 px-3 py-2 rounded-lg text-sm font-mono bg-[var(--color-bg)] text-[var(--color-text)] border border-[var(--color-border)]"
          />
          <button
            onClick={saveReposDir}
            className="btn-md btn-primary disabled:opacity-50"
          >
            {t('settings.reposDir.save')}
          </button>
        </div>
        {reposStatus !== 'idle' && (
          <p className={`text-xs mt-2 ${reposStatus === 'error' ? 'text-[var(--color-error)]' : 'text-[var(--color-text-muted)]'}`}>
            {t(`settings.reposDir.${reposStatus}`)}
          </p>
        )}
      </section>

      {/* Worktree folder */}
      <WorktreeBaseSection />

      {/* In-place editing: folder layouts a pipeline run edits in place */}
      <section className="bg-[var(--color-card)] rounded-lg p-6 border border-[var(--color-border)]" data-testid="general-inplace">
        <h2 className="text-lg font-semibold text-[var(--color-text)] mb-2">{t('settings.inplace.title')}</h2>
        <p className="text-sm text-[var(--color-text-muted)] mb-4">{t('settings.inplace.description')}</p>
        {markers === null
          ? <p role="alert" className="text-meta text-[var(--color-status-warning)]">{t('settings.inplace.loadError')}</p>
          : markers !== undefined && <InplaceMarkersEditor initial={markers} />}
      </section>

      {/* Accent Color */}
      <section className="bg-[var(--color-card)] rounded-lg p-6 border border-[var(--color-border)]">
        <h2 className="text-lg font-semibold text-[var(--color-text)] mb-2">{t('settings.accent.title')}</h2>
        <p className="text-sm text-[var(--color-text-muted)] mb-4">{t('settings.accent.description')}</p>
        <div className="flex gap-3">
          {ACCENT_PRESETS.map((preset) => (
            <button
              key={preset.id}
              onClick={() => setAccentColor(preset.id)}
              className="flex flex-col items-center gap-1.5 group"
              title={t(preset.labelKey)}
            >
              <span
                className={`w-8 h-8 rounded-full transition-all ${
                  accentColor === preset.id
                    ? 'ring-2 ring-offset-2 ring-offset-[var(--color-card)] scale-110'
                    : 'hover:scale-110'
                }`}
                style={{
                  backgroundColor: preset.color,
                  ...(accentColor === preset.id ? { ['--tw-ring-color' as string]: preset.color } : {}),
                }}
              />
              <span className={`text-xs ${
                accentColor === preset.id ? 'text-[var(--color-text)]' : 'text-[var(--color-text-muted)]'
              }`}>
                {t(preset.labelKey)}
              </span>
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
