/**
 * Shared pieces of Needs You (design Knowledge/Mockups/2026-11-24-needs-you-redesign.html):
 * how long ago something was, and how Swarm carries one
 * of its items (AutoState: Needs You and what Swarm is fixing, places/brain/betterFixes, show
 * the same state).
 *
 * Exports: agoText, AutoState, autoStateOf
 */
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import type { AttentionEntry } from '../../services/attention';

/** How long ago an ISO time was, in the user's language ("12 min", "5 h", "3 d"); null
 *  for an unknown or future time. */
export function agoText(t: TFunction, iso: string | null | undefined, now = Date.now()): string | null {
  if (!iso) return null;
  const at = new Date(iso).getTime();
  if (Number.isNaN(at) || at > now + 60_000) return null;
  const min = Math.max(1, Math.round((now - at) / 60_000));
  if (min < 60) return t('needYou.ago.min', { count: min });
  const h = Math.round(min / 60);
  if (h < 48) return t('needYou.ago.h', { count: h });
  return t('needYou.ago.d', { count: Math.round(h / 24) });
}

/** The colour of a Swarm item's state: on it and next up in the Swarm zone colour, done in
 *  success, not resolved in warning, handed to the person in warning (plain text, never a chip). */
const STATE_COLOR: Record<string, string> = {
  queued: 'var(--color-text-secondary)',
  running: 'var(--color-zone-cognitive)',
  resolved: 'var(--color-status-success)',
  not_resolved: 'var(--color-status-warning)',
  person: 'var(--color-status-warning)',
};

/** The state Swarm carries an item in (backend core/attention_auto.apply_records); an item
 *  with no record yet is next up. `person`: its attempts are spent and it is the person's. */
export function autoStateOf(it: AttentionEntry): string {
  return it.auto?.state ?? 'queued';
}

/** One item's state, attempts and when, read-only: no button, Swarm carries it itself.
 *  `person` is shown only where the caller lets it through (`showPerson`), else as queued. */
export function AutoState({ it, showPerson = false, testid = 'needs-you-auto' }: {
  it: AttentionEntry; showPerson?: boolean; testid?: string;
}) {
  const { t, i18n } = useTranslation();
  const raw = autoStateOf(it);
  const state = raw === 'person' && !showPerson ? 'queued' : raw;
  const when = agoText(t, it.auto?.at ?? null);
  // fixed, and only the count behind it is still red: say when it clears, not that it is over
  const clears = state === 'resolved' && it.auto?.clearsAt ? new Date(it.auto.clearsAt) : null;
  const clearsText = clears && !Number.isNaN(clears.getTime())
    ? t('needYou.auto.clears', { when: clears.toLocaleString(i18n.language,
      { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) })
    : null;
  return (
    <span className="inline-flex items-center whitespace-nowrap text-small font-semibold" data-testid={testid}
      data-state={state} style={{ color: STATE_COLOR[state] }}>
      {state === 'running' && (
        <span aria-hidden className="so-live mr-1.5 inline-block h-1.5 w-1.5 rounded-full" style={{ background: 'var(--color-zone-cognitive)' }} />
      )}
      {clearsText ? `✓ ${clearsText}` : state === 'resolved' ? `✓ ${t('needYou.auto.resolved')}` : t(`needYou.auto.${state}`)}
      {it.auto && it.auto.attempts > 0 && state !== 'resolved' && (
        <span className="whitespace-pre font-normal"> · {t('needYou.auto.attempts', { count: it.auto.attempts })}</span>
      )}
      {when && <span className="whitespace-pre font-normal"> · {when}</span>}
    </span>
  );
}
