/**
 * The shared pieces of a Needs You card the person decides on (design
 * 2026-12-14-needs-you-direct-actions, rules 1-6):
 *   - `useAct`: runs one button's call, keeps the others off while it runs, reads the queue
 *     again after it (`['overlay','needs-you']`), and keeps a refused call's backend reason
 *     (`extractErrorResponse(e).message`) to show under the buttons;
 *   - `Confirm`: the inline confirm row an irreversible choice opens first (red tint,
 *     `btn-danger` + Cancel); nothing runs until it is confirmed;
 *   - `ErrorLine`, `AskSwarm` (the secondary "Ask Swarm in chat" button every person card
 *     keeps on the right: it fills the chat input with the item's prompt);
 *   - `ctxOf` and its readers: a card's decision data comes from `dispatch.context` only,
 *     never from the prompt text. Everything read there is untrusted: it is rendered as
 *     plain text (React escapes it), never as markdown.
 *
 * Only two button looks on these cards: `btn-primary` (at most one, the recommended or
 * most common choice) and `btn-secondary`; `btn-danger` only inside a confirm row (and the
 * table's one exception, the database discard).
 *
 * @exports useAct, Confirm, ErrorLine, AskSwarm, Buttons, ctxOf, promptOf, str, list, BTN_PRIMARY, BTN_SECONDARY, WARN_TEXT
 */
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import type { AttentionEntry } from '../../services/attention';
import { extractErrorResponse } from '../../services/api';

export const BTN_PRIMARY = 'btn-sm btn-primary disabled:opacity-50';
export const BTN_SECONDARY = 'btn-sm btn-secondary disabled:opacity-50';

export const WARN_TEXT = { color: 'var(--color-status-warning)' } as const;

/** The item's structured decision data (`dispatch.context`), or an empty record. */
export function ctxOf(it: AttentionEntry): Record<string, unknown> {
  const ctx = it.dispatch?.context;
  return ctx && typeof ctx === 'object' ? ctx : {};
}

/** The item's prompt (its `dispatch.message`, else its title): what a card sends or puts in
 *  the chat input. The same rule as NeedsYouRow.needsYouPrompt, kept here so the
 *  decisions do not import the row (which imports them). */
export function promptOf(it: AttentionEntry): string {
  return it.dispatch?.message || it.title;
}

/** A context field as a non-empty string, else ''. */
export function str(v: unknown): string {
  return typeof v === 'string' ? v : '';
}

/** A context field as a list of records (the rows a card lists), else []. */
export function list(v: unknown): Array<Record<string, unknown>> {
  return Array.isArray(v) ? v.filter((x): x is Record<string, unknown> => !!x && typeof x === 'object') : [];
}

/** One card's action state: which button runs, and the refused call's reason. */
export function useAct() {
  const qc = useQueryClient();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState('');
  /** Run *fn* for button *key*; on success read the queue again (unless *refresh* is false). */
  const run = async (key: string, fn: () => Promise<unknown>, refresh = true): Promise<boolean> => {
    setBusy(key);
    setError('');
    try {
      await fn();
      if (refresh) await qc.invalidateQueries({ queryKey: ['overlay', 'needs-you'] });
      return true;
    } catch (e) {
      setError(extractErrorResponse(e).message);
      return false;
    } finally {
      setBusy(null);
    }
  };
  return { busy, error, run, setError };
}

/** The refused call's reason, under the buttons. */
export function ErrorLine({ error }: { error: string }) {
  if (!error) return null;
  return <p className="mt-1.5 text-small break-words" role="alert" style={WARN_TEXT} data-testid="needs-you-decide-error">{error}</p>;
}

/** The inline confirm row an irreversible choice opens before it runs. */
export function Confirm({ what, consequence, onConfirm, onCancel, busy, testid }: {
  what: string; consequence: string; onConfirm: () => void; onCancel: () => void; busy: boolean; testid: string;
}) {
  const { t } = useTranslation();
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 rounded-md px-2.5 py-2" role="group" data-testid={`${testid}-confirm`}
      style={{ background: 'color-mix(in srgb, var(--color-status-error) 9%, transparent)' }}>
      <span className="min-w-0 flex-1 text-small" style={{ color: 'var(--color-status-error)' }}>
        {t('needYou.decide.sure')} {consequence}
      </span>
      <button type="button" className="btn-sm btn-danger disabled:opacity-50" disabled={busy}
        data-testid={`${testid}-confirm-yes`} onClick={onConfirm}>{what}</button>
      <button type="button" className={BTN_SECONDARY} disabled={busy}
        data-testid={`${testid}-confirm-no`} onClick={onCancel}>{t('needYou.decide.cancel')}</button>
    </div>
  );
}

/** The secondary "Ask Swarm in chat" every person card keeps, pushed to the right. */
export function AskSwarm({ onAsk }: { onAsk: () => void }) {
  const { t } = useTranslation();
  return (
    <button type="button" className={`${BTN_SECONDARY} ml-auto`} data-testid="needs-you-ask-swarm"
      onClick={onAsk}>{t('needYou.askSwarm')}</button>
  );
}

/** A row of a card's buttons, with the ask button at its right end. */
export function Buttons({ children, ask }: { children: ReactNode; ask?: ReactNode }) {
  return <div className="mt-2.5 flex flex-wrap items-center gap-2">{children}{ask}</div>;
}
