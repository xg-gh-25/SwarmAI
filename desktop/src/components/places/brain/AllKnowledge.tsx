/**
 * AllKnowledge — everything a Brain learned while Swarm worked (GET /ddd/brains/{name}/knowledge,
 * design docs/design/2026-10-30-brain-change-feed.md): this week, this month or all, by type,
 * newest first. What is listed is in effect already; the one thing to do is take out what is
 * wrong. At the end what the person took out, and the Brain's files.
 *
 * @exports AllKnowledge
 */
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useBrainKnowledge, type BrainHit, type KnowledgeItem, type KnowledgeRange } from '../../../services/ddd';
import { LibraryTree } from '../../layout/LibraryTree';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { Kinds } from '../kit';
import { useBrainPage, useOpenDoc } from './brainPageApi';
import { KnowledgeEntries, typeName } from './KnowledgeEntry';
import { whenText } from './when';
import { errorText } from './betterParts';

const TYPES = ['decision', 'correction', 'principle', 'model', 'guideline', 'pitfall', 'process'];
const SOURCES = new Set(['S0', 'S1', 'S2', 'S3', 'S4', 'S5', 'S6', 'S7']);
const RANGE_KEY: Record<KnowledgeRange, string> = { week: 'ui.BrainPage.rangeWeek', month: 'ui.BrainPage.rangeMonth', all: 'ui.BrainPage.rangeAll' };
const EMPTY_KEY: Record<KnowledgeRange, string> = { week: 'ui.BrainPage.emptyWeek', month: 'ui.BrainPage.emptyMonth', all: 'ui.BrainPage.emptyAll' };
const PAGE = 50;

const hitOf = (i: KnowledgeItem, brain: string): BrainHit => ({
  title: i.title, text: i.text.replace(/^-\s*\[[^\]]*\]\s*\*\*[^*]+\*\*\s*(?:—\s*)?/, '').trim(), type: i.type, store: 'brain', brain, doc: i.doc,
  section: i.section, path: i.path, line: null, date: i.written_at, archived: false, anchor: i.anchor });

/** `name`: as the API names the Brain (`General` the built-in one). `inAll`: how many entries
 *  its documents hold, those written by hand included; absent when that is not known. */
export function AllKnowledge({ name, root, inAll }: { name: string; root: string; inAll?: number }) {
  const { t, i18n } = useTranslation();
  const { gone } = useBrainPage();
  const doc = useOpenDoc();
  const [range, setRange] = useState<KnowledgeRange>('week');
  const [type, setType] = useState('');
  const [files, setFiles] = useState(false);
  const { data, error, refetch } = useBrainKnowledge(name, range);
  const items = useMemo(() => (data?.layers ?? []).flatMap((l) => l.items).filter((i) => !i.anchor || !gone.has(i.anchor))
    .sort((a, b) => (Date.parse(b.written_at ?? '') || 0) - (Date.parse(a.written_at ?? '') || 0)), [data, gone]);
  const byAnchor = useMemo(() => new Map(items.flatMap((i) => (i.anchor ? [[i.anchor, i] as const] : []))), [items]);
  const kinds = TYPES.map((k) => ({ key: k, n: items.filter((i) => i.type === k).length })).filter((k) => k.n > 0);
  const kind = kinds.some((k) => k.key === type) ? type : '';
  const hits = useMemo(() => items.filter((i) => !kind || i.type === kind).map((i) => hitOf(i, name)), [items, kind, name]);

  /** Where it came from, and what it adds to. */
  const note = (h: BrainHit) => {
    const i = h.anchor ? byAnchor.get(h.anchor) : undefined;
    if (!i) return null;
    const from = !i.source ? t('ui.BrainPage.source_expired') : SOURCES.has(i.source) ? t(`ui.BrainPage.source_${i.source}`) : i.source;
    return <><span title={i.source_ref ?? undefined}>{t('ui.BrainPage.comma')}{from}</span>{i.collected && <>{t('ui.BrainPage.comma')}{t('ui.BrainPage.collected')}</>}
      {i.adds_to && <span className="block" data-testid="entry-adds">{t('ui.BrainPage.addsTo', { title: i.adds_to })}</span>}</>;
  };
  const byHand = inAll != null && data ? inAll - data.counts.all - (data.counts.replaced ?? 0) : 0;
  const out = data?.withdrawn;
  return (
    <div data-testid="brainhub-learned">
      <Kinds value={range} onChange={setRange} label={t('ui.BrainPage.rangeLabel')} testid="learned-range"
        items={(['week', 'month', 'all'] as const).map((r) => ({ key: r, label: t(RANGE_KEY[r]) }))} />
      {error && !data ? <OverlayError testid="learned-error" message={t('ui.BrainPage.learnedFailed', { error: errorText(error) })} onRetry={() => { void refetch(); }} />
        : !data ? <OverlayLoading testid="learned-loading" /> : (
          <>
            {kinds.length > 1 && <Kinds value={kind} onChange={setType} label={t('ui.BrainPage.typeLabel')} testid="learned-type"
              items={[{ key: '', label: t('ui.BrainPage.everyType', { n: items.length.toLocaleString() }) }, ...kinds.map((k) => ({ key: k.key, label: `${typeName(k.key, t)} ${k.n.toLocaleString()}` }))]} />}
            {hits.length === 0 ? <p className="pl-quiet" data-testid="learned-empty">{t(EMPTY_KEY[range])}</p>
              : <KnowledgeEntries key={`${range}${kind}`} hits={hits} first={PAGE} within={name} note={note} testid="learned-entries" />}
            {byHand > 0 && <p className="pl-quiet br-written" data-testid="learned-by-hand">{t('ui.BrainPage.byHand', { count: byHand, n: byHand.toLocaleString() })}</p>}
            {out && (out.count === 0 ? <p className="pl-quiet br-written" data-testid="learned-withdrawn-line">{t('ui.BrainPage.withdrawnNone')}</p> : (
              <details className="br-written" data-testid="learned-withdrawn">
                <summary className="pl-quiet" data-testid="learned-withdrawn-line">{t('ui.BrainPage.withdrawnLine', { count: out.count, written: (data.counts.all + out.count).toLocaleString() })}</summary>
                {out.items.map((w, i) => (
                  <div key={`${w.at}-${i}`} className="br-out">
                    <p>{[typeName(w.type, t), w.title].filter(Boolean).join(t('ui.BrainPage.colon'))}</p>
                    <p className="pl-quiet">{t(w.carried_by === 'agent' ? 'ui.BrainPage.withdrawnOnYourWords' : 'ui.BrainPage.withdrawnMeta', {
                      written: whenText(w.written_at, i18n.language, t) || t('ui.BrainPage.unknownTime'), at: whenText(w.at, i18n.language, t) || '—',
                      reason: w.reason || '—', said: w.said || w.reason || '—' })}</p>
                  </div>
                ))}
              </details>
            ))}
          </>
        )}
      <section className="br-fold">
        <button type="button" className="br-part text-left" data-row aria-expanded={files} onClick={() => setFiles(!files)} data-testid="brain-files-toggle"><b>{t('ui.BrainPage.files')}</b><small>{root}</small></button>
        {/* the frame gives the tree the height it may use; a shorter one is as high as its rows */}
        {files && <div className="br-tree" data-testid="brain-files"><LibraryTree rootPath={root} onFileOpen={(p) => doc.open(p)} hugContent /></div>}
      </section>
    </div>
  );
}
