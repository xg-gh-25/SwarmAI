/**
 * What came of a run, its main column, a part each: why it counts as done (or was discarded),
 * the result, what is still open, the files that came back (./run/RunFiles), what was seen of its
 * pages, what changed, and what done looks like. A part with nothing to say is not drawn. While it runs, how far its
 * pipeline is comes first. ``RunTask`` is what it was asked: before its steps while it runs, at
 * the side once it ended (./run/RunBody).
 *
 * What a Hive wrote is its data: the reply is drawn as Hive content (its paths are the
 * Hive's, never links here), everything else as plain text.
 *
 * @exports RunResult, RunTask
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import MarkdownRenderer from '../common/MarkdownRenderer';
import { Act, Go, Icon, Open } from '../look';
import { RemoteContentContext } from '../../pages/chat/remoteContentContext';
import { splitLeft } from '../../pages/chat/turnView';
import { isWholeResult } from './run/useWholeRun';
import type { SwarmOutDecision, SwarmOutOpenRun, SwarmOutRepoFact, SwarmOutResult, SwarmOutStanding } from '../../services/swarmOut';
import { PageLooks } from '../common/PageLooks';
import { FileButton } from './RunChanges';
import { firstFile, sumOf, type ChangedFile, type RepoChanges } from './changedFiles';
import { resultErrorLabel } from './live';
import { Lines, PopSection } from './popParts';
import { RunFiles } from './run/RunFiles';
import { acceptanceClauses, splitReport } from './runReport';
import { DONE_STAGES, stageOf } from './runReview';
import { isDiscarded } from './stage';

export function RunResult({ r, full, fullRead, fullFailed, decisions, repos, held, onRetry, onReview }: {
  r: SwarmOutOpenRun;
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
  const ended = DONE_STAGES.includes(stage);
  // why it ended as it did, in the words of whoever decided it
  const deciding = stage === 'accepted' ? ['accept', 'keep'] : isDiscarded(r) ? ['discard'] : [];
  const verdict = [...(decisions ?? [])].reverse().find((d) => deciding.includes(d.decision));
  const why = verdict?.why?.trim();
  const report = splitReport(full?.report ?? '');
  const files = full?.work.files ?? [];
  const live = r.state === 'running' ? r.live_stage : null;
  const clauses = acceptanceClauses(r.project_agent?.acceptance);
  const nothing = !!full && !report.full && !report.left.length && !files.length && !repos.length && !full.error?.message;
  const waits = stage !== 'needs_answer' && stage !== 'running';
  return (
    <>
      {live?.stage && live.stages.length > 0 && <Stages stages={live.stages} now={live.stage} />}
      {why && (
        <PopSection icon="gavel" hue={stage === 'accepted' ? 'good' : 'off'} title={t(stage === 'accepted' ? 'swarmOut.pop.why' : 'swarmOut.pop.whyDiscarded')} note={t(`swarmOut.pop.whyBy.${verdict!.by}`)} testId="swarm-out-review-verdict">
          <p className="lk-card rp-pad whitespace-pre-wrap">{why}</p>
        </PopSection>
      )}
      {!full && !fullRead && !fullFailed && waits && <p className="rp-note">{t('swarmOut.loading')}</p>}
      {!full && fullRead && waits && (
        <p className="rp-note" data-testid="swarm-out-review-no-result">
          {r.result_status === 'failed' ? t('swarmOut.result.failed', { reason: resultErrorLabel(r.result_error) }) : t('swarmOut.result.pending')}
        </p>
      )}
      {!full && fullFailed && (
        <p className="rp-note" data-testid="swarm-out-review-full-failed">{t('swarmOut.detail.failed')} <Act small icon="refresh" onClick={onRetry}>{t('swarmOut.review.retry')}</Act></p>
      )}
      {full?.error?.message && (
        <div role="alert" className="lk-card rp-alert" data-hue="error" data-testid="swarm-out-review-error-message"><span className="lk-bar" aria-hidden /><p>{full.error.message}</p></div>
      )}
      {report.full && <Report key={report.full} parts={report} />}
      {nothing && <p className="rp-note">{t('swarmOut.detail.noReply')}</p>}
      {report.left.length > 0 && (
        // the Hive's list from when it handed over: once the run has ended it is a record, not work waiting
        <PopSection icon="error" hue={ended ? 'off' : 'soon'} title={t(ended ? 'swarmOut.pop.leftThen' : 'swarmOut.pop.left')} count={report.left.length} testId="swarm-out-review-left">
          <ul className="lk-card lk-rows">
            {report.left.map((line, i) => {
              const { what, waits: on } = splitLeft(line);
              return <li key={i} className="lk-row"><span className="lk-bar" data-hue={ended ? 'off' : 'soon'} aria-hidden /><span className="lk-say"><span>{what}</span>{on && <small>{on}</small>}</span></li>;
            })}
          </ul>
        </PopSection>
      )}
      {files.length > 0 && <div inert={held} className={held ? 'opacity-60' : undefined} data-testid="swarm-out-review-files-held" data-held={held || undefined}><RunFiles files={files} /></div>}
      {!!full?.look?.pages?.length && <PageLooks look={{ pages: full.look.pages, page_for: full.look.page_for }} />}
      {repos.length > 0 && <Changes repos={repos} standing={r.standing} unreached={isWholeResult(r.result) ? r.result.work.repos : null} onReview={onReview} />}
      {clauses.length > 0 && (
        <PopSection icon="checklist" hue={5} title={t('swarmOut.pop.doneWhen')} testId="swarm-out-card-done-when">
          <ol className="lk-card rp-pad rp-clauses">
            {clauses.map((c, i) => <li key={i} data-testid="swarm-out-card-criterion"><span>{i + 1}</span><span>{c}</span></li>)}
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
    <PopSection icon="linear_scale" hue="run" title={t('swarmOut.pop.stages')}>
      <div className="lk-card rp-pad rp-stages" data-testid="swarm-out-card-stages">
        {stages.map((s, i) => (
          <span key={s} data-state={i < at ? 'done' : i === at ? 'now' : 'ahead'}>
            <Icon n={i < at ? 'check_circle' : i === at ? 'pending' : 'radio_button_unchecked'} size="xs" />
            {t(`swarmOut.pop.stage.${s.toLowerCase()}`, { defaultValue: s.toUpperCase() })}
          </span>
        ))}
      </div>
    </PopSection>
  );
}

/** What it was sent to do, in the dispatching session's words, and the outside object it
 *  works on (as given, never a link). ``card``: a part of the main column, else of the side. */
export function RunTask({ r, card = false }: { r: SwarmOutOpenRun; card?: boolean }) {
  const { t } = useTranslation();
  const brief = typeof r.brief === 'string' ? r.brief.trim() : '';
  const ref = typeof r.source_ref === 'string' ? r.source_ref.trim() : '';
  if (!brief && !ref) return null;
  return (
    <PopSection {...(card ? { icon: 'assignment', hue: 0 } : {})} title={t('swarmOut.pop.task')} testId="swarm-out-card-ask">
      <div className={card ? 'lk-card rp-pad' : 'rp-plain'}>
        {brief && <p>{brief}</p>}
        {ref && <p className="rp-aside" data-testid="swarm-out-card-source-ref">{t('swarmOut.pop.sourceRef', { ref })}</p>}
      </div>
    </PopSection>
  );
}

/** The reply: its opening paragraph, the rest one click away in the same place. A reply that
 *  opens with a list or a heading has no opening of its own: it is shown whole. */
function Report({ parts }: { parts: ReturnType<typeof splitReport> }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <PopSection icon="description" hue={0} title={t('swarmOut.pop.result')} note={t('swarmOut.pop.resultBy')} testId="swarm-out-review-report">
      <div className="lk-card rp-pad">
        <RemoteContentContext.Provider value>
          <div className="rp-reply" data-testid="swarm-out-review-report-text"><MarkdownRenderer content={open || !parts.lead ? parts.full : parts.lead} /></div>
        </RemoteContentContext.Provider>
        {parts.lead && parts.more && (
          <p className="rp-more"><Go down aria-expanded={open} onClick={() => setOpen((v) => !v)} data-testid="swarm-out-review-report-more">{t(open ? 'swarmOut.pop.less' : 'swarmOut.pop.more')}</Go></p>
        )}
      </div>
    </PopSection>
  );
}

/** What changed, folded: the files to read with care, then the code, then the tests. */
function Changes({ repos, standing, unreached, onReview }: { repos: RepoChanges[]; standing?: SwarmOutStanding[]; unreached?: SwarmOutRepoFact[] | null; onReview: (at?: { url: string; path: string }) => void }) {
  const { t } = useTranslation();
  const total = repos.reduce((n, x) => ({ c: n.c + x.commitsTotal, f: n.f + x.filesTotal, a: n.a + x.added, d: n.d + x.deleted }), { c: 0, f: 0, a: 0, d: 0 });
  const readable = firstFile(repos) !== null;
  return (
    <PopSection icon="difference" hue={1} title={t('swarmOut.pop.changes.title')} testId="swarm-out-review-changes"
      note={<><span className="lk-count">{t('swarmOut.pop.changes.files', { count: total.f })}</span> {t('swarmOut.pop.changes.commits', { count: total.c })} · <Lines added={total.a} deleted={total.d} /></>}
      action={readable && <Act small icon="rate_review" onClick={() => onReview()} data-testid="swarm-out-review-open-changes">{t('swarmOut.pop.changes.open')}</Act>}>
      <div className="rp-repos">
        {repos.map((x) => {
          const pick = (f: ChangedFile) => (x.url ? () => onReview({ url: x.url!, path: f.path }) : undefined);
          return (
            <div key={x.dir} data-testid="swarm-out-review-repo">
              {repos.length > 1 && <p className="rp-repo lk-cut" title={x.dir}>{x.name}{x.ref ? ` @ ${x.ref}` : ''}</p>}
              {(x.filesTotal > 0 || x.bundleError) && (
                <div className="lk-card lk-rows">
                  {x.care.map((f) => <FileButton key={f.path} file={f} care onClick={pick(f)} />)}
                  <Fold label={t('swarmOut.pop.changes.code')} files={x.code} pick={pick} />
                  <Fold label={t('swarmOut.pop.changes.tests')} files={x.tests} pick={pick} />
                  {x.unlisted > 0 && <p className="rp-in-rows">{t('swarmOut.detail.moreFiles', { count: x.unlisted })}</p>}
                  <Standing s={standing?.find((v) => v.url === x.url)} unreached={!!unreached?.find((v) => v.url === x.url)?.upstream_unreached} />
                  {x.bundleError && <p className="rp-in-rows rp-failed" data-testid="swarm-out-review-bundle-error">{t('swarmOut.detail.bundleError', { error: x.bundleError })}</p>}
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
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  if (files.length === 0) return null;
  const n = sumOf(files);
  return (
    <Open className="rp-fold" open={open} onToggle={() => setOpen((v) => !v)} buttonTestid="swarm-out-review-fold"
      row={<><span className="lk-say">{label}</span><span className="rp-side-say">{t('swarmOut.pop.changes.files', { count: files.length })} · <Lines added={n.added} deleted={n.deleted} /></span></>}>
      {files.map((f) => <FileButton key={f.path} file={f} onClick={pick(f)} />)}
    </Open>
  );
}

/** Where the commits sit against the branch they land on: whether merging needs a look first.
 *  Nothing while that is not known here. */
function Standing({ s, unreached }: { s?: SwarmOutStanding; unreached: boolean }) {
  const { t } = useTranslation();
  if (!s || s.behind === null) return null;
  const words = s.behind === 0 ? [t('swarmOut.pop.changes.onNewest', { branch: s.branch })]
    : [t('swarmOut.pop.changes.behind', { count: s.behind, branch: s.branch }),
      s.common_total !== null && t('swarmOut.pop.changes.common', { count: s.common_total }),
      unreached && t('swarmOut.pop.changes.unreached', { branch: s.branch })];
  return <p className="rp-in-rows" data-testid="swarm-out-review-standing" data-behind={s.behind} title={s.common?.join(', ') || undefined}>{words.filter(Boolean).join(' · ')}</p>;
}
