/**
 * ReadNote — one line of the Runs view that says what could not be read, with "Try again".
 *
 * Pressed, the button says it reads for AGAIN_MS: the page's polls do not say when one answer
 * is over, and a read that fails again would otherwise change nothing on screen. When the read
 * works the line goes away, and a focus that was on its button goes to the page's head.
 *
 * Exports: ReadNote, AGAIN_MS
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Act } from '../../look';

export const AGAIN_MS = 1500;

export function ReadNote({ text, onAgain, testid }: { text: string; onAgain: () => void; testid: string }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const line = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (!busy) return undefined;
    const id = window.setTimeout(() => setBusy(false), AGAIN_MS);
    return () => window.clearTimeout(id);
  }, [busy]);
  useEffect(() => {
    const page = line.current?.closest('.sh-runs');
    return () => {
      requestAnimationFrame(() => {
        if (document.activeElement && document.activeElement !== document.body) return;
        page?.querySelector<HTMLElement>('[data-testid="place-title"]')?.focus({ preventScroll: true });
      });
    };
  }, []);
  return (
    <p ref={line} className="sh-note" role="status" data-testid={testid}>{text}{' '}
      <Act small icon="refresh" aria-busy={busy || undefined} onClick={() => { if (busy) return; setBusy(true); onAgain(); }}>
        {t(busy ? 'swarmOut.loading' : 'swarmOut.hiveTab.tryAgain')}</Act></p>
  );
}
