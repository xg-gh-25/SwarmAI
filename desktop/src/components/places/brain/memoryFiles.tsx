/**
 * memoryFiles — the files every reply carries and what they take (ContextFilesView), and the
 * archives beside them (MemoryView). Each opens beside the page.
 *
 * - `MemoryFiles`     the size of it all against its budget, split by whose it is; then every
 *                     file, by whose it is and largest first, with what changed since the
 *                     oldest day on record (only when there is one)
 * - `MemoryArchives`  what was moved out of the two files Swarm writes, newest first
 *
 * - `OverBudget`     what is over the budget, and its two largest files, on both views
 *
 * @exports MemoryFiles, MemoryArchives, OverBudget
 */
import { useMemo } from 'react';
import type { UseQueryResult } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { classifyLoadError } from '../../../services/api';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { StopLine } from '../../bots/kit';
import { Act } from '../../look';
import { FileRow } from '../kit';
import { usePageCanvas } from '../PageCanvas';
import { Legend, Split, useMore, type More } from './betterParts';
import {
  OWNERS_BAR, OWNERS_LIST, baseName, contextFile, earlierOf, groupsOf, k1, kRound, ownerHue, partlyInjected, pctOf,
  type ArchiveList, type ContextLite, type NorthStar, type TokenBlock, type TokenFileRow,
} from './memoryData';

export function MemoryFiles({ lite, more }: { lite: UseQueryResult<ContextLite>; more: More }) {
  const { t } = useTranslation();
  const block = lite.data?.token_block;
  const groups = useMemo(() => groupsOf(block?.per_file ?? [], OWNERS_LIST), [block]);
  const files = useMemo(() => [...groups].sort((a, b) => Number(a.owner === 'system') - Number(b.owner === 'system')).flatMap((g) => g.files).map((f) => contextFile(f.name)), [groups]);
  useMore(more, files);
  if (lite.isPending) return <OverlayLoading testid="memory-files-loading" />;
  if (!lite.data) {
    return <OverlayError testid="memory-files-error" retryTestid="memory-files-retry" onRetry={() => { void lite.refetch(); }}
      message={classifyLoadError(lite.error, t('ui.MemoryView.theContext'), t('ui.MemoryView.loadError'))} />;
  }
  if (!block) return <p className="bv-none bv-pad">{t('ui.MemoryView.budgetNotAvailable')}</p>;
  return (
    <div data-testid="memory-files">
      <Load block={block} />
      {/* what changes on the left, what comes with the product on the right: about as long */}
      <div className="lk-half">{[false, true].map((builtIn) => (
        <div key={String(builtIn)} className="bv-owners">{groups.filter((g) => (g.owner === 'system') === builtIn).map((g) => <Files key={g.owner} {...g} ns={lite.data.north_star} />)}</div>))}</div>
    </div>
  );
}

function Load({ block }: { block: TokenBlock }) {
  const { t } = useTranslation();
  const parts = groupsOf(block.per_file, OWNERS_BAR).map((g) => ({
    key: g.owner, size: g.total, hue: ownerHue(g.owner), value: k1(g.total),
    label: t(`ui.MemoryView.owner_${g.owner}`, { defaultValue: g.owner }),
  }));
  return (
    <div className="bv-pad" data-testid="memory-load">
      <p className="bv-lead"><b data-testid="memory-load-size">{kRound(block.total_tokens)}</b> {t('ui.MemoryView.loadWhat')}
        <small data-testid="memory-load-budget">{t('ui.MemoryView.ofBudget', { pct: pctOf(block.total_tokens, block.budget), budget: kRound(block.budget) })}</small></p>
      <Split parts={parts} of={block.budget} testid="memory-load-bar" />
      <Legend parts={parts} testid="memory-load-legend" />
    </div>
  );
}

function Files({ owner, files, total, ns }: { owner: string; files: TokenFileRow[]; total: number; ns: NorthStar | null | undefined }) {
  const { t, i18n } = useTranslation();
  const { file, open } = usePageCanvas();
  // the group's earlier size only when every file has one, all from the same day
  const agos = files.map((f) => earlierOf(ns, f.name));
  const days = agos[0]?.days;
  const ago = days != null && agos.every((v) => v?.days === days) ? agos.reduce((n, v) => n + (v?.tokens ?? 0), 0) : null;
  const daysAgo = (d: number, tokens: number) => t('ui.MemoryView.daysAgo', { days: d, tokens: k1(tokens) });
  return (
    <section data-testid={`memory-files-${owner}`}>
      <h4 className="bv-label">{t(`ui.MemoryView.owner_${owner}`, { defaultValue: owner })}
        <span data-testid={`memory-files-total-${owner}`}>{k1(total)}{ago != null && ` · ${daysAgo(days as number, ago)}`}</span></h4>
      {files.map((f) => {
        const roleKey = `ui.MemoryView.role_${baseName(f.name)}`;
        const was = earlierOf(ns, f.name);
        const delta = was ? Math.round((f.tokens - was.tokens) / 100) / 10 : 0;
        const what = [f.health_counts && t('ui.MemoryView.entries', { count: f.health_counts.entries }), i18n.exists(roleKey) && t(roleKey),
          !!f.health_counts?.duplicate && t('ui.MemoryView.dupCount', { count: f.health_counts.duplicate })].filter(Boolean).join(' · ');
        return (
          <FileRow key={f.name} testid={`memory-file-${f.name}`} open={file?.path === `.context/${f.name}`} onOpen={() => open(contextFile(f.name))}
            icon={f.locked ? 'lock' : 'description'} hue={ownerHue(owner)} hint={f.locked ? t('ui.MemoryView.lockTitle') : undefined}
            title={<>{f.name}{what && <span className="bv-role">{what}</span>}</>}
            side={<><span data-testid="memory-file-tokens">{k1(f.tokens)}</span>
              {was && delta !== 0 && <span className="bv-apart" data-testid="memory-file-delta" title={daysAgo(was.days, was.tokens)}>{delta > 0 ? '+' : '−'}{Math.abs(delta).toFixed(1)}K</span>}
              {partlyInjected(f) && <span className="bv-apart" data-testid="memory-file-disk">{t('ui.MemoryView.onDisk', { tokens: kRound(f.disk_tokens as number) })}</span>}</>} />
        );
      })}
    </section>
  );
}

export function MemoryArchives({ files, unread, more }: { files: ArchiveList['files']; unread: Array<UseQueryResult<ArchiveList>>; more: More }) {
  const { t } = useTranslation();
  const { file, open } = usePageCanvas();
  useMore(more, useMemo(() => files.map((f) => contextFile(f.name)), [files]));
  return (
    <div data-testid="memory-archives">
      {unread.length > 0 && <OverlayError compact className="m-2" testid="memory-archives-error" retryTestid="memory-archives-retry" onRetry={() => { unread.forEach((q) => { void q.refetch(); }); }}
        message={classifyLoadError(unread[0].error, t('ui.MemoryView.archives'))} />}
      <div className="bv-two">{files.map((f) => (
        <FileRow key={f.name} testid={`memory-archive-${f.name}`} icon="inventory_2" hue={5} title={f.name} open={file?.path === `.context/${f.name}`}
          onOpen={() => open(contextFile(f.name))} side={t('ui.MemoryView.entries', { count: f.entry_count })} />
      ))}</div>
    </div>
  );
}

/** Nothing is cut, so only shortening a file helps: the two largest are one click away. */
export function OverBudget({ block }: { block: TokenBlock | null | undefined }) {
  const { t } = useTranslation();
  const { open } = usePageCanvas();
  if (!block?.over_budget) return null;
  const over = block.per_file.filter((f) => f.tokens > 0).sort((a, b) => b.tokens - a.tokens).slice(0, 2);
  if (!over.length) return null;
  return (
    <StopLine testid="memory-over">
      <b className="font-semibold">{t('ui.MemoryView.over', { amount: k1(block.total_tokens - block.budget) })}</b>{' '}
      {t('ui.MemoryView.overWhy', { files: over.map((f) => `${f.name} ${k1(f.tokens)}`).join(', ') })}
      <span className="lk-acts mt-2">{over.map((f, i) => (
        <Act key={f.name} small icon="description" onClick={() => open(contextFile(f.name))} data-testid={i ? 'memory-over-next' : 'memory-over-action'}>{t('ui.MemoryView.openFile', { name: f.name })}</Act>))}</span>
    </StopLine>
  );
}
