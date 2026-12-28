/**
 * A run's changes, in place of the rest of it (design docs/design/2026-12-27-hive-run-popup.md §4.3): the
 * files on the left, one file's difference on the right, without leaving the run. The
 * files to read with care come first. What a repository's take-back or merge has to say (a
 * base this machine rewrote, uncommitted edits here, a refusal) stands with that repository,
 * and only there.
 *
 * The difference is read from this machine's git objects (./useTakeBack); the text is the
 * Hive's, shown as text. Only the lines around each change are drawn; the rest unfolds.
 *
 * @exports RunChanges, FileButton, hunksOf, diffOf
 */
/* eslint-disable react-refresh/only-export-components */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { computeLineDiff, type DiffLine } from '../../utils/lineDiff';
import { DiffRow, diffGutterWidth } from '../common/DiffRow';
import { baseName, dirOf, type ChangedFile, type RepoChanges } from './changedFiles';
import { muted } from './popParts';
import { OK_TEXT, refusalText, UNSEEN, WARN_TEXT } from './runText';
import { TONE_VAR } from './tone';
import type { FileView, RepoReview, TakeBack } from './useTakeBack';

/** Lines kept around each change. */
const CONTEXT = 3;
/** The most lines of one run of changes drawn before the rest is asked for. */
const FIRST_ROWS = 1200;

export interface At { url: string; path: string }

/** One changed file as a row: its name, its folder, its lines. */
export function FileButton({ file, care = false, on = false, wrap = false, twin = false, onClick }: {
  file: ChangedFile; care?: boolean; on?: boolean;
  /** a narrow list: the whole name over as many lines as it needs, no folder */
  wrap?: boolean;
  /** another file listed has the same name: its folder tells them apart */
  twin?: boolean; onClick?: () => void;
}) {
  const { t } = useTranslation();
  return (
    <button type="button" disabled={!onClick} onClick={onClick} title={file.path} aria-current={on || undefined}
      data-testid="swarm-out-review-repo-file" data-path={file.path} data-care={care || undefined}
      className={`flex w-full items-baseline gap-2.5 px-3.5 text-left text-body hover:bg-[var(--color-hover)] disabled:hover:bg-transparent ${
        wrap ? `py-[5px] ${twin ? 'flex-wrap' : ''}` : 'py-[7px]'} ${on ? 'bg-[var(--color-hover)]' : ''}`}>
      <span className={`text-[var(--color-text)] ${wrap ? 'min-w-0 [overflow-wrap:anywhere]' : 'max-w-[70%] shrink-0 truncate'}`}>{baseName(file.path)}</span>
      {!wrap && <span className={`min-w-0 truncate text-small ${muted}`}>{dirOf(file.path)}</span>}
      {care && <span className="shrink-0 whitespace-nowrap text-small" style={{ color: WARN_TEXT }}>{t('swarmOut.pop.changes.care')}</span>}
      <span className={`ml-auto shrink-0 whitespace-nowrap text-small tabular-nums ${muted}`}>+{file.added ?? '?'} −{file.deleted ?? '?'}</span>
      {wrap && twin && <span className={`basis-full break-words text-small ${muted}`}>{dirOf(file.path)}</span>}
    </button>
  );
}

export function RunChanges({ repos, back, at, onPick, canLand, onByHand, read, onRetry }: {
  repos: RepoChanges[]; back: TakeBack;
  at: At | null; onPick: (at: At) => void;
  /** the run offers to merge its commits */
  canLand: boolean;
  /** say they were merged by hand: offered where every other repository is merged already
   *  (it counts for the whole run) */
  onByHand?: (dir: string) => (() => void) | undefined;
  /** whether the result that lists the files was read */
  read: 'no' | 'yes' | 'failed'; onRetry: () => void;
}) {
  const { t } = useTranslation();
  const view = at ? back.file(at.url, at.path) : undefined;
  const { file, open } = back;
  useEffect(() => { if (at && file(at.url, at.path) === undefined) open(at.url, at.path); }, [at, file, open]);
  // what merging will do shows before it is asked for: each repository that can merge is
  // looked at when the page opens, by its first file
  const first = canLand ? back.left.map((x) => {
    const c = repos.find((y) => y.url === x.url);
    const f = c ? c.care[0] ?? c.code[0] ?? c.tests[0] : undefined;
    return x.url && f && [undefined, UNSEEN].includes(back.repos[x.url]?.error) ? { url: x.url, path: f.path } : null;
  }).filter((x): x is At => !!x) : [];
  const firstKey = first.map((x) => `${x.url} ${x.path}`).join('\n');
  useEffect(() => {
    for (const x of first) if (file(x.url, x.path) === undefined) open(x.url, x.path);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- firstKey is ``first``
  }, [firstKey, file, open]);
  // another file starts at its top; a merge that left one out shows why, wherever the list is
  const pane = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const atKey = at ? `${at.url}\n${at.path}` : '';
  useEffect(() => { if (pane.current) pane.current.scrollTop = 0; }, [atKey]);
  useEffect(() => {
    if (back.missed && !back.landing) list.current?.querySelector('[data-testid=swarm-out-return-error],[data-testid=swarm-out-return-rewritten],[data-testid=swarm-out-review-land-no-url]')?.scrollIntoView?.({ block: 'center' });
  }, [back.missed, back.landing]);
  const names = new Map<string, number>();
  for (const x of repos) for (const f of [...x.care, ...x.code, ...x.tests]) names.set(baseName(f.path), (names.get(baseName(f.path)) ?? 0) + 1);
  const shown = at ? repos.find((x) => x.url === at.url) : undefined;
  const picked = shown && at ? [...shown.care, ...shown.code, ...shown.tests].find((f) => f.path === at.path) : undefined;
  return (
    <div className="mt-3.5 grid min-h-0 flex-1 grid-rows-[minmax(0,38%)_minmax(0,1fr)] border-t border-[var(--color-border)] @min-[820px]:grid-cols-[340px_minmax(0,1fr)] @min-[820px]:grid-rows-[minmax(0,1fr)]"
      data-testid="swarm-out-review-page">
      <div ref={list} className="min-h-0 overflow-auto border-b border-[var(--color-border)] py-2 @min-[820px]:border-b-0 @min-[820px]:border-r">
        {repos.length === 0 && (
          <div className={`flex flex-wrap items-center gap-2 px-3.5 pt-2 text-body ${muted}`} role="status" data-testid="swarm-out-review-page-empty" data-read={read}>
            {t(read === 'no' ? 'swarmOut.loading' : read === 'failed' ? 'swarmOut.detail.failed' : 'swarmOut.pop.land.nothing')}
            {read === 'failed' && <button type="button" className="btn-sm btn-secondary" onClick={onRetry}>{t('swarmOut.review.retry')}</button>}
          </div>
        )}
        {repos.map((x) => {
          const s = x.url ? back.repos[x.url] : undefined;
          const group = (label: string, files: ChangedFile[], care = false) => files.length > 0 && (
            <div>
              <div className={`px-3.5 pb-1 pt-3 text-small font-semibold ${muted}`}>{label}</div>
              {files.map((f) => (
                <FileButton key={f.path} file={f} care={care} wrap twin={(names.get(baseName(f.path)) ?? 0) > 1} on={!!at && at.url === x.url && at.path === f.path}
                  onClick={x.url ? () => { onPick({ url: x.url!, path: f.path }); open(x.url!, f.path); } : undefined} />
              ))}
            </div>
          );
          return (
            <div key={x.dir} data-testid="swarm-out-return" data-repo={x.name} className={repos.length > 1 ? 'pb-3' : ''}>
              {repos.length > 1 && <div className="truncate px-3.5 pt-2 text-body font-semibold text-[var(--color-text)]" title={x.dir}>{x.name}</div>}
              <RepoNotes x={x} s={s} canLand={canLand} onRetake={() => x.url && back.retake(x.url)} onByHand={onByHand?.(x.dir)} />
              {group(t('swarmOut.pop.changes.careFirst', { count: x.care.length }), x.care, true)}
              {group(t('swarmOut.pop.changes.code', { count: x.code.length }), x.code)}
              {group(t('swarmOut.pop.changes.tests', { count: x.tests.length }), x.tests)}
              {x.unlisted > 0 && <div className={`px-3.5 py-1.5 text-small ${muted}`}>{t('swarmOut.detail.moreFiles', { count: x.unlisted })}</div>}
              <Commits x={x} s={s} />
            </div>
          );
        })}
      </div>
      <div ref={pane} className="min-h-0 min-w-0 overflow-auto py-3" data-testid="swarm-out-review-diff" data-state={view?.state}>
        {picked ? (
          <>
            <div className="px-4 pb-2.5 text-body text-[var(--color-text)]">
              <span className="break-all font-mono text-small">{picked.path}</span>
              <span className={`ml-2 whitespace-nowrap text-small tabular-nums ${muted}`}>+{picked.added ?? '?'} −{picked.deleted ?? '?'}</span>
            </div>
            <Difference key={atKey} view={view} onRetry={() => open(at!.url, at!.path)} />
          </>
        ) : repos.length > 0 && <div className={`px-4 text-body ${muted}`}>{t('swarmOut.pop.changes.none')}</div>}
      </div>
    </div>
  );
}

/** What a repository's take-back or merge says, in one place. */
function RepoNotes({ x, s, canLand, onRetake, onByHand }: {
  x: RepoChanges; s: RepoReview | undefined; canLand: boolean; onRetake: () => void; onByHand?: () => void;
}) {
  const { t } = useTranslation();
  const rev = s?.rev;
  const branch = rev?.branch.replace('refs/heads/', '') ?? 'main';
  const rewritten = rev?.status === 'taken_back' ? rev.base_rewritten : undefined;
  const landed = s?.landed && s.landed !== true ? s.landed : null;
  // merged already, or kept as one that cannot be: known from before the pop-up opened
  const merged = !!s?.landed;
  const handOnly = canLand && !merged && s?.handOnly;
  const note = 'break-words px-3.5 pt-2 text-small';
  const amber = { color: WARN_TEXT };
  return (
    <>
      {landed && <div className={note} style={{ color: OK_TEXT }} data-testid="swarm-out-return-done">
        {landed.nothing ? t('swarmOut.pop.land.nothing') : t('swarmOut.pop.land.done', { into: landed.into ?? 'main', head: landed.head ?? '' })}</div>}
      {canLand && merged && !landed && <div className={note} style={{ color: OK_TEXT }} data-testid="swarm-out-return-merged">{t('swarmOut.pop.land.already')}</div>}
      {canLand && !x.url && <div className={note} style={amber} data-testid="swarm-out-review-land-no-url">{t('swarmOut.pop.land.noUrl')}</div>}
      {s?.busy && !rev && <div className={`${note} ${muted}`} role="status">{t('swarmOut.pop.land.fetching')}</div>}
      {!merged && rev?.base_mapped && (
        <div className={note} style={amber} data-testid="swarm-out-return-mapped">
          {t('swarmOut.pop.land.mapped', { from: rev.base_mapped.from.slice(0, 12), to: rev.base_mapped.to.slice(0, 12), branch })}
          {(rev.base_mapped.differs?.length ?? 0) > 0 && (
            <div className="break-all" data-testid="swarm-out-return-mapped-differs">
              {t('swarmOut.pop.land.differs', { files: rev.base_mapped.differs!.join(', ')
                + ((rev.base_mapped.differs_total ?? 0) > rev.base_mapped.differs!.length ? ' …' : '') })}</div>
          )}
        </div>
      )}
      {handOnly && !rewritten && <div className={note} style={amber} data-testid="swarm-out-return-rewritten">{t('swarmOut.pop.land.handOnly', { branch })}</div>}
      {rewritten && (
        <div className={note} style={amber} data-testid="swarm-out-return-rewritten">
          {t(rewritten.reason === 'replay_refused' ? 'swarmOut.pop.land.replayRefused' : 'swarmOut.pop.land.rewritten',
            { from: rewritten.from.slice(0, 12), to: (rewritten.to ?? '').slice(0, 12), branch })}
        </div>
      )}
      {!merged && canLand && rev?.checkout_dirty && <div className={note} style={amber} data-testid="swarm-out-return-dirty">{t('swarmOut.pop.land.dirty')}</div>}
      {s?.error && <div className={note} style={{ color: TONE_VAR.error }} role="alert" data-testid="swarm-out-return-error">{refusalText(t, s.error)}</div>}
      {canLand && !merged && (s?.error || handOnly || !x.url) && (
        <div className="flex flex-wrap gap-2 px-3.5 pt-2">
          {s?.error && <button type="button" className="btn-sm btn-secondary" disabled={s.busy} onClick={onRetake} data-testid="swarm-out-return-retake">{t('swarmOut.pop.land.retake')}</button>}
          {onByHand && <button type="button" className="btn-sm btn-secondary" disabled={s?.busy} onClick={onByHand} data-testid="swarm-out-return-by-hand">{t('swarmOut.pop.land.byHand')}</button>}
        </div>
      )}
    </>
  );
}

/** Its commits, once taken back (their subjects are the Hive's text), and how to see the
 *  whole difference in a terminal; else their ids alone. */
function Commits({ x, s }: { x: RepoChanges; s: RepoReview | undefined }) {
  const { t } = useTranslation();
  const rev = s?.rev;
  const list = rev ? rev.commits : x.commits.map((sha) => ({ sha, subject: '' }));
  if (list.length === 0) return null;
  return (
    <div className={`px-3.5 pt-3 text-small ${muted}`} data-testid="swarm-out-review-commits">
      <div className="pb-1 font-semibold">{t('swarmOut.pop.changes.commits', { count: x.commitsTotal || list.length })}</div>
      {list.map((c) => <div key={c.sha} className="truncate" title={c.subject || c.sha}><span className="font-mono">{c.sha.slice(0, 9)}</span> {c.subject}</div>)}
      {rev && <div className="mt-1.5 break-all">{t('swarmOut.pop.changes.fullDiff')}<span className="select-all font-mono">git diff {rev.base.slice(0, 12)} {rev.ref}</span></div>}
    </div>
  );
}

function Difference({ view, onRetry }: { view: FileView | undefined; onRetry: () => void }) {
  const { t } = useTranslation();
  const said = (text: string, alert = false) => (
    <div className={`px-4 text-body ${alert ? '' : muted}`} role={alert ? 'alert' : undefined} style={alert ? { color: TONE_VAR.error } : undefined}
      data-testid="swarm-out-review-repo-file-note">{text}</div>
  );
  if (!view || view.state === 'loading') return said(t('swarmOut.loading'));
  if (view.state === 'binary') return said(t('swarmOut.pop.changes.binary'));
  if (view.state === 'too_large') return said(t('swarmOut.pop.changes.tooLarge'));
  if (view.state === 'not_taken') return said(t('swarmOut.pop.changes.notTaken'));
  if (view.state === 'failed') {
    return (
      <>
        {said(t('swarmOut.pop.changes.failed', { error: view.error }), true)}
        <button type="button" className="btn-sm btn-secondary mx-4 mt-2" onClick={onRetry} data-testid="swarm-out-review-diff-retry">{t('swarmOut.review.retry')}</button>
      </>
    );
  }
  return <Hunks base={view.base} tip={view.tip} />;
}

export type Hunk = { kind: 'lines'; from: number; to: number } | { kind: 'gap'; from: number; to: number };

/** The parts of a diff: the lines within CONTEXT of a change, and the gaps between them. A
 *  gap no longer than the line that would stand for it is shown. */
export function hunksOf(lines: DiffLine[]): Hunk[] {
  const out: Hunk[] = [];
  const push = (kind: Hunk['kind'], from: number, to: number) => {
    if (to <= from) return;
    const last = out[out.length - 1];
    if (last?.kind === 'lines' && (kind === 'lines' || to - from <= 1)) last.to = to;
    else out.push({ kind: to - from <= 1 ? 'lines' : kind, from, to });
  };
  let done = 0;
  for (let i = 0; i < lines.length; i += 1) {
    if (lines[i].type === 'unchanged') continue;
    const from = Math.max(done, i - CONTEXT);
    push('gap', done, from);
    const to = Math.min(lines.length, i + CONTEXT + 1);
    push('lines', from, to);
    done = Math.max(done, to);
  }
  push('gap', done, lines.length);
  return out;
}

/** The rows of a file's difference; one that is there on one side only is that side whole. */
export function diffOf(base: string, tip: string): DiffLine[] {
  const strip = (s: string) => s.replace(/\n$/, '');
  if (base && tip) return computeLineDiff(strip(base), strip(tip));
  if (!base && !tip) return [];
  return strip(base || tip).split('\n').map((content, i) => (base
    ? { type: 'removed', content, oldLineNumber: i + 1 } : { type: 'added', content, newLineNumber: i + 1 }));
}

function Hunks({ base, tip }: { base: string; tip: string }) {
  const { t } = useTranslation();
  const lines = useMemo(() => diffOf(base, tip), [base, tip]);
  const hunks = useMemo(() => hunksOf(lines), [lines]);
  const width = useMemo(() => diffGutterWidth(lines), [lines]);
  const [open, setOpen] = useState<ReadonlySet<number>>(new Set());
  if (!lines.some((l) => l.type !== 'unchanged')) return <div className={`px-4 text-body ${muted}`}>{t('swarmOut.pop.changes.same')}</div>;
  const unfold = (at: number) => setOpen((s) => new Set(s).add(at));
  const more = (at: number, count: number) => (
    <button key={`gap-${at}`} type="button" onClick={() => unfold(at)} data-testid="swarm-out-review-gap"
      className={`block w-full px-4 py-1 text-left font-sans text-small hover:bg-[var(--color-hover)] ${muted}`}>{t('swarmOut.pop.changes.gap', { count })}</button>
  );
  const rows = (from: number, to: number) => lines.slice(from, to).map((l, i) => <DiffRow key={from + i} line={l} gutterWidth={width} />);
  return (
    <div className="font-mono text-small leading-[1.6] text-[var(--color-text)]" data-testid="diff-view">
      {hunks.map((h) => {
        if (h.kind === 'gap') return open.has(h.from) ? rows(h.from, h.to) : more(h.from, h.to - h.from);
        const cut = h.to - h.from > FIRST_ROWS && !open.has(h.from) ? h.from + FIRST_ROWS : h.to;
        return [rows(h.from, cut), cut < h.to && more(h.from, h.to - cut)];
      })}
    </div>
  );
}
