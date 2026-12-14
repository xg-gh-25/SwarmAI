/**
 * General settings tab: Language + Theme + Accent + the repository workspace.
 *
 * Extracted from SettingsPage.tsx — same UI, scoped to its own tab. The repository
 * workspace (`repos_dir`) is where `artifact_cli bind --url` clones a Brain's code
 * repository (backend core/repo_placement.py). In-place editing
 * (`worktree_inplace_markers`) lists the markers whose repositories a pipeline run edits
 * in place instead of in its own worktree (backend core/run_worktree.py
 * `parse_inplace_markers`); it is saved whole, and the backend's refusal is shown with
 * each problem on the row it names.
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { settingsService } from '../../services/settings';
import { isApiError } from '../../services/api';
import { useTheme, ACCENT_PRESETS } from '../../contexts/ThemeContext';
import { LANGUAGE_STORAGE_KEY } from '../../i18n';

/** One in-place marker row; `id` keys the row in the list (assigned here, never from its text). */
interface MarkerRow { id: number; parent: string; marker: string }

/** The most markers the backend accepts (backend core/run_worktree.py `_MAX_MARKERS`). */
const MAX_MARKERS = 32;

/** The markers the backend holds, as rows (an entry without a string `marker` is shown empty). */
function markerRows(value: unknown, nextId: () => number): MarkerRow[] {
  if (!Array.isArray(value)) return [];
  return value.map((entry) => {
    const e = (typeof entry === 'object' && entry !== null ? entry : {}) as { marker?: unknown; parent?: unknown };
    return {
      id: nextId(),
      parent: typeof e.parent === 'string' ? e.parent : '',
      marker: typeof e.marker === 'string' ? e.marker : '',
    };
  });
}

/** A problem the backend found, tied to the row it names (`rowId`), or to none. */
interface MarkerProblem { rowId: number | null; why: string }

/** The backend's refusal, one problem per entry. It names an entry by its 0-based index
 *  in the list sent (`worktree_inplace_markers[0]: ...`); every row is sent in order, so
 *  index i is `sent[i]`, kept by its id so the message follows the row when another row
 *  is removed. Text in any other form is kept as the backend wrote it. */
function markerProblems(detail: string, sent: MarkerRow[]): MarkerProblem[] {
  return detail.split('; ').filter(Boolean).map((part) => {
    const m = /^worktree_inplace_markers\[(\d+)\]: ([\s\S]*)$/.exec(part);
    const row = m ? sent[Number(m[1])] : undefined;
    return row && m ? { rowId: row.id, why: m[2] } : { rowId: null, why: part };
  });
}

/** Whether a settings reply holds the markers (the default is an empty list; null is none). */
function holdsMarkers(value: unknown): boolean {
  return Array.isArray(value) || value === null;
}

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

  // In-place markers. Save stays off until the current list was read: saving rows that
  // never loaded would replace the person's markers with an empty list. While a save
  // runs the rows are locked, so the list it returns replaces exactly the rows it sent.
  const rowId = useRef(0);
  const nextRowId = () => ++rowId.current;
  const [markers, setMarkers] = useState<MarkerRow[]>([]);
  const [markersLoaded, setMarkersLoaded] = useState(false);
  const [markersSaving, setMarkersSaving] = useState(false);
  const [markersDirty, setMarkersDirty] = useState(false);
  const [markersStatus, setMarkersStatus] = useState<'idle' | 'saved' | 'error' | 'loadError'>('idle');
  const [markersProblems, setMarkersProblems] = useState<MarkerProblem[]>([]);

  useEffect(() => {
    let alive = true;
    settingsService.getAPIConfiguration()
      .then((cfg) => {
        if (!alive) return;
        setReposDir(typeof cfg.reposDir === 'string' ? cfg.reposDir : '');
        // A backend without the field cannot store it: no editing, rather than a Save
        // that the backend drops silently.
        const value = cfg.worktreeInplaceMarkers;
        if (holdsMarkers(value)) {
          setMarkers(markerRows(value, nextRowId));
          setMarkersLoaded(true);
        } else {
          setMarkersStatus('loadError');
        }
      })
      .catch(() => { if (alive) { setReposStatus('error'); setMarkersStatus('loadError'); } });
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

  // An edit clears "Saved" but keeps a refusal on screen until the next Save, so the
  // reasons for the other rows stay readable while one is fixed.
  const markersEdited = () => {
    setMarkersDirty(true);
    setMarkersStatus((st) => (st === 'saved' ? 'idle' : st));
  };
  const editMarker = (id: number, field: 'parent' | 'marker', value: string) => {
    setMarkers((rows) => rows.map((r) => (r.id === id ? { ...r, [field]: value } : r)));
    markersEdited();
  };
  const addMarker = () => {
    setMarkers((rows) => [...rows, { id: nextRowId(), parent: '', marker: '' }]);
    markersEdited();
  };
  const removeMarker = (id: number) => {
    setMarkers((rows) => rows.filter((r) => r.id !== id));
    setMarkersProblems((ps) => ps.filter((p) => p.rowId !== id));
    markersEdited();
  };
  const saveMarkers = async () => {
    // The whole list, trimmed; an empty parent is left out (it is optional).
    const list = markers.map((r) => {
      const parent = r.parent.trim();
      return parent ? { parent, marker: r.marker.trim() } : { marker: r.marker.trim() };
    });
    const sent = markers;
    setMarkersSaving(true);
    try {
      const cfg = await settingsService.updateAPIConfiguration({ worktreeInplaceMarkers: list });
      setMarkersProblems([]);
      if (holdsMarkers(cfg.worktreeInplaceMarkers)) {
        setMarkers(markerRows(cfg.worktreeInplaceMarkers, nextRowId));
        setMarkersDirty(false);
        setMarkersStatus('saved');
      } else {
        // A reply without the list does not say what was stored: keep the rows.
        setMarkersStatus('error');
      }
    } catch (e) {
      // A refusal (422: a malformed entry) carries the backend's reason as its message;
      // the rows stay as edited so the person can correct them.
      setMarkersProblems(isApiError(e) && e.statusCode < 500 ? markerProblems(e.message, sent) : []);
      setMarkersStatus('error');
    } finally {
      setMarkersSaving(false);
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

      {/* In-place editing */}
      <section className="bg-[var(--color-card)] rounded-lg p-6 border border-[var(--color-border)]">
        <h2 className="text-lg font-semibold text-[var(--color-text)] mb-2">{t('settings.inplace.title')}</h2>
        <p className="text-sm text-[var(--color-text-muted)] mb-4">{t('settings.inplace.description')}</p>
        <div className="space-y-3">
          {markers.length === 0 && markersLoaded && !markersDirty && (
            <p className="text-xs text-[var(--color-text-muted)]">{t('settings.inplace.empty')}</p>
          )}
          {markers.length > 0 && (
            <div className="flex gap-3 items-center text-xs text-[var(--color-text-muted)]">
              <span className="flex-1">{t('settings.inplace.parent')}</span>
              <span className="flex-1">{t('settings.inplace.marker')}</span>
              <span aria-hidden="true" className="btn-md btn-ghost invisible">{t('settings.inplace.remove')}</span>
            </div>
          )}
          {markers.map((row, i) => (
            <div key={row.id} className="flex gap-3 items-center">
              <input
                aria-label={t('settings.inplace.parentRow', { n: i + 1 })}
                value={row.parent}
                onChange={(e) => editMarker(row.id, 'parent', e.target.value)}
                disabled={markersSaving}
                placeholder={t('settings.inplace.parentPlaceholder')}
                className="flex-1 px-3 py-2 rounded-lg text-sm font-mono bg-[var(--color-bg)] text-[var(--color-text)] border border-[var(--color-border)]"
              />
              <input
                aria-label={t('settings.inplace.markerRow', { n: i + 1 })}
                value={row.marker}
                onChange={(e) => editMarker(row.id, 'marker', e.target.value)}
                disabled={markersSaving}
                placeholder={t('settings.inplace.markerPlaceholder')}
                className="flex-1 px-3 py-2 rounded-lg text-sm font-mono bg-[var(--color-bg)] text-[var(--color-text)] border border-[var(--color-border)]"
              />
              <button
                onClick={() => removeMarker(row.id)}
                disabled={markersSaving}
                aria-label={t('settings.inplace.removeRow', { n: i + 1 })}
                className="btn-md btn-ghost disabled:opacity-50"
              >
                {t('settings.inplace.remove')}
              </button>
            </div>
          ))}
        </div>
        <div className="flex gap-3 items-center mt-3">
          <button
            onClick={addMarker}
            disabled={!markersLoaded || markersSaving || markers.length >= MAX_MARKERS}
            className="btn-md btn-secondary disabled:opacity-50">
            {t('settings.inplace.add')}
          </button>
          <button onClick={saveMarkers} disabled={!markersLoaded || markersSaving} className="btn-md btn-primary disabled:opacity-50">
            {t('settings.inplace.save')}
          </button>
        </div>
        {markersStatus === 'error' && markersProblems.length > 0 ? (
          markersProblems.map((p, i) => (
            <p key={i} className="text-xs mt-2 text-[var(--color-error)]">
              {p.rowId === null
                ? p.why
                : t('settings.inplace.rowProblem', { n: markers.findIndex((r) => r.id === p.rowId) + 1, why: p.why })}
            </p>
          ))
        ) : markersStatus !== 'idle' && (
          <p className={`text-xs mt-2 ${markersStatus === 'saved' ? 'text-[var(--color-text-muted)]' : 'text-[var(--color-error)]'}`}>
            {t(`settings.inplace.${markersStatus}`)}
          </p>
        )}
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
