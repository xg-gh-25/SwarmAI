/**
 * StagedChanges — an agent's change to a file read into every prompt, kept back until the
 * person decides it: one block per change the item names, the newest first, each with what it
 * changes and its own Adopt / Discard (backend routers/context_staging, both person-only). One
 * that can no longer be applied says why and has only Discard. The item is decided with the
 * last of them.
 *
 * The text of a change may be an injected instruction: plain text only, never sent to a chat.
 */
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';
import type { AttentionEntry } from '../../../services/attention';
import { contextStagingService, type StagedChange } from '../../../services/contextStaging';
import { agoText } from '../../layout/needYouParts';
import { OverlayError } from '../../layout/OverlayState';
import { contextFile, stagedIds } from './item';
import { useAct } from './deciding';
import { Acts, Diff, ErrorLine, OpenFile, bodyOf } from './parts';

const STAGED_KEY = ['overlay', 'needs-you', 'context-staging'] as const;

export function StagedChanges({ it, aside }: { it: AttentionEntry; aside: ReactNode }) {
  const { t } = useTranslation();
  // one for all of them: while one is decided the others wait, so the last is known to be the last
  const act = useAct(it);
  const [asked, setAsked] = useState<string | null>(null);
  const q = useQuery({ queryKey: STAGED_KEY, queryFn: () => contextStagingService.list(), staleTime: 0 });
  const wanted = new Set(stagedIds(it));
  const changes = (q.data ?? []).filter((c) => wanted.has(c.id))
    .sort((a, b) => String(b.staged_at ?? '').localeCompare(String(a.staged_at ?? '')));
  return (
    <div data-testid="staged-changes">
      {q.isPending ? <p className="bt-note">{t('needYou.staged.loading')}</p>
        : !q.data ? <OverlayError compact className="mt-3" testid="staged-load-error" retryTestid="staged-load-retry" message={t('ui.NeedsPage.changeUnread')} onRetry={() => { void q.refetch(); }} />
          : changes.length === 0 ? <p className="bt-note">{t('needYou.staged.none')}</p>
            : changes.map((c, i) => <Change key={c.id} change={c} index={i} total={changes.length} act={act} error={asked === c.id ? act.error : ''} onAct={() => setAsked(c.id)} />)}
      {/* a change to the product's own template is not in the workspace: no file to open */}
      <Acts aside={<>{isWorkspaceFile(changes[0]) && <OpenFile file={contextFile(changes[0].name)} />}{aside}</>} />
    </div>
  );
}

/** In the workspace's own folder of such files (the backend also guards others of that name). */
const isWorkspaceFile = (c: StagedChange | undefined) => c?.location === 'context' && /[\\/]SwarmWS[\\/]\.context[\\/][^\\/]+$/.test(c.path ?? '');

function Change({ change, index, total, act: { busy, run }, error, onAct }: { change: StagedChange; index: number; total: number;
  act: ReturnType<typeof useAct>; error: string; onAct: () => void }) {
  const { t } = useTranslation();
  const age = agoText(t, change.staged_at);
  const lines = bodyOf(change.diff).filter((l) => /^[+-]/.test(l)).length;
  const adopt = t('needYou.staged.adopt', { file: change.name });
  const discard = t('needYou.staged.discard');
  // the item goes with its last change
  const act = (what: 'adopt' | 'discard', said: string) => { onAct(); void run(`${what}:${change.id}`, () => contextStagingService[what](change.id), total === 1 ? said : undefined); };
  return (
    <div className="ny-change" data-testid="staged-change" data-id={change.id}>
      <p className="bt-note">
        {total > 1 && `${t('needYou.staged.nth', { n: index + 1, total })}${index === 0 ? ` (${t('needYou.staged.newest')})` : ''} · `}
        {age && `${t('needYou.staged.proposed', { ago: age })} · `}{t('needYou.staged.lines', { count: lines })}
      </p>
      <Diff diff={change.diff} testid="staged-diff" />
      {!change.adoptable && change.why_not_adoptable && <p className="bt-note" data-tone="warning">{change.why_not_adoptable}</p>}
      <Acts>
        {change.adoptable && (
          <button type="button" className="btn-md btn-primary" disabled={busy !== null} data-testid="staged-adopt"
            onClick={() => act('adopt', adopt)}>{busy === `adopt:${change.id}` ? t('needYou.staged.adopting') : adopt}</button>
        )}
        <button type="button" className="btn-md btn-secondary" disabled={busy !== null} data-testid="staged-discard"
          onClick={() => act('discard', discard)}>{busy === `discard:${change.id}` ? t('needYou.staged.discarding') : discard}</button>
      </Acts>
      <ErrorLine error={error || change.last_error || ''} testid="staged-error" />
    </div>
  );
}
