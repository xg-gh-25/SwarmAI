/**
 * Withdraw — "this is not right" about one entry. An entry a withdrawal can name (`anchor`) is
 * taken out of its document here, after the person confirmed, with their reason
 * (POST /ingestion/redact: a copy is kept). One that has none is a matter for a chat: the
 * request is written there and waits for the person to send it.
 *
 * Cmd/Ctrl+Enter confirms, Escape closes the question. What is after the entry in its list
 * takes the focus when it goes.
 *
 * @exports NotRight
 */
import { useRef, useState } from 'react';
import { useEscape } from '../../../hooks/useLayer';
import { useTranslation } from 'react-i18next';
import { ingestionService } from '../../../services/ingestion';
import { isApiError } from '../../../services/api';
import { modKeyLabel } from '../../../utils/platform';
import { say, useBrainPage } from './brainPageApi';
import { errorText } from './betterParts';

export interface Withdrawable { title: string; doc: string; anchor: string | null; brain: string | null; path: string | null; line?: number | null }

/** The next entry's button, else the one before, else what shows more of the list, else the
 *  page's title. */
function neighbour(from: HTMLElement | null): HTMLElement | null {
  const entry = from?.closest('.pl-entry');
  const list = Array.from(entry?.parentElement?.children ?? []);
  const others = list.filter((e) => e.classList.contains('pl-entry'));
  const at = others.indexOf(entry!);
  return (others[at + 1] ?? others[at - 1])?.querySelector<HTMLElement>('button') ?? list.find((e): e is HTMLElement => e.tagName === 'BUTTON')
    ?? entry?.closest('.place-page')?.querySelector<HTMLElement>('[data-testid="place-title"]') ?? null;
}

/** The button, and the question it opens under it. `onGone`: the entry stays where it is and is
 *  marked, so the focus goes to its own line; without it, it leaves its list. */
export function NotRight({ entry, onGone, testid = 'entry-wrong' }: { entry: Withdrawable; onGone?: () => void; testid?: string }) {
  const { t } = useTranslation();
  const { toChat, withdrawn } = useBrainPage();
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const button = useRef<HTMLButtonElement>(null);
  const question = useRef<HTMLDivElement>(null);
  const { anchor } = entry;

  const ask = () => {
    if (anchor) { setAsking(true); return; }
    const where = entry.path ? `${entry.path}${entry.line ? `:${entry.line}` : ''}` : entry.doc;
    toChat(t('ui.BrainPage.wrongPrompt', { title: entry.title, where }), false);
  };
  // while it is sent the question stays: a refusal is said in it
  const leave = () => { if (busy) return; setAsking(false); setError(''); button.current?.focus(); };
  // its own layer: the button that was clicked is disabled while it is sent, and a browser then
  // leaves the focus nowhere, where Escape would close the page
  useEscape(asking, leave, question);
  /** Still at this entry; whoever went on meanwhile is left where they are. */
  const here = () => document.activeElement === document.body || !!button.current?.closest('.pl-entry')?.contains(document.activeElement);
  const withdraw = async () => {
    if (!anchor || busy) return;
    setBusy(true); setError('');
    try {
      await ingestionService.redact(anchor, reason.trim().replace(/\s+/g, ' ') || t('ui.BrainPage.defaultReason'));
    } catch (e) {
      const why = isApiError(e) && e.statusCode === 409 ? t('ui.BrainPage.withdrawStale') : t('ui.BrainPage.withdrawFailed', { error: errorText(e) });
      if (!question.current) { say(why, 'warning'); return; }       // the entry was closed meanwhile
      setError(why);
      setBusy(false);
      if (here()) question.current.querySelector('textarea')?.focus();
      return;
    }
    if (here()) (onGone ? button.current?.closest('.pl-entry')?.querySelector('button') : neighbour(button.current))?.focus({ preventScroll: true });
    onGone?.();
    say(t('ui.BrainPage.withdrew', { title: entry.title, doc: entry.doc }));
    withdrawn(anchor, entry.brain);
  };

  return (
    <>
      <button ref={button} type="button" className="btn-sm btn-ghost" aria-expanded={anchor ? asking : undefined} data-testid={testid}
        onClick={() => (asking ? leave() : ask())}>{t('ui.BrainPage.notRight')}</button>
      {asking && (
        <div ref={question} className="br-ask" data-testid="withdraw-ask">
          <p>{t('ui.BrainPage.withdrawText', { doc: entry.doc })}</p>
          <textarea className="bt-draft" rows={2} autoFocus value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)}
            placeholder={t('ui.BrainPage.withdrawWhy')} aria-label={t('ui.BrainPage.withdrawWhy')} data-testid="withdraw-reason"
            onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void withdraw(); } }} />
          {error && <p className="bt-note" data-tone="error" role="alert" data-testid="withdraw-error">{error}</p>}
          <div className="bt-acts">
            <button type="button" className="btn-sm btn-danger" disabled={busy} title={`${modKeyLabel()}↵`} onClick={() => void withdraw()} data-testid="withdraw-yes">{t('ui.BrainPage.withdraw')}</button>
            <button type="button" className="btn-sm btn-ghost" disabled={busy} onClick={leave} data-testid="withdraw-no">{t('common.button.cancel')}</button>
          </div>
        </div>
      )}
    </>
  );
}
