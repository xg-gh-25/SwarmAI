/**
 * ReturnPanel — a Hive run's commits back on this machine, reviewed before they land
 * (design docs/design/2026-10-28-project-agent-flow.md §7 ⑨).
 *
 * The decision it answers: do these changes go onto this machine's main branch?
 * "Fetch and review" takes the bundle back and checks it (backend core/hive_return.prepare;
 * nothing lands). The review shows the files with their line counts, the commits (their
 * subjects are the Hive's text, shown as data), and the files under the repository's
 * protected paths, listed apart to be read with care. A take-back whose base this machine
 * rewrote (``taken_back``) is shown with why and offers no landing, only "landed by hand".
 * "Approve landing" lands exactly the tip
 * shown (landing them is accepting the run: the big card's command panel shows this
 * panel for each repository, ``autoPrepare``). Not good enough is a re-run with a
 * correction or a discard, on the card. Building and testing the change is the
 * repository's own step, after this.
 *
 * @exports ReturnPanel
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService, type SwarmOutReturn } from '../../services/swarmOut';

const muted = 'text-[var(--color-text-muted)]';
const btn = 'btn-md btn-secondary disabled:opacity-50';

function errText(e: unknown): string {
  const d = (e as { detail?: unknown })?.detail;
  return typeof d === 'string' ? d : e instanceof Error ? e.message : String(e);
}

export function ReturnPanel({ dispatchId, url, autoPrepare = false, onLanded, onByHand }: {
  dispatchId: string; url: string;
  /** fetch and check at once (the command panel: the person already chose to accept) */
  autoPrepare?: boolean;
  onLanded?: () => void;
  /** taking them back or landing them was refused (a conflict, rewritten commits, more
   *  files than the review shows): the person may land them by hand instead */
  onByHand?: () => void;
}) {
  const { t } = useTranslation();
  const [rev, setRev] = useState<SwarmOutReturn | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try { await fn(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  const prepare = () => run(async () => { setRev(await swarmOutService.returnPrepare(dispatchId, url)); });
  const land = () => run(async () => {
    const out = await swarmOutService.returnLand(dispatchId, rev!.key, rev!.tip);
    setDone(out.landed ? t('swarmOut.return.landed', { into: out.into ?? 'main', head: out.head ?? '' }) : t('swarmOut.return.nothing'));
    onLanded?.();
  });
  const started = useRef(false);
  useEffect(() => {
    if (autoPrepare && !started.current) { started.current = true; void prepare(); }
  });

  if (done) return <div className="mt-1 text-[12px]" data-testid="swarm-out-return-done">{done}</div>;
  const protectedN = rev?.protected_files.length ?? 0;
  // kept here but not landable as it is: the base it built on was rewritten on this machine
  const rewritten = rev?.status === 'taken_back' ? rev.base_rewritten : undefined;
  return (
    <div className="mt-1.5" data-testid="swarm-out-return">
      {!rev ? (
        <button type="button" className={btn} disabled={busy} onClick={() => { void prepare(); }}
          data-testid="swarm-out-return-prepare">{busy ? t('swarmOut.return.fetching') : t('swarmOut.return.prepare')}</button>
      ) : (
        <div className="rounded-md border border-[var(--color-border)] p-2" data-testid="swarm-out-return-review">
          <div className="text-[12.5px] font-medium">
            {t('swarmOut.return.summary', { commits: t('swarmOut.work.commits', { count: rev.commits.length }),
              files: t('swarmOut.work.files', { count: rev.files_total }), branch: rev.branch.replace('refs/heads/', '') })}
          </div>
          {rev.base_mapped && (
            <div className="mt-1 text-[12px] text-[var(--color-status-warning)]" data-testid="swarm-out-return-mapped">
              {t('swarmOutReturnMapped.baseMapped', { from: rev.base_mapped.from.slice(0, 12), to: rev.base_mapped.to.slice(0, 12),
                branch: rev.branch.replace('refs/heads/', '') })}
              {(rev.base_mapped.differs?.length ?? 0) > 0 && (
                <div className="font-mono text-[11.5px]" data-testid="swarm-out-return-mapped-differs">
                  {t('swarmOutReturnMapped.baseDiffers', { files: rev.base_mapped.differs!.join(', ')
                    + ((rev.base_mapped.differs_total ?? 0) > rev.base_mapped.differs!.length ? ' …' : '') })}
                </div>
              )}
            </div>
          )}
          {rewritten && (
            <div className="mt-1 text-[12px] text-[var(--color-status-warning)]" data-testid="swarm-out-return-rewritten">
              {t(rewritten.reason === 'replay_refused' ? 'swarmOutReturnMapped.replayRefused' : 'swarmOutReturnMapped.baseRewritten',
                { from: rewritten.from.slice(0, 12), to: (rewritten.to ?? '').slice(0, 12), branch: rev.branch.replace('refs/heads/', '') })}
            </div>
          )}
          {rev.checkout_dirty && (
            <div className={`mt-1 text-[12px] text-[var(--color-status-warning)]`} data-testid="swarm-out-return-dirty">
              {t('swarmOut.return.dirty')}
            </div>
          )}
          {protectedN > 0 && (
            <div className="mt-1.5 text-[12px] text-[var(--color-status-error)]" data-testid="swarm-out-return-protected">
              {t('swarmOut.return.protected', { count: protectedN })}
              {rev.protected_files.map((p) => <div key={p} className="font-mono text-[11.5px]">{p}</div>)}
            </div>
          )}
          <div className="mt-1.5 max-h-[200px] overflow-auto">
            {rev.files.map((f) => (
              <div key={f.path} className={`font-mono text-[11.5px] truncate ${f.protected ? 'text-[var(--color-status-error)]' : ''}`} title={f.path}>
                {f.path} <span className={muted}>+{f.added ?? '?'} −{f.deleted ?? '?'}</span>
              </div>
            ))}
            {rev.files_total > rev.files.length && <div className={`text-[11.5px] ${muted}`}>{t('swarmOut.detail.moreFiles', { count: rev.files_total - rev.files.length })}</div>}
          </div>
          <div className={`mt-1.5 text-[11.5px] ${muted}`}>{t('swarmOut.return.commitsNote')}</div>
          {rev.commits.map((c) => (
            <div key={c.sha} className="text-[11.5px] truncate" title={c.subject}>
              <span className="font-mono">{c.sha.slice(0, 9)}</span> {c.subject}
            </div>
          ))}
          <div className={`mt-1.5 text-[11.5px] ${muted}`}>
            {t('swarmOut.return.fullDiff')}<span className="font-mono select-all">git diff {rev.base.slice(0, 12)} {rev.ref}</span>
          </div>
          <div className="mt-2 flex gap-2">
            {rewritten ? (
              onByHand && (
                <button type="button" className={btn} disabled={busy} onClick={onByHand}
                  data-testid="swarm-out-return-rewritten-by-hand">{t('swarmOut.return.byHand')}</button>
              )
            ) : (
              <button type="button" className={btn} disabled={busy} onClick={() => { void land(); }}
                data-testid="swarm-out-return-land">{t('swarmOut.return.land')}</button>
            )}
          </div>
        </div>
      )}
      {error && (
        <div className="mt-1 text-[12px] text-[var(--color-status-error)]" data-testid="swarm-out-return-error">
          {error}
          {rev && (
            <button type="button" className={`ml-2 ${btn}`} disabled={busy} onClick={() => { setRev(null); void prepare(); }}
              data-testid="swarm-out-return-retake">{t('swarmOut.return.retake')}</button>
          )}
          {onByHand && (
            <button type="button" className={`ml-2 ${btn}`} disabled={busy} onClick={onByHand}
              data-testid="swarm-out-return-by-hand">{t('swarmOut.return.byHand')}</button>
          )}
        </div>
      )}
    </div>
  );
}
