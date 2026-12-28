/**
 * rename — the short name the person gives a machine, changed among its commands: "Rename"
 * opens a field with its own save and cancel. Enter saves (empty clears), Esc cancels; what the
 * route refuses (too long, a control character, a name another machine has) shows under it.
 *
 * Exports: useRename
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { problemOf } from '../../../../services/awsAccount';
import { Act } from '../../../look';

/** The button, and the field it opens (null while it is closed). */
export function useRename(machine: { name: string; alias?: string | null }, onSave: (alias: string | null) => Promise<unknown>): { button: ReactNode; field: ReactNode } {
  const { t } = useTranslation();
  const [text, setText] = useState<string | null>(null);   // null: not editing
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // the field took the focus with it when it closed: back to the button that opened it (not
  // when the person has gone on to something else meanwhile)
  const pencil = useRef<HTMLButtonElement>(null);
  const [closed, setClosed] = useState(0);
  useEffect(() => { if (closed && (!document.activeElement || document.activeElement === document.body)) pencil.current?.focus({ preventScroll: true }); }, [closed]);
  const close = () => { setText(null); setError(null); setClosed((n) => n + 1); };
  const save = async () => {
    if (text == null || saving) return;
    setSaving(true); setError(null);
    try { await onSave(text.trim() ? text.trim() : null); close(); } catch (e) { setError(problemOf(e).message); }
    finally { setSaving(false); }
  };
  return {
    button: <Act small icon="edit" ref={pencil} aria-expanded={text != null} aria-label={t('swarmOut.alias.edit', { name: machine.name })}
      onClick={() => { setError(null); setText(text == null ? machine.alias ?? '' : null); }} data-testid="so-alias-edit">{t('swarmOut.alias.rename')}</Act>,
    field: text != null && (
      <div className="sh-ask">
        <div className="lk-acts">
          <input autoFocus value={text} readOnly={saving} aria-busy={saving || undefined} maxLength={64} data-testid="so-alias-input" className="sh-input"
            aria-label={t('swarmOut.alias.label', { name: machine.name })} placeholder={t('swarmOut.alias.placeholder')}
            onChange={(ev) => setText(ev.target.value)}
            onKeyDown={(ev) => {
              if (ev.key === 'Enter') { ev.preventDefault(); void save(); }
              if (ev.key === 'Escape') { ev.preventDefault(); close(); }
            }} />
          <Act small main icon="check" disabled={saving} onClick={() => void save()} data-testid="so-alias-save">{t('common.button.save')}</Act>
          <Act small onClick={close}>{t('swarmOut.setup.cancel')}</Act>
        </div>
        <p data-tone={error ? 'error' : undefined} role={error ? 'alert' : undefined} data-testid={error ? 'so-alias-error' : 'so-alias-hint'}>{error ?? t('swarmOut.alias.hint', { name: machine.name })}</p>
      </div>
    ),
  };
}
