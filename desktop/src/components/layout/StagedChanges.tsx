/**
 * StagedChanges — the person decides a staged context-file change right on its Needs You
 * card: what it changes, then Adopt / Discard (backend routers/context_staging.py, both
 * person-only). Before this the card could only send a prompt to a chat, which then had
 * to show a question card: three steps for one yes/no, and no step at all when that chat
 * could not show the card.
 *
 * One block per staged change the item names (`dispatch.context.ids`), newest first: a
 * plain line saying when it was proposed and how long it is, the change itself (plain
 * text without the diff's headers, + lines green, - lines red, scrolls inside the card), then the two buttons. A
 * change that can no longer be applied says why and keeps only Discard. A refused adopt
 * (the file moved on, a guard) shows the backend's reason under the buttons.
 *
 * The staged text is untrusted: it is rendered as text only (React escapes it), never as
 * markdown and never sent to a chat.
 *
 * After a decision the Needs You queue is read again (the item goes once nothing is
 * pending for its file).
 *
 * @exports StagedChanges, stagedIds, bodyOf
 */
import { useState, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { AttentionEntry } from '../../services/attention';
import { contextStagingService, type StagedChange } from '../../services/contextStaging';
import { extractErrorResponse } from '../../services/api';
import { MUTED, agoText } from './needYouParts';

/** The staged change ids an item is about, or null when it is not a staged-change item. */
export function stagedIds(it: AttentionEntry): string[] | null {
  const ctx = it.dispatch?.context;
  if (ctx?.kind !== 'context_staged' || !Array.isArray(ctx.ids)) return null;
  return ctx.ids.filter((x): x is string => typeof x === 'string' && !!x);
}

const STAGED_KEY = ['overlay', 'needs-you', 'context-staging'] as const;

export function StagedChanges({ ids }: { ids: string[] }) {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: STAGED_KEY, queryFn: () => contextStagingService.list(), staleTime: 0 });
  const wanted = new Set(ids);
  const changes = (q.data ?? []).filter((c) => wanted.has(c.id))
    .sort((a, b) => String(b.staged_at ?? '').localeCompare(String(a.staged_at ?? '')));
  if (q.isPending) return <p className={`text-small ${MUTED}`}>{t('needYou.staged.loading')}</p>;
  if (q.isError) return <p className="text-small" style={{ color: 'var(--color-status-warning)' }}>{t('needYou.staged.loadFailed')}</p>;
  if (changes.length === 0) return <p className={`text-small ${MUTED}`}>{t('needYou.staged.none')}</p>;
  return (
    <div className="flex flex-col gap-3" data-testid="staged-changes">
      {changes.map((c, i) => <StagedChangeBlock key={c.id} change={c} index={i} total={changes.length} />)}
    </div>
  );
}

function StagedChangeBlock({ change, index, total }: { change: StagedChange; index: number; total: number }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [busy, setBusy] = useState<'adopt' | 'discard' | null>(null);
  const [error, setError] = useState('');
  const lines = bodyOf(change.diff);
  const changed = lines.filter((l) => /^[+-]/.test(l)).length;
  const age = agoText(t, change.staged_at);
  const act = async (what: 'adopt' | 'discard') => {
    setBusy(what);
    setError('');
    try {
      await (what === 'adopt' ? contextStagingService.adopt(change.id) : contextStagingService.discard(change.id));
      await qc.invalidateQueries({ queryKey: ['overlay', 'needs-you'] });
    } catch (e) {
      setError(extractErrorResponse(e).message);
    } finally {
      setBusy(null);
    }
  };
  return (
    <div data-testid="staged-change" data-id={change.id}>
      <p className={`text-small ${MUTED}`}>
        {total > 1 && <>{t('needYou.staged.nth', { n: index + 1, total })}{index === 0 ? ` (${t('needYou.staged.newest')})` : ''} · </>}
        {age ? `${t('needYou.staged.proposed', { ago: age })} · ` : ''}
        {t('needYou.staged.lines', { count: changed })}
      </p>
      <pre className="mt-1.5 max-h-72 overflow-auto rounded-md bg-[var(--color-bg-chrome)] px-2.5 py-2 font-mono text-[11.5px] leading-[1.5] whitespace-pre-wrap break-words"
        data-testid="staged-diff">
        {lines.map((l, n) => (
          <span key={n} className="block" style={lineStyle(l)}>{l || ' '}</span>
        ))}
      </pre>
      {!change.adoptable && change.why_not_adoptable && (
        <p className="mt-1.5 text-small" style={{ color: 'var(--color-status-warning)' }}>{change.why_not_adoptable}</p>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {change.adoptable && (
          <button type="button" className="btn-sm btn-primary" disabled={busy !== null}
            data-testid="staged-adopt" onClick={() => { void act('adopt'); }}>
            {busy === 'adopt' ? t('needYou.staged.adopting') : t('needYou.staged.adopt', { file: change.name })}
          </button>
        )}
        <button type="button" className="btn-sm btn-secondary" disabled={busy !== null}
          data-testid="staged-discard" onClick={() => { void act('discard'); }}>
          {busy === 'discard' ? t('needYou.staged.discarding') : t('needYou.staged.discard')}
        </button>
      </div>
      {(error || change.last_error) && (
        <p className="mt-1.5 text-small" role="alert" style={{ color: 'var(--color-status-warning)' }} data-testid="staged-error">
          {error || change.last_error}
        </p>
      )}
    </div>
  );
}

/** The diff without its own headers, which say nothing to the person: the file header
 *  (`--- ` and `+++ ` only before the first hunk, so a removed line that starts with `-- `
 *  is kept) and each hunk's `@@ ` line. */
export function bodyOf(diff: string): string[] {
  const out: string[] = [];
  let inHunk = false;
  for (const l of diff.split('\n')) {
    if (l.startsWith('@@ ')) { inHunk = true; continue; }
    if (!inHunk && (l.startsWith('--- ') || l.startsWith('+++ '))) continue;
    out.push(l);
  }
  return out;
}

/** + lines green, - lines red, the unchanged lines around them muted. */
function lineStyle(l: string): CSSProperties | undefined {
  if (l.startsWith('+')) return { color: 'var(--color-status-success)' };
  if (l.startsWith('-')) return { color: 'var(--color-status-error)' };
  return { color: 'var(--color-text-muted)' };
}
