/**
 * A run's main column (design docs/design/2026-12-27-hive-run-popup.md §4.2): the task, why it counts as done (or was discarded), the result, what is still
 * open, the files that came back, what changed, and what done looks like. A part with nothing
 * to say is not drawn. On the run's page (``page``) a running run says what it was asked, then
 * how far it is; one that ended says its result first and what it was asked last.
 *
 * What a Hive wrote is its data: the reply is drawn as Hive content (its paths are the
 * Hive's, never links here), everything else as plain text.
 *
 * @exports RunResult
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import MarkdownRenderer from '../common/MarkdownRenderer';
import { FileTypeIcon } from '../common/FileTypeIcon';
import { FileItemRow, ItemBox, ItemRow, shortFolder } from '../../pages/chat/components/ItemRows';
import { RemoteContentContext } from '../../pages/chat/remoteContentContext';
import { splitLeft } from '../../pages/chat/turnView';
import type { SwarmOutDecision, SwarmOutResult, SwarmOutRun } from '../../services/swarmOut';
import { FileButton } from './RunChanges';
import { baseName, dirOf, firstFile, sumOf, type ChangedFile, type RepoChanges } from './changedFiles';
import { resultErrorLabel } from './live';
import { PopSection, LINK, muted } from './popParts';
import { acceptanceClauses, splitReport } from './runReport';
import { DONE_STAGES, stageOf } from './runReview';
import { isDiscarded } from './stage';
import { TONE_VAR } from './tone';

export function RunResult({ r, page = false, full, fullRead, fullFailed, decisions, repos, held, onRetry, onReview }: {
  r: SwarmOutRun;
  /** drawn on the run's page */
  page?: boolean;
  full: SwarmOutResult | null;
  /** the record was read (``full`` null then: it holds no result yet, or none any more) */
  fullRead: boolean; fullFailed: boolean;
  decisions: SwarmOutDecision[] | null;
  repos: RepoChanges[];
  /** words or an answer half given: no file opens beneath the pop-up */
  held: boolean;
  onRetry: () => void;
  /** show the changes, at one file */
  onReview: (at?: { url: string; path: string }) => void;
}) {
  const { t } = useTranslation();
  const stage = stageOf(r);
  // why it ended as it did, in the words of whoever decided it
  const deciding = stage === 'accepted' ? ['accept', 'keep'] : isDiscarded(r) ? ['discard'] : [];
  const verdict = [...(decisions ?? [])].reverse().find((d) => deciding.includes(d.decision));
  const why = verdict?.why?.trim();
  const report = splitReport(full?.report ?? '');
  const files = full?.work.files ?? [];
  const live = r.state === 'running' ? r.live_stage : null;
  const clauses = acceptanceClauses(r.project_agent?.acceptance);
  const nothing = !!full && !report.full && !report.left.length && !files.length && !repos.length && !full.error?.message;
  const steps = live?.stage && live.stages.length > 0 && <Stages stages={live.stages} now={live.stage} />;
  const taskLast = page && stage !== 'running' && stage !== 'needs_answer';
  return (
    <>
      {!page && steps}
      {!taskLast && <Task r={r} />}
      {page && steps}
      {why && (
        <PopSection title={t(stage === 'accepted' ? 'swarmOut.pop.why' : 'swarmOut.pop.whyDiscarded')} note={t(`swarmOut.pop.whyBy.${verdict!.by}`)} testId="swarm-out-review-verdict">
          <div className="max-w-[46em] whitespace-pre-wrap break-words text-heading leading-[1.7] text-[var(--color-text)]">{why}</div>
        </PopSection>
      )}
      {!full && !fullRead && !fullFailed && stage !== 'needs_answer' && stage !== 'running' && <div className={`text-body ${muted}`}>{t('swarmOut.loading')}</div>}
      {!full && fullRead && stage !== 'running' && stage !== 'needs_answer' && (
        <div className={`text-body ${muted}`} data-testid="swarm-out-review-no-result">
          {r.result_status === 'failed' ? t('swarmOut.result.failed', { reason: resultErrorLabel(r.result_error) }) : t('swarmOut.result.pending')}
        </div>
      )}
      {!full && fullFailed && (
        <div className="flex flex-wrap items-center gap-2 text-body" data-testid="swarm-out-review-full-failed">
          <span className={muted}>{t('swarmOut.detail.failed')}</span>
          <button type="button" className="btn-sm btn-secondary" onClick={onRetry}>{t('swarmOut.review.retry')}</button>
        </div>
      )}
      {full?.error?.message && (
        <div role="alert" className="whitespace-pre-wrap break-words rounded-lg px-3 py-2 text-body" data-testid="swarm-out-review-error-message"
          style={{ color: TONE_VAR.error, background: `color-mix(in srgb, ${TONE_VAR.error} 9%, transparent)` }}>{full.error.message}</div>
      )}
      {report.full && <Report key={report.full} parts={report} quiet={!!why} />}
      {nothing && <div className={`text-body ${muted}`}>{t('swarmOut.detail.noReply')}</div>}
      {report.left.length > 0 && (
        // the Hive's list from when it handed over: once the run has ended it is a record, not work waiting
        <PopSection title={t(DONE_STAGES.includes(stage) ? 'swarmOut.pop.leftThen' : 'swarmOut.pop.left')} testId="swarm-out-review-left">
          <ul className="m-0 list-none p-0 text-body">
            {report.left.map((line, i) => {
              const { what, waits } = splitLeft(line);
              return (
                <li key={i} className="flex flex-wrap gap-x-4 py-1">
                  <span className="min-w-0 flex-1 basis-[16em] break-words text-[var(--color-text-secondary)]">{what}</span>
                  {waits && <span className={`max-w-full break-words text-small leading-[20px] ${muted}`}>{waits}</span>}
                </li>
              );
            })}
          </ul>
        </PopSection>
      )}
      {files.length > 0 && <div inert={held} className={held ? 'opacity-60' : undefined} data-testid="swarm-out-review-files-held" data-held={held || undefined}><Deliverables files={files} /></div>}
      {repos.length > 0 && <Changes repos={repos} onReview={onReview} />}
      {taskLast && <Task r={r} />}
      {clauses.length > 0 && (
        <PopSection title={t('swarmOut.pop.doneWhen')} testId="swarm-out-card-done-when">
          <ol className="m-0 max-w-[56em] list-none p-0">
            {clauses.map((c, i) => (
              <li key={i} className="grid grid-cols-[18px_minmax(0,1fr)] gap-2 py-1 text-body text-[var(--color-text-secondary)]" data-testid="swarm-out-card-criterion">
                <span className={`tabular-nums ${muted}`}>{i + 1}</span>
                <span className="break-words">{c}</span>
              </li>
            ))}
          </ol>
        </PopSection>
      )}
    </>
  );
}

/** A running pipeline task's stages: the ones done, the one it is in, the ones ahead. */
function Stages({ stages, now }: { stages: string[]; now: string }) {
  const { t } = useTranslation();
  const at = stages.indexOf(now);
  return (
    <PopSection title={t('swarmOut.pop.stages')}>
      <div className="flex flex-wrap gap-x-4 gap-y-1.5 text-body" data-testid="swarm-out-card-stages">
        {stages.map((s, i) => (
          <span key={s} data-state={i < at ? 'done' : i === at ? 'now' : 'ahead'}
            className={`inline-flex items-center gap-1 ${i === at ? 'font-semibold' : ''}`}
            style={{ color: i === at ? TONE_VAR.busy : i < at ? 'var(--color-text-secondary)' : 'var(--color-text-muted)' }}>
            {i < at && <span aria-hidden className="material-symbols-outlined icon-xs">check</span>}
            {i === at && <span aria-hidden className="h-[7px] w-[7px] rounded-full" style={{ background: 'currentColor' }} />}
            {t(`swarmOut.pop.stage.${s.toLowerCase()}`, { defaultValue: s.toUpperCase() })}
          </span>
        ))}
      </div>
    </PopSection>
  );
}

/** What it was sent to do, in the dispatching session's words, and the outside object it
 *  works on (as given, never a link). */
function Task({ r }: { r: SwarmOutRun }) {
  const { t } = useTranslation();
  const brief = typeof r.brief === 'string' ? r.brief.trim() : '';
  const ref = typeof r.source_ref === 'string' ? r.source_ref.trim() : '';
  if (!brief && !ref) return null;
  return (
    <PopSection title={t('swarmOut.pop.task')} testId="swarm-out-card-ask">
      {brief && <div className="max-w-[50em] break-words text-body leading-[1.6] text-[var(--color-text-secondary)]">{brief}</div>}
      {ref && <div className={`mt-1 break-all text-small ${muted}`} data-testid="swarm-out-card-source-ref">{t('swarmOut.pop.sourceRef', { ref })}</div>}
    </PopSection>
  );
}

/** The reply: its opening paragraph, the rest one click away in the same place. A reply that
 *  opens with a list or a heading has no opening of its own: it is shown whole. */
function Report({ parts, quiet }: { parts: ReturnType<typeof splitReport>; quiet: boolean }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const whole = open || !parts.lead;
  return (
    <PopSection title={t('swarmOut.pop.result')} note={t('swarmOut.pop.resultBy')} testId="swarm-out-review-report">
      <RemoteContentContext.Provider value>
        <div className={`max-w-[56em] break-words ${whole ? 'rounded-[10px] bg-[var(--color-card)] px-4 py-3' : ''} ${
          quiet && !whole ? 'text-body text-[var(--color-text-secondary)]' : 'text-heading text-[var(--color-text)]'} leading-[1.7]`} data-testid="swarm-out-review-report-text">
          <MarkdownRenderer content={whole ? parts.full : parts.lead} />
        </div>
      </RemoteContentContext.Provider>
      {parts.lead && parts.more && (
        <button type="button" className={`mt-1.5 ${LINK}`} aria-expanded={open} onClick={() => setOpen((v) => !v)} data-testid="swarm-out-review-report-more">
          {t(open ? 'swarmOut.pop.less' : 'swarmOut.pop.more')}
        </button>
      )}
    </PopSection>
  );
}

/** How many returned files are listed before the rest is asked for: a run can bring back
 *  hundreds of pictures, and what changed comes after them. */
const FIRST_FILES = 5;

/** The files that came back (each opens in the Canvas), and the ones left on the Hive. */
function Deliverables({ files }: { files: SwarmOutResult['work']['files'] }) {
  const { t } = useTranslation();
  const [all, setAll] = useState(false);
  const shown = all || files.length <= FIRST_FILES + 1 ? files : files.slice(0, FIRST_FILES);
  return (
    <ItemBox testId="swarm-out-review-files" title={t('swarmOut.review.deliverables', { count: files.length })}
      footer={shown.length < files.length && (
        <button type="button" className={`w-full px-3 py-1.5 text-left ${LINK}`} onClick={() => setAll(true)} data-testid="swarm-out-review-files-more">
          {t('swarmOut.detail.moreFiles', { count: files.length - shown.length })}</button>
      )}>
      {shown.map((f, i) => (f.local ? (
        <FileItemRow key={`${i}:${f.local}`} testId="swarm-out-review-file" file={{ path: baseName(f.local), absolutePath: f.local }} />
      ) : (
        <ItemRow key={`${i}:${f.path ?? ''}`} testId="swarm-out-review-file-hive" data={{ path: f.path ?? '' }}
          badge={<FileTypeIcon name={baseName(f.path ?? '')} size="sm" />} name={baseName(f.path ?? '')}
          folder={shortFolder(dirOf(f.path ?? '') || '/')} folderTitle={f.path}
          tail={<span className={`ml-auto whitespace-nowrap pl-3 text-small ${muted}`}
            data-testid={f.not_placed ? 'swarm-out-review-file-not-placed' : f.not_sealed ? 'swarm-out-review-file-not-sealed' : undefined}>
            {f.not_placed ? t('swarmOut.review.notPlaced')
              : f.not_sealed ? t(`swarmOut.review.notSealed.${f.not_sealed}`, { defaultValue: t('swarmOut.review.notSealed.other') })
                : t('swarmOut.review.onHive')}</span>} />
      )))}
    </ItemBox>
  );
}

/** What changed, folded: the files to read with care, then the code, then the tests. */
function Changes({ repos, onReview }: { repos: RepoChanges[]; onReview: (at?: { url: string; path: string }) => void }) {
  const { t } = useTranslation();
  const total = repos.reduce((n, x) => ({ c: n.c + x.commitsTotal, f: n.f + x.filesTotal, a: n.a + x.added, d: n.d + x.deleted }), { c: 0, f: 0, a: 0, d: 0 });
  const readable = firstFile(repos) !== null;
  return (
    <PopSection title={t('swarmOut.pop.changes.title')} testId="swarm-out-review-changes"
      note={[t('swarmOut.pop.changes.commits', { count: total.c }), t('swarmOut.pop.changes.files', { count: total.f }), `+${total.a} −${total.d}`].join(' · ')}
      action={readable && <button type="button" className={LINK} onClick={() => onReview()} data-testid="swarm-out-review-open-changes">{t('swarmOut.pop.changes.open')}</button>}>
      <div className="flex flex-col gap-3">
        {repos.map((x) => {
          const pick = (f: ChangedFile) => (x.url ? () => onReview({ url: x.url!, path: f.path }) : undefined);
          return (
            <div key={x.dir} data-testid="swarm-out-review-repo" className="min-w-0">
              {repos.length > 1 && <div className={`mb-1 truncate text-small ${muted}`} title={x.dir}>{x.name}{x.ref ? ` @ ${x.ref}` : ''}</div>}
              {(x.filesTotal > 0 || x.bundleError) && (
                <div className="divide-y divide-[var(--color-border)] overflow-hidden rounded-[10px] border border-[var(--color-border)]">
                  {x.care.map((f) => <FileButton key={f.path} file={f} care onClick={pick(f)} />)}
                  <Fold label={t('swarmOut.pop.changes.code', { count: x.code.length })} files={x.code} pick={pick} />
                  <Fold label={t('swarmOut.pop.changes.tests', { count: x.tests.length })} files={x.tests} pick={pick} />
                  {x.unlisted > 0 && <div className={`px-3.5 py-1.5 text-small ${muted}`}>{t('swarmOut.detail.moreFiles', { count: x.unlisted })}</div>}
                  {x.bundleError && <div className="break-words px-3.5 py-1.5 text-small" style={{ color: TONE_VAR.error }} data-testid="swarm-out-review-bundle-error">{t('swarmOut.detail.bundleError', { error: x.bundleError })}</div>}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </PopSection>
  );
}

function Fold({ label, files, pick }: { label: string; files: ChangedFile[]; pick: (f: ChangedFile) => (() => void) | undefined }) {
  const [open, setOpen] = useState(false);
  if (files.length === 0) return null;
  const n = sumOf(files);
  return (
    <div>
      <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)} data-testid="swarm-out-review-fold"
        className="flex w-full items-center gap-1.5 px-3.5 py-[7px] text-left text-body text-[var(--color-text)] hover:bg-[var(--color-hover)]">
        <span aria-hidden className={`material-symbols-outlined icon-sm ${muted}`}>{open ? 'expand_more' : 'chevron_right'}</span>
        <span>{label}</span>
        <span className={`ml-auto whitespace-nowrap text-small tabular-nums ${muted}`}>+{n.added} −{n.deleted}</span>
      </button>
      {open && <div className="border-t border-[var(--color-border)]">{files.map((f) => <FileButton key={f.path} file={f} onClick={pick(f)} />)}</div>}
    </div>
  );
}
