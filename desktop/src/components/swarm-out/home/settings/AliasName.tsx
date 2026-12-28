/**
 * AliasName — a machine's name on its row, editable in place.
 *
 * Exports: AliasName
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { problemOf } from '../../../../services/awsAccount';
import { TONE_VAR } from '../../tone';
import { machineName, machineRawName } from '../../where';
import { dim, muted } from './parts';

/** A machine's name on its card, editable in place: the person's alias (or the raw name when
 *  it has none) in 16 px, a small edit control that appears on hover; under it the raw name
 *  (while an alias is shown) and the carrier word in dim monospace. Click the control, type,
 *  Enter saves (empty clears), Esc cancels; what the route refuses (too long, a control
 *  character, a name another machine has) shows inline. */
export function AliasName({ machine, onSave, carrier }: {
  machine: { name: string; alias?: string | null };
  onSave: (alias: string | null) => Promise<unknown>;
  /** the carrier word after the raw name ("SSH", "EC2") */
  carrier?: string;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState<string | null>(null);   // null: not editing
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const shown = machineName(machine);
  const raw = machineRawName(machine);
  // the field took the focus with it when it closed: back to the button that opened it (not
  // when the person has gone on to something else meanwhile)
  const pencil = useRef<HTMLButtonElement>(null);
  const [closed, setClosed] = useState(0);
  useEffect(() => { if (closed && (!document.activeElement || document.activeElement === document.body)) pencil.current?.focus({ preventScroll: true }); }, [closed]);
  const cancel = () => { setText(null); setError(null); setClosed((n) => n + 1); };
  const save = async () => {
    if (text == null || saving) return;
    setSaving(true); setError(null);
    try { await onSave(text.trim() ? text.trim() : null); cancel(); } catch (e) { setError(problemOf(e).message); }
    finally { setSaving(false); }
  };
  if (text != null) {
    return (
      <div className="flex flex-col gap-1 min-w-0">
        <input autoFocus value={text} readOnly={saving} aria-busy={saving || undefined} maxLength={64} data-testid="so-alias-input"
          aria-label={t('swarmOut.alias.label', { name: machine.name })} placeholder={t('swarmOut.alias.placeholder')}
          className="w-full max-w-[260px] border border-[var(--color-border)] rounded-md px-2 py-0.5 bg-[var(--color-card)] text-body"
          onChange={(ev) => setText(ev.target.value)}
          onKeyDown={(ev) => {
            if (ev.key === 'Enter') { ev.preventDefault(); void save(); }
            if (ev.key === 'Escape') { ev.preventDefault(); cancel(); }
          }} />
        <span className={`text-small ${error ? '' : muted}`} style={error ? { color: TONE_VAR.error } : undefined}
          data-testid={error ? 'so-alias-error' : 'so-alias-hint'}>{error ?? t('swarmOut.alias.hint', { name: machine.name })}</span>
      </div>
    );
  }
  return (
    <div className="flex flex-col min-w-0">
      <span className="group/name flex items-center gap-1 min-w-0">
        <span className="sh-mach-name truncate" title={raw} data-testid="so-machine-name">{shown}</span>
        <button type="button" ref={pencil} onClick={() => { setError(null); setText(machine.alias ?? ''); }}
          aria-label={t('swarmOut.alias.edit', { name: machine.name })} title={t('swarmOut.alias.edit', { name: machine.name })}
          className="icon-btn flex-none opacity-0 group-hover/name:opacity-100 focus-visible:opacity-100"
          data-testid="so-alias-edit"><span className="material-symbols-outlined icon-sm" aria-hidden>edit</span></button>
      </span>
      {(raw || carrier) && (
        <span className={`text-small font-mono ${dim} truncate`} data-testid="so-machine-sub">
          {raw && <span data-testid="so-machine-raw">{raw}</span>}{raw && carrier ? ' · ' : ''}{carrier}
        </span>
      )}
    </div>
  );
}
