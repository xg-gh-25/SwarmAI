/**
 * The in-place markers editor of Settings > General, the setting's one editor (app config
 * `worktree_inplace_markers`; configuration only the person may set, not one of the
 * decisions the Human settings tab lists): folder layouts whose repositories a pipeline run edits in
 * place instead of in its own worktree (backend core/run_worktree.py
 * `parse_inplace_markers`). A repository on a host the internal toolkit declares needs no
 * marker here: its code host profile carries them (`inplace_markers`).
 *
 * It starts from the list the settings read returned (`initial`), is saved whole
 * through PUT /settings (the person's route), and the backend's refusal is shown with each
 * problem on the row it names. While a save runs the rows are locked, so the list it
 * returns replaces exactly the rows it sent.
 */
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { settingsService } from '../../services/settings';
import { isApiError } from '../../services/api';

/** One marker row; `id` keys the row in the list (assigned here, never from its text). */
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

const inputClass = 'flex-1 min-w-0 px-2 py-1 rounded-md text-small font-mono bg-[var(--color-bg)] text-[var(--color-text)] border border-[var(--color-border)]';

export function InplaceMarkersEditor({ initial, onSaved }: { initial: unknown; onSaved?: () => void }) {
  const { t } = useTranslation();
  const rowId = useRef(0);
  const nextRowId = () => ++rowId.current;
  const [markers, setMarkers] = useState<MarkerRow[]>(() => markerRows(initial, nextRowId));
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [status, setStatus] = useState<'idle' | 'saved' | 'error'>('idle');
  const [problems, setProblems] = useState<MarkerProblem[]>([]);

  // An edit clears "Saved" but keeps a refusal on screen until the next Save, so the
  // reasons for the other rows stay readable while one is fixed.
  const edited = () => {
    setDirty(true);
    setStatus((st) => (st === 'saved' ? 'idle' : st));
  };
  const editMarker = (id: number, field: 'parent' | 'marker', value: string) => {
    setMarkers((rows) => rows.map((r) => (r.id === id ? { ...r, [field]: value } : r)));
    edited();
  };
  const addMarker = () => {
    setMarkers((rows) => [...rows, { id: nextRowId(), parent: '', marker: '' }]);
    edited();
  };
  const removeMarker = (id: number) => {
    setMarkers((rows) => rows.filter((r) => r.id !== id));
    setProblems((ps) => ps.filter((p) => p.rowId !== id));
    edited();
  };
  const save = async () => {
    // The whole list, trimmed; an empty parent is left out (it is optional).
    const list = markers.map((r) => {
      const parent = r.parent.trim();
      return parent ? { parent, marker: r.marker.trim() } : { marker: r.marker.trim() };
    });
    const sent = markers;
    setSaving(true);
    try {
      const cfg = await settingsService.updateAPIConfiguration({ worktreeInplaceMarkers: list });
      setProblems([]);
      if (holdsMarkers(cfg.worktreeInplaceMarkers)) {
        setMarkers(markerRows(cfg.worktreeInplaceMarkers, nextRowId));
        setDirty(false);
        setStatus('saved');
        onSaved?.();
      } else {
        // A reply without the list does not say what was stored: keep the rows.
        setStatus('error');
      }
    } catch (e) {
      // A refusal (422: a malformed entry) carries the backend's reason as its message;
      // the rows stay as edited so the person can correct them.
      setProblems(isApiError(e) && e.statusCode < 500 ? markerProblems(e.message, sent) : []);
      setStatus('error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div data-testid="inplace-markers">
      <div className="space-y-2">
        {markers.length === 0 && !dirty && (
          <p className="text-small text-[var(--color-text-muted)]">{t('settings.inplace.empty')}</p>
        )}
        {markers.length > 0 && (
          <div className="flex gap-2 items-center text-meta text-[var(--color-text-muted)]">
            <span className="flex-1">{t('settings.inplace.parent')}</span>
            <span className="flex-1">{t('settings.inplace.marker')}</span>
            <span aria-hidden="true" className="btn-sm btn-ghost invisible">{t('settings.inplace.remove')}</span>
          </div>
        )}
        {markers.map((row, i) => (
          <div key={row.id} className="flex gap-2 items-center">
            <input
              aria-label={t('settings.inplace.parentRow', { n: i + 1 })}
              value={row.parent}
              onChange={(e) => editMarker(row.id, 'parent', e.target.value)}
              disabled={saving}
              placeholder={t('settings.inplace.parentPlaceholder')}
              className={inputClass}
            />
            <input
              aria-label={t('settings.inplace.markerRow', { n: i + 1 })}
              value={row.marker}
              onChange={(e) => editMarker(row.id, 'marker', e.target.value)}
              disabled={saving}
              placeholder={t('settings.inplace.markerPlaceholder')}
              className={inputClass}
            />
            <button
              type="button"
              onClick={() => removeMarker(row.id)}
              disabled={saving}
              aria-label={t('settings.inplace.removeRow', { n: i + 1 })}
              className="btn-sm btn-ghost disabled:opacity-50"
            >
              {t('settings.inplace.remove')}
            </button>
          </div>
        ))}
      </div>
      <div className="flex gap-2 items-center mt-2">
        <button type="button" onClick={addMarker} disabled={saving || markers.length >= MAX_MARKERS}
          className="btn-sm btn-soft disabled:opacity-50">
          {t('settings.inplace.add')}
        </button>
        {dirty && (
          <button type="button" onClick={() => { void save(); }} disabled={saving} className="btn-sm btn-primary disabled:opacity-50">
            {t('settings.inplace.save')}
          </button>
        )}
      </div>
      {status === 'error' && problems.length > 0 ? (
        problems.map((p, i) => (
          <p key={i} role="alert" className="text-meta mt-1 text-[var(--color-status-warning)]">
            {p.rowId === null
              ? p.why
              : t('settings.inplace.rowProblem', { n: markers.findIndex((r) => r.id === p.rowId) + 1, why: p.why })}
          </p>
        ))
      ) : status !== 'idle' && (
        <p role={status === 'error' ? 'alert' : undefined}
          className={`text-meta mt-1 ${status === 'saved' ? 'text-[var(--color-text-muted)]' : 'text-[var(--color-status-warning)]'}`}>
          {t(`settings.inplace.${status}`)}
        </p>
      )}
    </div>
  );
}
