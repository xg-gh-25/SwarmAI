/**
 * RefName — an internal id in an assistant's reply, shown as what it stands for (the ids
 * are marked by pages/chat/refNames.ts, their titles come from services/refNames.ts).
 *
 * - A dispatch, plan or pipeline run the backend knows: a quiet chip with its title, one
 *   line; alone in brackets, where the sentence has already said the name, only its kind's
 *   icon. The tooltip (hover and keyboard focus) has the whole title, the kind, the state
 *   and the id as written. A click opens it the way the app already does: a dispatch's big
 *   card (as the plan card's packages), a plan where the plan card's own buttons go
 *   (this tab's Canvas Runs when its session answers for it, else Swarm Out), a run in
 *   Pipelines when its list has it. Nothing to open, or a read-only preview: not a button.
 * - A commit hash keeps its text; its subject and repository are asked for on the first
 *   hover or focus, never before.
 * - Not known, not answered yet, or a failed lookup: the text exactly as written. A failed
 *   lookup is tried twice more (a daemon that restarts); a commit's again when pointed at.
 *
 * Titles are other people's text: plain text nodes, isolated (`bdi`) so a title's own
 * direction marks cannot reorder the sentence around it.
 *
 * @exports RefName
 */
import { useContext, useId, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { QueryClientContext, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { lookupCommit, lookupRefName, type RefNameInfo } from '../../../services/refNames';
import type { SwarmOutStage } from '../../../services/swarmOut';
import { STAGE_TONE_KIND, stageWord } from '../../../components/swarm-out/stage';
import { getOverlayCtxBridge } from '../../../components/layout/overlayRegistry';
import { openCanvasRuns } from '../../../utils/canvasRuns';
import { openOverlayAt } from '../../../utils/overlayTarget';
import { ReadOnlyContext } from '../readOnlyContext';
import { RefHostContext, type RefKind } from '../refNames';
import { tf } from '../tf';
import { RefTip, useRefTip } from './RefTip';

const ICON: Record<RefNameInfo['kind'], string> = {
  dispatch: 'send', plan: 'account_tree', run: 'conversion_path', commit: 'commit',
};
const KIND_WORD: Record<RefNameInfo['kind'], string> = {
  dispatch: 'Swarm Out run', plan: 'Dispatch plan', run: 'Pipeline run', commit: 'Commit',
};
const RUN_STATE: Record<string, string> = {
  running: 'Running', paused: 'Paused', completed: 'Completed', failed: 'Failed', abandoned: 'Abandoned',
};
/** a tooltip opened on an answer older than this asks again: a state moves on, and a hash
 *  git did not answer for in time reads as unknown */
const FRESH_MS = 30_000;
/** names outlive the message that showed them: a chat opened again shows them at once */
const KEEP_MS = 60 * 60_000;

const kindWord = (t: TFunction, i: RefNameInfo) => tf(t, `chat.ref.kind.${i.kind}`, KIND_WORD[i.kind]);

/** The state in words, or null when there is none or this build does not know it. */
function stateWord(t: TFunction, i: RefNameInfo): string | null {
  if (!i.state) return null;
  if (i.kind === 'dispatch') return i.state in STAGE_TONE_KIND ? stageWord(t, i.state as SwarmOutStage, i.why) : null;
  return i.state in RUN_STATE ? tf(t, `chat.ref.runState.${i.state}`, RUN_STATE[i.state]) : null;
}

const QUERY = { gcTime: KEEP_MS, refetchOnWindowFocus: false, refetchOnReconnect: false } as const;

function TipBody({ info, id }: { info: RefNameInfo; id: string }) {
  const { t } = useTranslation();
  const facts = [kindWord(t, info), info.kind === 'commit' ? info.repo : stateWord(t, info)].filter(Boolean).join(' · ');
  return (
    <>
      <div className="font-semibold break-words"><bdi>{info.title}</bdi></div>
      <div className="mt-0.5 text-[var(--color-text-secondary)]">{facts}</div>
      <div className="mt-0.5 font-mono text-[var(--color-text-secondary)] break-all">{id}</div>
    </>
  );
}

/** What a click on *info* does; undefined when there is nowhere to go. */
function useOpen(id: string, info: RefNameInfo | null | undefined): (() => void) | undefined {
  const readOnly = useContext(ReadOnlyContext);
  const host = useContext(RefHostContext);
  if (!info || readOnly) return undefined;
  if (info.kind === 'dispatch') return host && info.dispatchId ? () => host.openRun(info.dispatchId as string) : undefined;
  if (info.kind === 'plan') {
    const sessionId = host?.sessionId;
    if (sessionId && info.owner === sessionId) return () => openCanvasRuns({ sessionId });
    const show = getOverlayCtxBridge().showSwarmOut;
    return show ? () => show() : undefined;
  }
  return info.kind === 'run' && info.listed ? () => openOverlayAt('pipeline', id) : undefined;
}

function RecordRef({ id, icon, children }: { id: string; icon: boolean; children?: ReactNode }) {
  const { t } = useTranslation();
  const { data: info, dataUpdatedAt, refetch } = useQuery({
    ...QUERY, queryKey: ['ref-name', id], queryFn: () => lookupRefName(id),
    retry: 2, retryDelay: (n) => 2_000 * 4 ** n,
  });
  const tip = useRefTip(!!info, () => { if (info?.state && Date.now() - dataUpdatedAt > FRESH_MS) void refetch(); });
  const anchor = useRef<HTMLElement>(null);
  const tipId = useId();
  const awaited = useContext(RefHostContext)?.opening ?? null;
  const open = useOpen(id, info);
  if (!info) return <>{children}</>;
  const opening = awaited !== null && info.dispatchId === awaited;    // its card is coming
  // select-none: the icon is a ligature, a selection that is copied would hold its name
  const glyph = (
    <span aria-hidden className={`material-symbols-outlined icon-xs flex-none select-none text-[var(--color-text-muted)] ${opening ? 'animate-spin motion-reduce:animate-none' : ''}`}>
      {opening ? 'progress_activity' : ICON[info.kind]}
    </span>
  );
  const shared = {
    'data-testid': 'ref-name', 'data-kind': info.kind, 'data-mode': icon ? 'icon' : 'chip',
    'aria-describedby': tip.open ? tipId : undefined,
    'aria-label': `${kindWord(t, info)}: ${info.title}`,
    'aria-busy': opening || undefined,
    ...tip.anchor,
    className: `inline-flex items-center align-text-bottom rounded-[4px] leading-[1.35] text-[var(--color-text)] focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary ${
      icon ? 'p-px' : 'max-w-[min(24em,100%)] gap-1 px-1.5 border border-[var(--color-border)] bg-[var(--color-hover)] select-text'} ${
      open ? 'cursor-pointer hover:bg-[color-mix(in_srgb,var(--color-text)_12%,transparent)]' : 'cursor-default'}`,
  };
  const body = <>{glyph}{!icon && <bdi className="min-w-0 truncate">{info.title}</bdi>}</>;
  return (
    <>
      {open
        ? <button type="button" ref={anchor as React.RefObject<HTMLButtonElement>} {...shared} onClick={() => { tip.close(); open(); }}>{body}</button>
        : <span ref={anchor} tabIndex={0} role={icon ? 'img' : 'note'} {...shared}>{body}</span>}
      {tip.open && <RefTip id={tipId} anchor={anchor} tip={tip}><TipBody info={info} id={id} /></RefTip>}
    </>
  );
}

function CommitRef({ id, children }: { id: string; children?: ReactNode }) {
  const [asked, setAsked] = useState(false);
  const { data: info, isError, dataUpdatedAt, refetch } = useQuery({
    ...QUERY, queryKey: ['ref-commit', id.toLowerCase()], queryFn: () => lookupCommit(id), enabled: asked, retry: false,
  });
  const tip = useRefTip(!!info, () => {
    setAsked(true);
    if (isError || (info === null && Date.now() - dataUpdatedAt > FRESH_MS)) void refetch();
  });
  const anchor = useRef<HTMLSpanElement>(null);
  const tipId = useId();
  return (
    <>
      <span ref={anchor} data-testid="ref-commit" tabIndex={info === null ? -1 : 0} {...tip.anchor}
        aria-describedby={tip.open && info ? tipId : undefined}
        className="rounded-[3px] focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary">
        {children}
      </span>
      {tip.open && info && <RefTip id={tipId} anchor={anchor} tip={tip}><TipBody info={info} id={id} /></RefTip>}
      {/* the answer comes after the focus was announced: said when it is there */}
      {tip.open && createPortal(<div role="status" className="sr-only">{info?.title}</div>, document.body)}
    </>
  );
}

export function RefName(props: { 'data-ref-id'?: string; 'data-ref-kind'?: RefKind; 'data-ref-mode'?: string; children?: ReactNode }) {
  const { 'data-ref-id': id, 'data-ref-kind': kind, 'data-ref-mode': mode, children } = props;
  // no query client above (a render outside the app): the text as written
  if (!useContext(QueryClientContext) || !id) return <>{children}</>;
  return kind === 'commit' ? <CommitRef id={id}>{children}</CommitRef>
    : <RecordRef id={id} icon={mode === 'icon'}>{children}</RecordRef>;
}
