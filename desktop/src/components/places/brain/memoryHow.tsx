/**
 * memoryHow — how one reply is put together: what the model receives, top to bottom in five
 * layers, where each comes from, and what of the chat comes back into them. The last of
 * MemoryView's tiles. Its numbers are the pages' own: the size of the prompt, how often
 * something was looked up this week, what was written this week.
 *
 * @exports MemoryHow
 */
import type { ReactNode } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../../layout/overlayQueries';
import { placeTotals } from '../../layout/cdfText';
import { Split } from './betterParts';
import { LEGS, type RecallKnowledge } from './betterRecallData';
import {
  OWNERS_BAR, OWNERS_LIST, baseName, groupsOf, kRound, ownerHue, partlyInjected, type ContextLite, type TokenFileRow,
} from './memoryData';

/** The files in the order they are put in: the same priority joined by " · ". */
function fileOrder(rows: TokenFileRow[]): string {
  const steps: Array<{ p: number; names: string[] }> = [];
  for (const f of [...rows].sort((a, b) => a.priority - b.priority)) {
    const last = steps[steps.length - 1];
    if (last?.p === f.priority) last.names.push(baseName(f.name)); else steps.push({ p: f.priority, names: [baseName(f.name)] });
  }
  return steps.map((s) => s.names.join(' · ')).join(' → ');
}

function Layer({ n, title, when, right, tint, items, children }: {
  n: number; title: string; when: string; right?: ReactNode; tint: string; items?: string[]; children?: ReactNode;
}) {
  return (
    <li className="bv-layer" style={{ borderColor: tint }} data-testid={`memory-layer-${n}`}>
      <p><b>{title}</b> <span>{when}</span>{right && <em>{right}</em>}</p>
      {children}
      {items && <p>{items.join(' · ')}</p>}
    </li>
  );
}

export function MemoryHow() {
  const { t } = useTranslation();
  const lite = useQuery(overlayQuery.contextLite<ContextLite>());
  const recall = useQuery(overlayQuery.recallKnowledge<RecallKnowledge>());
  const landed = useQuery(overlayQuery.learned('7d'));
  const block = lite.data?.token_block ?? null;
  const rows = block?.per_file ?? [];
  const system = rows.filter((f) => f.owner === 'system');
  const others = groupsOf(rows.filter((f) => f.owner !== 'system'), OWNERS_LIST);
  const partial = rows.filter(partlyInjected).map((f) => baseName(f.name));
  const brought = recall.data ? LEGS.reduce((n, l) => n + (recall.data.contexts[l]?.hits ?? 0), 0) : null;
  const totals = placeTotals(landed.data);
  const b = { b: <b className="font-semibold" /> };
  const sources: Array<[string, string]> = [
    ...(system.length ? [[t('ui.MemoryView.srcSystem', { count: system.length }), system.map((f) => baseName(f.name)).join(' · ')] as [string, string]] : []),
    ...(others.length ? [[others.map((g) => t(`ui.MemoryView.owner_${g.owner}`, { defaultValue: g.owner })).join(' · '),
      others.flatMap((g) => g.files).sort((x, y) => x.priority - y.priority).map((f) => baseName(f.name)).join(' · ')] as [string, string]] : []),
    [t('ui.MemoryView.srcDaily'), t('ui.MemoryView.srcDailyW')],
    [t('ui.MemoryView.srcRecall'), t('ui.MemoryView.srcRecallW')],
    [t('ui.MemoryView.srcRepo'), t('ui.MemoryView.srcRepoW')],
  ];
  return (
    <div className="bv-how bv-pad" data-testid="memory-how">
      <h4 className="bv-label">{t('ui.MemoryView.howLabel')}</h4>
      <div className="bv-how-two">
        <dl className="bv-pairs" data-testid="memory-how-sources">
          {sources.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
        </dl>
        <ol data-testid="memory-how-layers">
          <Layer n={1} title={t('ui.MemoryView.l1')} when={t('ui.MemoryView.l1When')} tint="var(--color-text-dim)"
            right={block && <>{kRound(block.total_tokens)} / {kRound(block.budget)}</>}>
            {block && (
              <>
                <Split thin parts={groupsOf(rows, OWNERS_BAR).map((g) => ({ key: g.owner, size: g.total, hue: ownerHue(g.owner) }))} />
                <p data-testid="memory-how-order">{t('ui.MemoryView.l1Order', { files: fileOrder(rows) })}</p>
                <p>{partial.length ? t('ui.MemoryView.l1Partial', { files: partial.join(' · ') }) : t('ui.MemoryView.l1Whole')}</p>
              </>
            )}
          </Layer>
          <Layer n={2} title={t('ui.MemoryView.l2')} when={t('ui.MemoryView.l2When')} tint="var(--color-zone-work)"
            items={[t('ui.MemoryView.l2Daily'), t('ui.MemoryView.l2NorthStar'), t('ui.MemoryView.l2Sessions'), t('ui.MemoryView.l2Mcp'), t('ui.MemoryView.l2Time')]} />
          <Layer n={3} title={t('ui.MemoryView.l3')} when={t('ui.MemoryView.l3When')} tint="var(--color-zone-cognitive)"
            right={brought != null && <span data-testid="memory-how-recalled"><Trans i18nKey="ui.MemoryView.l3Hits" values={{ count: brought }} components={b} /></span>}
            items={[t('ui.MemoryView.l3Ddd'), t('ui.MemoryView.l3Agent'), t('ui.MemoryView.l3Recalled')]} />
          <Layer n={4} title={t('ui.MemoryView.l4')} when={t('ui.MemoryView.l4When')} tint="var(--color-primary)" />
          <Layer n={5} title={t('ui.MemoryView.l5')} when={t('ui.MemoryView.l5When')} tint="var(--color-text-dim)"
            items={[t('ui.MemoryView.l5Repo'), t('ui.MemoryView.l5Checkout'), t('ui.MemoryView.l5Language')]} />
        </ol>
      </div>
      <p className="bv-loop" data-testid="memory-how-loop">
        {landed.data && totals ? (
          <Trans i18nKey="ui.MemoryView.loopNumbers" components={b}
            values={{ written: landed.data.steps.written.toLocaleString(), files: landed.data.landed.filter((r) => r.written > 0).length, everyTurn: totals[0].toLocaleString() }} />
        ) : t('ui.MemoryView.loopPlain')}
      </p>
    </div>
  );
}
