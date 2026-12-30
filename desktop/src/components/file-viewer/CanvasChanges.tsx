/**
 * CanvasChanges — the Canvas "Changes" tab: what THIS session changed in code and whether it
 * is merged (services/canvasSession → core/session_changes), read-only. How a change
 * was made (native, a pipeline run, a sub-agent) is not asked.
 *
 * Two layers, like the Artifacts tab: `ChangesNav` is the navigation list in the
 * Canvas header —
 *   - Not merged yet: per worktree of the session, its branch → where it lands, the commits
 *     ahead and every file from there to the working state, the uncommitted ones marked; read
 *     from git each time, and gone once landed; no section without one;
 *   - Files changed: each turn's "files changed" card, newest first, as recorded
 *     (what a card left off, older turns past the cap, and earlier messages that were
 *     not scanned are said, not guessed);
 *   - Landed: the session's landings, read from git's stamp (a Hive's change by its run's
 *     title, a session's by branch → destination,
 *     commit count, still on the destination or not); what could not be read about
 *     them is said;
 *   - Feature checks: per repo, the Feature Map walks this session replayed (pass /
 *     fail / flaky counts, the features its commits reached and it did not replay
 *     since, or that this is not known: the app or the session restarted); no section
 *     without a replay
 *     (design 2026-12-03-feature-map-evidence-retention-and-native-review §5.3);
 *   - Acceptance screenshots: per Hive run that brought commits back, the pictures it took
 *     while its change was checked, under the task's title and one line that says they are
 *     evidence; never counted as changed files; no section without one; the group stays, and
 *     says so, once they were cleared (design 2026-10-26-artifacts-one-rule §2c, §2d). The
 *     list's own top line has their count, which goes to them: they come last.
 * `ChangesDetail` is the content card below it (a turn file's diff, a landing's
 * commits and files, each file's diff from the landing's two trees, a repo's
 * feature checks as the run card shows them, `FeatureChecks`, or a screenshot fitted to the
 * width). Selection lives
 * in FileViewerPanel so both halves agree. No action buttons: committing, pushing or
 * removing is not done from here.
 *
 * A line's number in a diff opens the comment box (`PatchLines`): the comment joins the chat's
 * one pending list (services/canvasComments) and its line is marked until it is sent; the
 * list and Send are in the bar below, as in the file view.
 *
 * @exports ChangesNav, ChangesDetail, ChangesCount, ChangesRefresh, changesKey,
 *   ChangesSelection, diffLineClass, diffRows
 */
import { memo, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import clsx from 'clsx';
import { useTranslation } from 'react-i18next';
// the app's i18next instance (initialised in src/i18n, imported by main.tsx)
import i18n from 'i18next';
import {
  canvasSessionService, refreshCanvasChanges, useCanvasSession,
  type AcceptanceRun, type ChangedFile, type SessionChanges, type SessionFeatureCheck, type SessionLanding, type TurnChangeCard, type UnmergedWork,
} from '../../services/canvasSession';
import { FC_MARK, FC_TONE, FeatureChecks } from '../layout/FeatureChecks';
import { FileTypeIcon } from '../common/FileTypeIcon';
import { CopyPathButton } from '../common/CopyPathButton';
import { OPEN_FILE_EVENT } from '../common/MarkdownRenderer';
import { CommentBox, type PopoverTarget } from '../common/CommentPopover';
import SessionCommentsTray, { useSendComments } from '../common/SessionCommentsTray';
import {
  addCanvasComment, removeCanvasComment, sameFile, updateCanvasComment, useCanvasComments, type CanvasComment, type CommentAnchor,
} from '../../services/canvasComments';
import { rectToCssScale } from '../../utils/layoutViewport';
import { cutText } from '../../utils/wellFormed';
import { rawFileUrl } from './utils/rawFileUrl';
import { CanvasChat, useCommentList } from './canvasChat';

export type ChangesSelection =
  // turn: the id of the group it is listed in (a turn's card, a worktree's unmerged work); root: a turn spans repos
  | { kind: 'file'; turn: string; root: string; path: string }
  | { kind: 'landing'; root: string; sha: string }
  | { kind: 'features'; repo: string }
  | { kind: 'screenshot'; file: string }
  | null;

export function changesKey(s: ChangesSelection): string {
  if (!s) return '';
  if (s.kind === 'features') return `features\u0000${s.repo}`;
  if (s.kind === 'screenshot') return `screenshot\u0000${s.file}`;
  return s.kind === 'landing' ? `${s.root}@${s.sha}` : `${s.turn}:${s.root}:${s.path}`;
}

const SEL = 'canvas-row-sel';
const HOVER = 'text-[var(--color-text-muted)] hover:bg-[var(--color-hover)]';
const CHIP = 'shrink-0 text-[10.5px] px-1.5 rounded border border-[var(--color-border)] text-[var(--color-text-muted)]';
const SECTION = 'sticky top-0 z-[1] flex items-center gap-2 h-6 px-2 text-[11px] font-semibold uppercase tracking-wide text-[var(--color-text-muted)] bg-[var(--color-bg)]';
const NOTE = 'pl-[18px] pr-2 py-1 text-[11.5px] text-[var(--color-text-muted)]';
const SHOWN = 10;
const SHOWN_COMMITS = 3;

/** `src/a/b.ts` → ['b.ts', 'src/a']. */
function splitPath(p: string): [string, string] {
  const i = p.lastIndexOf('/');
  return i < 0 ? [p, ''] : [p.slice(i + 1), p.slice(0, i)];
}

/** "20:31" for today, "Oct 24 20:31" otherwise; the raw value if it is not a date. */
function when(at: string): string {
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return at;
  const hm = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  return d.toDateString() === new Date().toDateString()
    ? hm : `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${hm}`;
}

function useChanges(): SessionChanges | null {
  const { data } = useCanvasSession();
  return data?.changes ?? null;
}

/** The Changes tab's count badge: distinct files across the listed turns, unmerged work and landings
 *  (a file by its repo, so one changed in a worktree and then landed in main is one);
 *  next to it, the walks of this session that failed (the Feature checks section is among the
 *  nav's last, often below the fold). An acceptance screenshot is no changed file. */
export function ChangesCount() {
  const { t } = useTranslation();
  const c = useChanges();
  const files = [...(c?.turns ?? []), ...(c?.unmerged ?? []), ...(c?.landed ?? [])].flatMap((g) => g.files);
  const n = new Set(files.map((f) => `${f.gitRoot}:${f.path}`)).size;
  const failed = (c?.featureChecks ?? []).reduce((k, fc) => k + fc.rows.filter((r) => r.result === 'fail').length, 0);
  return (
    <>
      {n > 0 && <span data-testid="changes-count" className="text-[10.5px] px-1.5 rounded-full tabular-nums bg-[color-mix(in_srgb,var(--color-text)_10%,transparent)]">{n}</span>}
      {failed > 0 && (
        <span data-testid="changes-feature-fails" title={t('ui.CanvasChanges.featureFails', { count: failed })}
          className="text-[10.5px] tabular-nums" style={{ color: FC_TONE.fail }}>{FC_MARK.fail} {failed}</span>
      )}
    </>
  );
}

export function ChangesRefresh() {
  const { t } = useTranslation();
  const { loading, streaming } = useCanvasSession();
  return (
    <button type="button" onClick={() => void refreshCanvasChanges()}
      title={streaming ? t('ui.CanvasChanges.refreshesAfterTurn') : t('common.button.refresh')} disabled={streaming}
      aria-label={t('ui.CanvasChanges.refreshChanges')} data-testid="canvas-changes-refresh"
      className="ml-1 icon-btn hover:bg-[var(--color-hover)] text-[var(--color-text-muted)] hover:text-[var(--color-text)] disabled:opacity-40 disabled:pointer-events-none">
      <span className={`material-symbols-outlined icon-sm block ${loading.changes ? 'animate-spin' : ''}`}>refresh</span>
    </button>
  );
}

function Delta({ ins, del }: { ins: number | null; del: number | null }) {
  const { t } = useTranslation();
  return (
    <span className="shrink-0 text-[11px] tabular-nums whitespace-nowrap">
      {ins !== null && <span className="text-[var(--color-git-added)]">+{ins}</span>}
      {ins !== null && del !== null && ' '}
      {del !== null && <span className="text-[var(--color-git-deleted,#f85149)]">−{del}</span>}
      {ins === null && del === null && <span className="text-[var(--color-text-dim)]">{t('ui.CanvasChanges.binary')}</span>}
    </span>
  );
}

const STATUS_LETTER = { added: 'A', modified: 'M', deleted: 'D' } as const;

function FileRow({ turn, f, multiRepo, on, onSelect }: {
  turn: string; f: ChangedFile; multiRepo: boolean; on: boolean; onSelect: (s: ChangesSelection) => void;
}) {
  const { t } = useTranslation();
  const [name, dir] = splitPath(f.path);
  const pick = () => onSelect({ kind: 'file', turn, root: f.gitRoot, path: f.path });
  return (
    // A row, not a <button>: it holds the copy-path button (no nested buttons).
    <div role="button" tabIndex={0} data-testid="changes-file" onClick={pick}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } }}
      title={f.path} data-selected={on || undefined}
      className={`group w-full flex items-center gap-1.5 h-[26px] pl-[18px] pr-2 rounded-md text-left text-[12px] cursor-pointer ${on ? SEL : HOVER}`}>
      <span className={`w-3 shrink-0 text-center text-[10.5px] font-bold ${f.status === 'added' ? 'text-[var(--color-git-added)]' : f.status === 'deleted' ? 'text-[var(--color-git-deleted,#f85149)]' : 'text-[var(--color-git-modified)]'}`}>{STATUS_LETTER[f.status] ?? 'M'}</span>
      <FileTypeIcon name={name} />
      <span className={`shrink-0 truncate max-w-[60%] text-[var(--color-text)] ${on ? 'font-semibold' : ''}`}>{name}</span>
      <span className="flex-1 min-w-0 truncate text-[11px] text-[var(--color-text-faint,var(--color-text-muted))]">
        {multiRepo ? `${f.repo} · ${dir}` : dir}
      </span>
      {f.uncommitted && <span data-testid="changes-uncommitted" className={CHIP}>{t('ui.CanvasChanges.uncommitted')}</span>}
      <CopyPathButton
        path={f.absolutePath || f.path}
        testId="changes-row-copy"
        className={`${on ? '' : 'opacity-0 group-hover:opacity-100 focus-visible:opacity-100 '}p-0.5 rounded hover:bg-[var(--color-hover)] text-[var(--color-text-muted)] hover:text-[var(--color-text)] shrink-0 inline-flex`}
      />
      <Delta ins={f.added} del={f.deleted} />
    </div>
  );
}

type GroupProps = { multiRepo: boolean; selected: ChangesSelection; onSelect: (s: ChangesSelection) => void };

/** The file rows of one group (a turn's card, a worktree's unmerged work): the first SHOWN, the rest on demand. */
function FileRows({ group, multiRepo, selected, onSelect }: GroupProps & { group: { id: string; files: ChangedFile[] } }) {
  const { t } = useTranslation();
  const [more, setMore] = useState(false);
  const key = changesKey(selected);
  const files = more ? group.files : group.files.slice(0, SHOWN);
  return (
    <>
      {files.map((f) => (
        <FileRow key={`${f.gitRoot}:${f.path}`} turn={group.id} f={f} multiRepo={multiRepo}
          on={key === changesKey({ kind: 'file', turn: group.id, root: f.gitRoot, path: f.path })}
          onSelect={onSelect} />
      ))}
      {group.files.length > SHOWN && (
        <button type="button" onClick={() => setMore((m) => !m)}
          className={`w-full text-left pl-[18px] pr-2 py-1 rounded-md text-[11.5px] ${HOVER}`}>
          {more ? t('ui.CanvasChanges.fewer') : t('ui.CanvasChanges.moreFiles', { count: group.files.length - SHOWN })}
        </button>
      )}
    </>
  );
}

const GROUP_HEAD = 'flex items-center gap-2 min-w-0 pl-2 pr-2 pt-1 text-[11.5px] text-[var(--color-text-muted)]';

function TurnBlock({ turn, ...rest }: GroupProps & { turn: TurnChangeCard }) {
  const { t } = useTranslation();
  return (
    <div data-testid="changes-turn" className="mb-1">
      <div className={GROUP_HEAD} title={turn.at}>
        <span className="font-semibold text-[var(--color-text)]">{when(turn.at)}</span>
        <span>· {t('ui.CanvasChanges.fileCount', { count: turn.files.length + turn.omitted })}</span>
      </div>
      <FileRows group={turn} {...rest} />
      {turn.omitted > 0 && <div className={NOTE}>{t('ui.CanvasChanges.omittedOnCard', { count: turn.omitted })}</div>}
    </div>
  );
}

/** One worktree's work that is not merged: branch → where it lands, its commits, its files. */
function UnmergedBlock({ work, ...rest }: GroupProps & { work: UnmergedWork }) {
  const { t } = useTranslation();
  const [more, setMore] = useState(false);
  const open = work.files.filter((f) => f.uncommitted).length;
  const commits = more ? work.subjects : work.subjects.slice(0, SHOWN_COMMITS);
  const hidden = work.count - commits.length;
  return (
    <div data-testid="changes-unmerged" className="mb-1">
      <div className={GROUP_HEAD} title={`${work.branch} → ${work.dest}`}>
        <span className="min-w-0 truncate font-mono text-[var(--color-text)]">
          {work.branch} <span className="text-[var(--color-text-muted)]">→ {work.dest}</span>
        </span>
        <span className="ml-auto shrink-0">
          {[...(work.count ? [t('ui.CanvasChanges.commitCount', { count: work.count })] : []),
            ...(open ? [t('ui.CanvasChanges.uncommittedCount', { count: open })] : [])].join(' · ')}
        </span>
      </div>
      {commits.map((s) => (
        <div key={s.sha} data-testid="changes-commit" title={s.subject}
          className="pl-[18px] pr-2 py-0.5 truncate text-[12px] text-[var(--color-text-secondary)]">
          <span className="font-mono text-[11px] text-[var(--color-text-muted)]">{s.sha}</span> {s.subject}
        </div>
      ))}
      {hidden > 0 && more && <div className={NOTE}>{t('ui.CanvasChanges.moreCommits', { count: hidden })}</div>}
      {work.subjects.length > SHOWN_COMMITS && (
        <button type="button" onClick={() => setMore((m) => !m)} data-testid="changes-more-commits"
          className={`w-full text-left pl-[18px] pr-2 py-1 rounded-md text-[11.5px] ${HOVER}`}>
          {more ? t('ui.CanvasChanges.fewer') : `▸ ${t('ui.CanvasChanges.moreCommits', { count: hidden })}`}
        </button>
      )}
      <FileRows group={work} {...rest} />
      {work.omitted > 0 && <div className={NOTE}>{t('ui.CanvasChanges.moreFilesNotListed', { count: work.omitted })}</div>}
    </div>
  );
}

function LandingRow({ l, on, onSelect }: { l: SessionLanding; on: boolean; onSelect: (s: ChangesSelection) => void }) {
  const { t } = useTranslation();
  return (
    <button type="button" data-testid="changes-landing"
      onClick={() => onSelect({ kind: 'landing', root: l.gitRoot, sha: l.new })}
      title={`${l.title ?? l.branch} → ${l.repo} · ${l.dest} · ${l.new.slice(0, 9)}`} data-selected={on || undefined}
      className={`w-full flex items-center gap-1.5 h-[26px] pl-[18px] pr-2 rounded-md text-left text-[12px] ${on ? SEL : HOVER}`}>
      <span className={`material-symbols-outlined icon-xs shrink-0 ${on ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-dim)]'}`} aria-hidden="true">merge</span>
      <span className={`flex-1 min-w-0 truncate text-[var(--color-text)] ${l.title ? '' : 'font-mono text-[11.5px]'} ${on ? 'font-semibold' : ''}`}>
        {l.title ?? <>{l.branch} <span className="text-[var(--color-text-muted)]">→ {l.dest}</span></>}
      </span>
      <span data-testid="changes-landing-repo" className="shrink-0 max-w-[30%] truncate text-[11px] text-[var(--color-text-muted)]">{l.repo}</span>
      <span className="shrink-0 text-[11px] text-[var(--color-text-muted)]">{t('ui.CanvasChanges.commitCount', { count: l.count })}</span>
      <span className={CHIP} title={l.state === 'on' ? t('ui.CanvasChanges.destHasCommits', { dest: l.dest }) : t('ui.CanvasChanges.destRewound', { dest: l.dest })}>
        {l.state === 'on' ? t('ui.CanvasChanges.onDest', { dest: l.dest }) : t('ui.CanvasChanges.notOnDest', { dest: l.dest })}
      </span>
    </button>
  );
}

/** One repo's feature checks in the nav: its name, the pass / fail / flaky counts (a
 *  walk that could not run as "–" when there is one), and what it did not replay. */
function featureCounts(fc: SessionFeatureCheck) {
  const n = (r: string) => fc.rows.filter((x) => x.result === r).length;
  return { pass: n('pass'), fail: n('fail'), flaky: n('flaky'), notRun: n('not_run') };
}

/** A nav chip that gives way before the repo name does (a narrow Canvas). */
const FC_CHIP = 'min-w-0 max-w-[45%] truncate text-[10.5px] px-1.5 rounded border border-[var(--color-border)] text-[var(--color-text-muted)]';

function FeatureRepoRow({ fc, on, onSelect }: { fc: SessionFeatureCheck; on: boolean; onSelect: (s: ChangesSelection) => void }) {
  const { t } = useTranslation();
  const { notRun, ...counts } = featureCounts(fc);
  return (
    <button type="button" data-testid="changes-feature-repo"
      onClick={() => onSelect({ kind: 'features', repo: fc.repo })}
      title={`${fc.repo} · ${t('ui.CanvasChanges.featureCounts', { ...counts, notRun })}`} data-selected={on || undefined}
      className={`w-full flex items-center gap-1.5 h-[26px] pl-[18px] pr-2 rounded-md text-left text-[12px] ${on ? SEL : HOVER}`}>
      <span className={`material-symbols-outlined icon-xs shrink-0 ${on ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-dim)]'}`} aria-hidden="true">checklist</span>
      <span className={`flex-1 min-w-[4ch] truncate text-[var(--color-text)] ${on ? 'font-semibold' : ''}`}>{fc.repo || t('ui.CanvasChanges.featureChecks')}</span>
      <span data-testid="changes-feature-counts" className="shrink-0 text-[11px] tabular-nums whitespace-nowrap">
        {(['pass', 'fail', 'flaky'] as const).map((r) => (
          <span key={r} className="ml-1.5" style={counts[r] ? { color: FC_TONE[r] } : undefined}>{FC_MARK[r]} {counts[r]}</span>
        ))}
        {notRun > 0 && <span className="ml-1.5 text-[var(--color-text-muted)]">{FC_MARK.not_run} {notRun}</span>}
      </span>
      {fc.error && (
        <span data-testid="changes-feature-error" className={FC_CHIP} title={fc.error}>{t('ui.CanvasChanges.featureNotRead')}</span>
      )}
      {!fc.error && fc.missingKnown && fc.missing.length > 0 && (
        <span data-testid="changes-feature-missing" className={FC_CHIP} title={t('ui.CanvasChanges.notReplayedTitle')}>
          {t('ui.CanvasChanges.notReplayed', { count: fc.missing.length })}
        </span>
      )}
      {!fc.error && !fc.missingKnown && (
        <span data-testid="changes-feature-missing-unknown" className={FC_CHIP} title={t('ui.CanvasChanges.notReplayedUnknownNote')}>
          {t('ui.CanvasChanges.notReplayedUnknown')}
        </span>
      )}
    </button>
  );
}

/** The pictures one Hive run took while its change was checked, under its task's title. A
 *  picture may show how it was before the change: its own name says which, never the row. */
function AcceptanceBlock({ run, selected, onSelect }: { run: AcceptanceRun; selected: ChangesSelection; onSelect: (s: ChangesSelection) => void }) {
  const { t } = useTranslation();
  const [more, setMore] = useState(false);
  const key = changesKey(selected);
  const title = run.title || t('ui.CanvasChanges.untitledTask');
  return (
    <div data-testid="changes-acceptance-run" className="mb-1">
      <div className={GROUP_HEAD}>
        <span className="min-w-0 truncate font-semibold text-[var(--color-text)]" title={title}>{title}</span>
        {run.merged && <span data-testid="changes-acceptance-merged" className={CHIP}>{t('ui.CanvasChanges.merged')}</span>}
        <span className="ml-auto shrink-0" title={run.at}>{when(run.at)}</span>
      </div>
      {(more ? run.pictures : run.pictures.slice(0, SHOWN)).map((p) => {
        const [name, dir] = splitPath(p.path);
        const pick: ChangesSelection = { kind: 'screenshot', file: p.absolutePath };
        const on = key === changesKey(pick);
        return (
          <button key={p.absolutePath} type="button" data-testid="changes-acceptance-picture" onClick={() => onSelect(pick)}
            title={p.path} data-selected={on || undefined}
            className={`w-full flex items-center gap-1.5 h-[26px] pl-[18px] pr-2 rounded-md text-left text-[12px] ${on ? SEL : HOVER}`}>
            <FileTypeIcon name={name} />
            <span className={`min-w-0 truncate text-[var(--color-text)] ${on ? 'font-semibold' : ''}`}>{name}</span>
            {/* the folder often says before or after: the name gives way first */}
            {dir && <span className="shrink-0 max-w-[45%] truncate text-[11px] text-[var(--color-text-faint,var(--color-text-muted))]">{dir}</span>}
          </button>
        );
      })}
      {run.pictures.length > SHOWN && (
        <button type="button" onClick={() => setMore((m) => !m)}
          className={`w-full text-left pl-[18px] pr-2 py-1 rounded-md text-[11.5px] ${HOVER}`}>
          {more ? t('ui.CanvasChanges.fewer') : t('ui.CanvasChanges.moreScreenshots', { count: run.pictures.length - SHOWN })}
        </button>
      )}
      {!!run.cleared && (
        <div data-testid="changes-acceptance-cleared" className={NOTE}>
          {t(run.pictures.length ? 'ui.CanvasChanges.otherScreenshotsCleared' : 'ui.CanvasChanges.screenshotsCleared')}
        </div>
      )}
    </div>
  );
}

/** What could not be read about the session's landings, said rather than hidden. */
function landedNotes(c: SessionChanges): string[] {
  return [
    ...(c.unknown.length ? [i18n.t('ui.CanvasChanges.landingsUnread')] : []),
    ...(c.landedTruncated ? [i18n.t('ui.CanvasChanges.moreLandings')] : []),
    ...(c.unverified ? [i18n.t('ui.CanvasChanges.unverified', { count: c.unverified })] : []),
  ];
}

export function ChangesNav({ selected, onSelect }: {
  selected: ChangesSelection; onSelect: (s: ChangesSelection) => void;
}) {
  const { t } = useTranslation();
  const { data, error, loading, sessionId } = useCanvasSession();
  // opening the tab re-reads (a landing made outside a turn shows up)
  useEffect(() => { void refreshCanvasChanges(); }, []);
  const nav = useRef<HTMLDivElement>(null);
  const shots = useRef<HTMLDivElement>(null);
  const msg = 'px-2 py-2 text-[12px] text-[var(--color-text-muted)]';
  if (!sessionId) return <div className={msg}>{t('ui.CanvasChanges.noSession')}</div>;
  const c = data?.changes;
  if (error && !c) {
    return (
      <div className={msg}>
        {t('ui.CanvasChanges.loadFailed', { error })}{' '}
        <button type="button" onClick={() => void refreshCanvasChanges()} className="underline hover:text-[var(--color-text)]">{t('common.button.retry')}</button>
      </div>
    );
  }
  if (!c) return <div className={msg}>{t('ui.CanvasChanges.loading')}</div>;
  const notes = landedNotes(c);
  const checks = c.featureChecks ?? [];
  const acceptance = c.acceptance ?? [];
  const unmerged = c.unmerged ?? [];
  const unread = c.unmergedUnknown ?? [];
  if (!unmerged.length && !unread.length && !c.turns.length && !c.landed.length && !notes.length && !checks.length && !acceptance.length) {
    return <div className={msg}>{t('ui.CanvasChanges.noChanges')}{!c.scannedAll && ` ${t('ui.CanvasChanges.onlyRecentScanned')}`}</div>;
  }
  const key = changesKey(selected);
  const multiRepo = new Set([...unmerged, ...c.turns].flatMap((g) => g.files.map((f) => f.gitRoot))).size > 1;
  const pictures = acceptance.reduce((n, r) => n + r.pictures.length, 0);
  // the sections above the screenshots; the first one's line is the list's top line
  const top = unmerged.length || unread.length ? 'notMerged' : c.turns.length ? 'filesChanged'
    : c.landed.length || notes.length ? 'landed' : checks.length ? 'featureChecks' : null;
  const toPictures = () => {
    const list = nav.current?.parentElement;
    if (!list || !shots.current) return;
    // the list alone scrolls (scrollIntoView would move what is around it too)
    list.scrollTop = shots.current.offsetTop - nav.current!.offsetTop;
    shots.current.focus({ preventScroll: true });
  };
  const jump = (at: typeof top) => at === top && pictures > 0 && (
    <button type="button" onClick={toPictures} data-testid="changes-to-acceptance"
      title={t('ui.CanvasChanges.toAcceptance', { count: pictures })} aria-label={t('ui.CanvasChanges.toAcceptance', { count: pictures })}
      className="ml-auto shrink-0 inline-flex items-center gap-1 px-1 rounded font-normal tabular-nums hover:bg-[var(--color-hover)] hover:text-[var(--color-text)]">
      <span className="material-symbols-outlined icon-xs" aria-hidden="true">image</span>{pictures}
    </button>
  );
  return (
    <div ref={nav} data-testid="changes-nav" aria-busy={loading.changes}>
      {(unmerged.length > 0 || unread.length > 0) && <div className={SECTION}>{t('ui.CanvasChanges.notMerged')}{jump('notMerged')}</div>}
      {unmerged.map((w) => <UnmergedBlock key={w.id} work={w} multiRepo={multiRepo} selected={selected} onSelect={onSelect} />)}
      {unread.map((u) => (
        <div key={`${u.repo}:${u.branch}`} data-testid="changes-unmerged-note" className={NOTE}>{t('ui.CanvasChanges.unmergedUnreadable', u)}</div>
      ))}
      {c.turns.length > 0 && <div className={SECTION}>{t('ui.CanvasChanges.filesChanged')}{jump('filesChanged')}</div>}
      {c.turns.map((t) => <TurnBlock key={t.id} turn={t} multiRepo={multiRepo} selected={selected} onSelect={onSelect} />)}
      {c.olderTurns > 0 && <div data-testid="changes-older" className={NOTE}>{t('ui.CanvasChanges.olderTurns', { count: c.olderTurns })}</div>}
      {(c.landed.length > 0 || notes.length > 0) && <div className={`${SECTION} mt-1`}>{t('ui.CanvasChanges.landed')}{jump('landed')}</div>}
      {c.landed.map((l) => <LandingRow key={`${l.gitRoot}@${l.new}`} l={l} on={key === `${l.gitRoot}@${l.new}`} onSelect={onSelect} />)}
      {notes.map((n) => <div key={n} data-testid="changes-landed-note" className={NOTE}>{n}</div>)}
      {checks.length > 0 && <div data-testid="changes-feature-section" className={`${SECTION} mt-1`}>{t('ui.CanvasChanges.featureChecks')}{jump('featureChecks')}</div>}
      {checks.map((fc) => (
        <FeatureRepoRow key={fc.repo} fc={fc} on={key === changesKey({ kind: 'features', repo: fc.repo })} onSelect={onSelect} />
      ))}
      {acceptance.length > 0 && (
        <div ref={shots} tabIndex={-1} className="outline-none">
          <div data-testid="changes-acceptance-section" className={`${SECTION} mt-1`}>
            {t('ui.CanvasChanges.acceptance')} {pictures > 0 && <span data-testid="changes-acceptance-count" className="font-normal tabular-nums">{pictures}</span>}
          </div>
          <div data-testid="changes-acceptance-note" className="px-2 pb-1 text-[11.5px] text-[var(--color-text-muted)]">{t('ui.CanvasChanges.acceptanceNote')}</div>
          {acceptance.map((run) => <AcceptanceBlock key={run.id} run={run} selected={selected} onSelect={onSelect} />)}
        </div>
      )}
      {!c.scannedAll && (
        <div data-testid="changes-not-scanned" className={NOTE}>{t('ui.CanvasChanges.notScanned')}</div>
      )}
    </div>
  );
}

/** Patch line → its color class ('' for context). */
export function diffLineClass(line: string): string {
  if (line.startsWith('+++') || line.startsWith('---')) return 'text-[var(--color-text-muted)]';
  if (line.startsWith('+')) return 'bg-[color-mix(in_srgb,var(--color-git-added)_13%,transparent)]';
  if (line.startsWith('-')) return 'bg-[color-mix(in_srgb,var(--color-git-deleted,#f85149)_13%,transparent)]';
  if (line.startsWith('@@')) return 'text-[var(--color-text-muted)]';
  return '';
}

/** One line of a patch as it is shown. A line of the file has its side and its numbers: an
 *  added one is only in the new file, a removed one only in the old. */
export interface PatchRow { text: string; type?: 'added' | 'removed' | 'unchanged'; old?: number; now?: number }

/** The lines of one file's patch. The hunk's own counts say what is a line of the file, so a
 *  removed `-- x` (written `--- x`) is not taken for a header. */
export function diffRows(diff: string): PatchRow[] {
  let [old, now, oldLeft, nowLeft] = [0, 0, 0, 0];
  return diff.split('\n').filter((l) => !l.startsWith('diff --git') && !l.startsWith('index ')).map((text): PatchRow => {
    if (oldLeft > 0 || nowLeft > 0) {
      const mark = text[0] ?? ' ';
      if (mark === '+' && nowLeft > 0) { nowLeft--; return { text, type: 'added', now: now++ }; }
      if (mark === '-' && oldLeft > 0) { oldLeft--; return { text, type: 'removed', old: old++ }; }
      if (mark === ' ') { oldLeft--; nowLeft--; return { text, type: 'unchanged', old: old++, now: now++ }; }
    }
    const hunk = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/.exec(text);
    if (hunk) {
      [old, oldLeft, now, nowLeft] = [Number(hunk[1]), Number(hunk[2] ?? 1), Number(hunk[3]), Number(hunk[4] ?? 1)];
    }
    return { text };
  });
}

const ROW_LOOK = {
  added: diffLineClass('+'), removed: diffLineClass('-'), unchanged: '',
};

/** A comment that was made on this line of this diff: the same side, number and text (another
 *  turn's diff of the file may have another line there). */
function isOn(c: CanvasComment, row: PatchRow): boolean {
  const a = c.anchor;
  const text = row.text.slice(1);
  const quote = a.quote ?? '';
  return !!row.type && a.diff === row.type && a.line_start === row.now && a.old_line === row.old
    && (quote === text || (quote.length > 3000 && text.startsWith(quote)));
}

const NUMBER = 'sticky left-0 shrink-0 w-[4.6ch] pr-1.5 text-right tabular-nums select-none bg-[var(--color-card)] text-[var(--color-text-dim)]';

const PatchLine = memo(function PatchLine({ row, i, can, why, comment, first }: {
  row: PatchRow; i: number;
  /** its number takes a comment */
  can: boolean;
  /** why it does not, in a chat */
  why?: string;
  comment?: string; first: boolean;
}) {
  const { t } = useTranslation();
  const n = row.now ?? row.old;
  const side = row.type && t(`ui.ReviewCommentsTray.diff_${row.type}`);
  const label = `${t(comment === undefined ? 'ui.CanvasChanges.commentOnLine' : 'ui.CanvasChanges.openCommentOnLine', { line: n })}, ${side}: ${cutText(row.text.slice(1).trim(), 80)}`;
  return (
    <div className={clsx('flex', row.type ? ROW_LOOK[row.type] : diffLineClass(row.text))} data-testid="patch-line">
      {n !== undefined && can ? (
        <button type="button" data-line={i} tabIndex={first ? 0 : -1} title={comment ?? label} aria-label={label}
          className={clsx(NUMBER, 'patch-number', comment !== undefined && 'patch-number-on')} data-testid="patch-number">{n}</button>
      ) : <span className={NUMBER} title={n === undefined ? undefined : why}>{n}</span>}
      <span className="px-1.5 whitespace-pre">{row.text || ' '}</span>
    </div>
  );
});

type PatchState = { diff: string; truncated: boolean } | { error: string } | null;

function PatchView({ state, gone, path }: { state: PatchState; gone: string; path: string }) {
  const { t } = useTranslation();
  if (!state) return <div className="py-2 text-[12px] text-[var(--color-text-muted)]">{t('ui.CanvasChanges.loadingDiff')}</div>;
  if ('error' in state) return <div className="py-2 text-[12px] text-[var(--color-text-muted)]">{state.error || gone}</div>;
  return <PatchLines diff={state.diff} truncated={state.truncated} path={path} />;
}

/** The diff, and the comments on its lines. One stop for the Tab key: ↑ and ↓ go from number
 *  to number, Enter comments. */
function PatchLines({ diff, truncated, path }: { diff: string; truncated: boolean; path: string }) {
  const { t } = useTranslation();
  const rows = useMemo(() => diffRows(diff), [diff]);
  const chat = useContext(CanvasChat);
  const session = useCommentList();
  const send = useSendComments(session);
  const { pending } = useCanvasComments(session);
  const mine = useMemo(() => pending.filter((c) => c.anchor.diff && sameFile(c.path, path)), [pending, path]);
  const on = (row: PatchRow) => (mine.length ? mine.find((c) => isOn(c, row)) : undefined);
  const [stop, setStop] = useState(() => rows.findIndex((r) => r.type));
  /** the line the comment box is open on; with an id, the comment being changed */
  const [open, setOpen] = useState<{ i: number; id?: string; text?: string } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const numberOf = useCallback((i: number) => box.current?.querySelector<HTMLElement>(`[data-line="${i}"]`) ?? null, []);
  const at = open?.i;
  const getTarget = useCallback((): PopoverTarget | null => {
    const r = at === undefined ? undefined : numberOf(at)?.getBoundingClientRect();
    const s = rectToCssScale();
    return r ? { top: r.top * s, bottom: r.bottom * s, left: r.left * s + 8 } : null;
  }, [at, numberOf]);

  const pick = (e: React.MouseEvent) => {
    const i = Number((e.target as Element).closest('[data-line]')?.getAttribute('data-line') ?? NaN);
    if (!session || Number.isNaN(i)) return;
    const c = on(rows[i]);
    setStop(i);
    setOpen({ i, ...(c && { id: c.id, text: c.text }) });
  };
  const step = (e: React.KeyboardEvent) => {
    const by = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0;
    if (!by || !(e.target as Element).matches('[data-line]')) return;
    e.preventDefault();
    let i = Number((e.target as Element).getAttribute('data-line')) + by;
    while (rows[i] && !rows[i].type) i += by;
    if (!rows[i]) return;
    setStop(i);
    numberOf(i)?.focus();
  };
  // a press on the diff is one outside the comment box, but typed words are not dropped for it
  const keepWords = (e: React.MouseEvent) => {
    // the comment box is drawn elsewhere, but its presses come through here too
    if (!open || !box.current?.contains(e.target as Node) || (inputRef.current?.value ?? '') === (open.text ?? '')) return;
    e.stopPropagation();
    e.preventDefault();
    inputRef.current?.focus();
  };
  const close = () => {
    setOpen(null);
    if (open && (document.activeElement?.closest('[role="dialog"]') || document.activeElement === document.body)) numberOf(open.i)?.focus({ preventScroll: true });
  };
  const save = (text: string): string | null => {
    if (!session || !open) return null;
    if (open.id) {
      const id = updateCanvasComment(session, open.id, text);
      if (id || text === open.text) return id;
    }
    const row = rows[open.i];
    const anchor: CommentAnchor = {
      kind: 'block', diff: row.type, quote: row.text.slice(1),
      ...(row.now !== undefined && { line_start: row.now }), ...(row.old !== undefined && { old_line: row.old }),
    };
    return addCanvasComment(session, path, text, anchor).id;
  };
  const why = chat && !session ? t('ui.HtmlRenderer.noCommentHiveTitle') : undefined;
  const row = open && rows[open.i];
  return (
    <div ref={box} data-testid="changes-patch" {...(session && { role: 'group', 'aria-label': t('ui.CanvasChanges.linesHint') })} onClick={pick} onKeyDown={step} onMouseDown={keepWords}
      className="mt-2 rounded-lg border border-[var(--color-border)] overflow-auto font-mono text-[11.5px] leading-[1.55]">
      {/* as wide as its longest line, so a line's colour goes on to the end when it is scrolled */}
      <div className="w-max min-w-full">
        {rows.map((r, i) => <PatchLine key={i} row={r} i={i} can={!!session} why={why} comment={on(r)?.text} first={i === stop} />)}
      </div>
      {truncated && <div className="px-2.5 py-1 text-[var(--color-text-dim)]">{t('ui.CanvasChanges.diffTruncated')}</div>}
      {open && row?.type && session && (
        <CommentBox
          key={open.i}
          getTarget={getTarget}
          label={`${t('ui.CommentPopover.commentOnLine', { line: row.now ?? row.old })} · ${t(`ui.ReviewCommentsTray.diff_${row.type}`)}`}
          quote={row.text.slice(1)}
          initialText={open.text}
          placeholder={t('ui.CommentPopover.placeholder')}
          primaryLabel={open.id ? t('ui.CommentPopover.update') : t('common.button.add')}
          onPrimary={(text) => { save(text); close(); }}
          onSendNow={(text) => { const id = save(text); close(); if (id) send([id]); }}
          onDelete={open.id ? () => { removeCanvasComment(session, open.id!); close(); } : undefined}
          onCancel={close}
          hint={t(open.id ? 'ui.CommentPopover.keyHint' : 'ui.FileEditorCore.addHint')}
          inputRef={inputRef}
          testIds={{ root: 'patch-comment-box', input: 'patch-comment-input', primary: 'patch-comment-add', sendNow: 'patch-comment-send', delete: 'patch-comment-delete' }}
        />
      )}
    </div>
  );
}

/** The comments that wait, and Send: the same as in a file's bar. */
function ChangesBar() {
  const session = useCommentList();
  const { pending, going } = useCanvasComments(session);
  if (!session || pending.length + going.length === 0) return null;
  return (
    <div className="canvas-bar editor-float-ink shrink-0" data-testid="changes-bar">
      <div className="canvas-bar-row px-2.5 py-2">
        <span className="canvas-bar-space" />
        <SessionCommentsTray className="canvas-bar-comments editor-float-group" />
      </div>
    </div>
  );
}

function usePatch(load: () => Promise<{ diff: string; truncated: boolean } | null>, deps: unknown[]): PatchState {
  const [state, setState] = useState<PatchState>(null);
  useEffect(() => {
    let live = true;
    setState(null);
    load()
      .then((d) => { if (live) setState(d ?? { error: '' }); })
      .catch((e) => { if (live) setState({ error: i18n.t('ui.CanvasChanges.diffUnavailable', { error: e instanceof Error ? e.message : String(e) }) }); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- deps are the caller's keys
  }, deps);
  return state;
}

/** A listed file's diff: its row's two trees, read in the row's repo. A binary or
 *  "file only" row (the card's own `binary` / `diffable`) is not requested. */
function FileDiff({ f }: { f: ChangedFile }) {
  const { t } = useTranslation();
  const { sessionId } = useCanvasSession();
  const noDiff = f.binary === true || f.diffable === false;
  const state = usePatch(async () => {
    if (noDiff) return null;
    const diff = await canvasSessionService.treeDiff(f.gitRoot, f.start, f.end, f.path, sessionId ?? undefined);
    return diff === null ? null : { diff, truncated: false };
  }, [f.gitRoot, f.start, f.end, f.path, noDiff, sessionId]);
  if (noDiff) {
    return (
      <div data-testid="changes-no-diff" className="py-2 text-[12px] text-[var(--color-text-muted)]">
        {f.binary ? t('ui.CanvasChanges.binaryNoDiff') : t('ui.CanvasChanges.tooLarge')}
      </div>
    );
  }
  return <PatchView state={state} gone={t('ui.CanvasChanges.diffGone')} path={f.absolutePath || `${f.gitRoot}/${f.path}`} />;
}

function LandingDetail({ landing }: { landing: SessionLanding }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState<string | null>(landing.files.length === 1 ? landing.files[0].path : null);
  return (
    <div>
      <ul className="px-2 pb-2 text-[12px] text-[var(--color-text-secondary)]">
        {landing.subjects.map((s) => (
          <li key={s.sha} className="truncate"><span className="font-mono text-[var(--color-text-muted)]">{s.sha}</span> {s.subject}</li>
        ))}
        {landing.count > landing.subjects.length && (
          <li className="text-[var(--color-text-muted)]">{t('ui.CanvasChanges.moreCommits', { count: landing.count - landing.subjects.length })}</li>
        )}
      </ul>
      {landing.files.map((f) => (
        <div key={f.path}>
          <button type="button" data-testid="changes-landing-file" onClick={() => setOpen((o) => (o === f.path ? null : f.path))}
            className={`w-full flex items-center gap-2 px-2 py-[5px] rounded-md text-left text-[12px] ${open === f.path ? 'bg-[var(--color-hover)] text-[var(--color-text)]' : HOVER}`}>
            <FileTypeIcon name={splitPath(f.path)[0]} />
            <span className="font-mono flex-1 min-w-0 truncate" title={f.path}>{f.path}</span>
            <Delta ins={f.added} del={f.deleted} />
          </button>
          {open === f.path && <FileDiff f={f} />}
        </div>
      ))}
      {!!landing.omitted && (
        <div className="px-2 py-1 text-[11.5px] text-[var(--color-text-muted)]">{t('ui.CanvasChanges.moreFilesNotListed', { count: landing.omitted })}</div>
      )}
    </div>
  );
}

/** A repo's feature checks: the run card's block (in its native wording), and the note
 *  when what was not replayed is not known. */
function FeatureChecksDetail({ fc }: { fc: SessionFeatureCheck }) {
  const { t } = useTranslation();
  const { notRun, ...counts } = featureCounts(fc);
  return (
    <div data-testid="changes-detail" className="h-full flex flex-col">
      <div className="flex items-center gap-2 min-w-0 h-9 px-3 border-b border-[var(--color-border)] text-[11.5px] text-[var(--color-text-muted)]"
        data-testid="changes-detail-title">
        <span aria-hidden="true" className="material-symbols-outlined icon-xs shrink-0 text-[var(--color-primary)]">checklist</span>
        <span className="min-w-0 truncate text-[12.5px] font-semibold text-[var(--color-text)]">{fc.repo || t('ui.CanvasChanges.featureChecks')}</span>
        <span data-testid="changes-state" className="min-w-0 truncate whitespace-nowrap">· {t('ui.CanvasChanges.featureCounts', { ...counts, notRun })}</span>
      </div>
      <div className="flex-1 overflow-auto px-2 py-2 flex flex-col gap-2">
        {!fc.error && !fc.missingKnown && (
          <div data-testid="changes-feature-unknown-note" className="px-1 text-[12px] text-[var(--color-text-muted)]">
            {t('ui.CanvasChanges.notReplayedUnknownNote')}
          </div>
        )}
        <FeatureChecks fc={fc} native />
      </div>
    </div>
  );
}

/** One acceptance screenshot, fitted to the width; a click opens the file in the Canvas's own
 *  viewer, where it zooms and takes comments, as a picture of a message does. */
function ScreenshotDetail({ run, picture }: { run: AcceptanceRun; picture: AcceptanceRun['pictures'][number] }) {
  const { t } = useTranslation();
  const [gone, setGone] = useState(false);
  const title = `${t('ui.CanvasChanges.acceptanceOne')} · ${run.title || t('ui.CanvasChanges.untitledTask')}`;
  const open = () => document.dispatchEvent(new CustomEvent(OPEN_FILE_EVENT, { detail: { path: picture.absolutePath } }));
  return (
    <div data-testid="changes-detail" className="h-full flex flex-col">
      <div className="flex items-center gap-2 min-w-0 h-9 px-3 border-b border-[var(--color-border)] text-[11.5px] text-[var(--color-text-muted)]"
        title={`${picture.path} · ${title}`} data-testid="changes-detail-title">
        <FileTypeIcon name={picture.path} />
        <span className="min-w-0 truncate text-[12.5px] font-semibold text-[var(--color-text)]">{picture.path}</span>
        {/* the file's name says before or after: this gives way first */}
        <span data-testid="changes-state" className="min-w-[6ch] shrink-[20] truncate whitespace-nowrap">· {title}</span>
      </div>
      <div className="flex-1 overflow-auto px-2 py-2">
        {gone
          ? <div data-testid="changes-picture-gone" className="py-2 text-[12px] text-[var(--color-text-muted)]">{t('ui.CanvasChanges.pictureGone')}</div>
          : (
            <button type="button" onClick={open} title={t('ui.CanvasChanges.openPicture')} data-testid="changes-picture-open"
              className="chat-picture block w-full border border-[var(--color-border)] overflow-hidden">
              <img src={rawFileUrl(picture.absolutePath)} alt={picture.path} onError={() => setGone(true)} data-testid="changes-picture" className="block w-full h-auto" />
            </button>
          )}
      </div>
    </div>
  );
}

export function ChangesDetail({ selected }: { selected: ChangesSelection }) {
  return (
    <div className="flex h-full flex-col">
      <div className="min-h-0 flex-1"><ChangesView selected={selected} /></div>
      <ChangesBar />
    </div>
  );
}

function ChangesView({ selected }: { selected: ChangesSelection }) {
  const { t } = useTranslation();
  const c = useChanges();
  const turn = selected?.kind === 'file' ? c?.turns.find((t) => t.id === selected.turn) : undefined;
  const work = selected?.kind === 'file' ? c?.unmerged?.find((w) => w.id === selected.turn) : undefined;
  const file = selected?.kind === 'file' ? (turn ?? work)?.files.find((f) => f.path === selected.path && f.gitRoot === selected.root)
    : undefined;
  const landing = selected?.kind === 'landing'
    ? c?.landed.find((l) => l.gitRoot === selected.root && l.new === selected.sha) : undefined;
  const checks = selected?.kind === 'features'
    ? (c?.featureChecks ?? []).find((f) => f.repo === selected.repo) : undefined;
  if (checks) return <FeatureChecksDetail fc={checks} />;
  if (selected?.kind === 'screenshot') {
    for (const run of c?.acceptance ?? []) {
      const picture = run.pictures.find((p) => p.absolutePath === selected.file);
      if (picture) return <ScreenshotDetail key={picture.absolutePath} run={run} picture={picture} />;
    }
  }
  if (!file && !landing) {
    return (
      <div className="h-full flex items-center justify-center text-[12px] text-[var(--color-text-muted)]">
        {t('ui.CanvasChanges.selectSomething')}
      </div>
    );
  }
  // One title line: what (icon + name, or branch → destination) · repo / state · +/−.
  const name = file ? splitPath(file.path)[0] : '';
  const state = file
    ? [file.repo, ...(turn ? [t('ui.CanvasChanges.turnAt', { when: when(turn.at) })]
      : [t('ui.CanvasChanges.fileNotMerged'), ...(file.uncommitted ? [t('ui.CanvasChanges.uncommitted')] : [])])].join(' · ')
    : `${landing!.repo} · ${t('ui.CanvasChanges.commitCount', { count: landing!.count })} · ${landing!.state === 'on'
      ? t('ui.CanvasChanges.onDest', { dest: landing!.dest }) : t('ui.CanvasChanges.notOnDest', { dest: landing!.dest })}`;
  return (
    <div data-testid="changes-detail" className="h-full flex flex-col">
      <div className="flex items-center gap-2 min-w-0 h-9 px-3 border-b border-[var(--color-border)] text-[11.5px] text-[var(--color-text-muted)]"
        title={file ? file.absolutePath || file.path : `${landing!.title ?? landing!.branch} → ${landing!.dest} · ${landing!.onto}..${landing!.new}`}
        data-testid="changes-detail-title">
        {file ? <FileTypeIcon name={name} /> : <span aria-hidden="true" className="material-symbols-outlined icon-xs shrink-0 text-[var(--color-primary)]">merge</span>}
        <span className="min-w-0 truncate text-[12.5px] font-semibold text-[var(--color-text)]">{file ? name : landing!.title ?? `${landing!.branch} → ${landing!.dest}`}</span>
        <span data-testid="changes-state" className="shrink-0 whitespace-nowrap">· {state}</span>
        <span className="flex-1" />
        {file && <Delta ins={file.added} del={file.deleted} />}
      </div>
      <div className="flex-1 overflow-auto px-2 py-2">
        {file && <FileDiff f={file} />}
        {/* the landing, not its object: a refresh makes a new one, and a comment may be half written */}
        {landing && <LandingDetail key={`${landing.gitRoot}@${landing.new}`} landing={landing} />}
      </div>
    </div>
  );
}
