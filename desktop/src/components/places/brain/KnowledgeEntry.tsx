/**
 * KnowledgeEntry — one thing Swarm knows: what it says as a line that opens in place, then the
 * whole of it, where it is written, the document beside the page, and "this is not right".
 * Every list of entries on the Brain page is made of these.
 *
 * `KnowledgeEntries` is such a list: without the ones just withdrawn, the first `first` of it
 * and the rest behind one button. `docsOf` is the documents a list names, in its order: what
 * ↑ and ↓ walk while a file is open (usePageFileOrder).
 *
 * @exports KnowledgeEntry, KnowledgeEntries, docsOf, storeName
 */
import { useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { BrainHit } from '../../../services/ddd';
import { Act, Go, Tag, type Hue } from '../../look';
import { Entry } from '../kit';
import type { PageFile } from '../pageFiles';
import { GENERAL, type ViewKey } from './brainRows';
import { useBrainPage, useOpenDoc } from './brainPageApi';
import { FoundWords, inALine, Prose } from './Prose';
import { NotRight } from './Withdraw';
import { whenText } from './when';

const TYPES = new Set(['principle', 'correction', 'decision', 'model', 'guideline', 'pitfall', 'process']);
/** A type in the person's words; '' for a paragraph of a document. */
export const typeName = (type: string, t: TFunction) => (TYPES.has(type) ? t(`ui.BrainPage.type_${type}`) : '');

/** What is decided and what was corrected are told apart at a glance; the rest is one colour. */
const HUE: Record<string, Hue> = { decision: 0, correction: 3, pitfall: 4 };

const isGeneral = (name: string | null) => name === 'General';
/** Where it belongs: its Brain, or the store. */
export function storeName(h: BrainHit, t: TFunction): string {
  if (h.brain) return isGeneral(h.brain) ? t('ui.BrainPage.general') : h.brain;
  return t(h.store === 'memory' ? 'ui.BrainPage.storeMemory' : h.store === 'corrections' ? 'ui.BrainPage.storeCorrections' : 'ui.BrainPage.library');
}

export function docsOf(hits: BrainHit[]): PageFile[] {
  const seen = new Set<string>();
  return hits.flatMap((h) => (h.path && !seen.has(h.path) && seen.add(h.path) ? [{ path: h.path, title: h.doc }] : []));
}

export function KnowledgeEntry({ hit, words, within, preview, note }: {
  hit: BrainHit;
  /** the searched words, marked */
  words?: string;
  /** the Brain whose page this is on: not said again on every line */
  within?: ViewKey;
  /** its first words under the line while it is closed */
  preview?: boolean;
  /** said under the text: where it came from, what it adds to */
  note?: ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const { go } = useBrainPage();
  const doc = useOpenDoc();
  const [open, setOpen] = useState(false);
  const day = whenText(hit.date, i18n.language, t);
  const { path } = hit;
  const type = within ? typeName(hit.type, t) : '';
  const where = [t(hit.section ? 'ui.BrainPage.writtenIn' : 'ui.BrainPage.writtenInDoc', { doc: hit.doc, section: hit.section }),
    hit.archived && t('ui.BrainPage.fromArchive')].filter(Boolean).join(t('ui.BrainPage.comma'));
  return (
    <Entry testid="brain-entry" open={open} onToggle={() => setOpen(!open)}
      title={<><FoundWords text={hit.title} words={words} />
        {preview && !open && hit.text && <span className="br-preview"><FoundWords text={inALine(hit.text)} words={words} /></span>}</>}
      side={<>{type && <Tag hue={HUE[hit.type] ?? 5}>{type}</Tag>}{!within && <span className="br-where">{storeName(hit, t)}</span>}{day && <span>{day}</span>}</>}>
      {hit.text ? <Prose text={hit.text} words={words} /> : <p className="pl-quiet">{t('ui.BrainPage.noMore')}</p>}
      <p className="pl-quiet br-written">{where}{note}</p>
      <div className="lk-acts br-acts">
        {path && <Act small icon="article" aria-pressed={doc.path === path} onClick={() => doc.open(path, hit.doc)} data-testid="entry-doc">{t('ui.BrainPage.original')}</Act>}
        {hit.brain && !within && <Act small icon="hexagon" onClick={() => go(isGeneral(hit.brain) ? GENERAL : hit.brain!)} data-testid="entry-brain">{t('ui.BrainPage.openBrain', { name: storeName(hit, t) })}</Act>}
        <span className="lk-gap" />
        {hit.store !== 'code' && hit.store !== 'repository' && <NotRight entry={hit} />}
      </div>
    </Entry>
  );
}

const keyOf = (h: BrainHit, i: number) => h.anchor ?? `${h.path ?? h.doc}:${h.line ?? i}:${h.title}`;

/** `card`: on a card of its own; without it the list stands in one already. */
export function KnowledgeEntries({ hits, first = 5, testid, card, ...each }: {
  hits: BrainHit[]; first?: number; testid: string; card?: boolean; words?: string; within?: ViewKey; preview?: boolean; note?: (h: BrainHit) => ReactNode;
}) {
  const { t } = useTranslation();
  const { gone } = useBrainPage();
  const [limit, setLimit] = useState(first);
  const { note, ...same } = each;
  const all = hits.filter((h) => !h.anchor || !gone.has(h.anchor));
  const more = all.length - limit;
  const list = useRef<HTMLDivElement>(null);
  // the button may go with what it showed: the keyboard goes on from the first new one
  const showMore = () => {
    setLimit(limit + Math.max(first, 50));
    requestAnimationFrame(() => list.current?.querySelectorAll<HTMLElement>('.pl-entry > button')[limit]?.focus());
  };
  if (!all.length) return null;
  const rows = (
    <div ref={list} className="lk-rows" data-testid={testid}>
      {all.slice(0, limit).map((h, i) => <KnowledgeEntry key={keyOf(h, i)} hit={h} {...same} note={note?.(h)} />)}
      {more > 0 && <Go down onClick={showMore} data-testid={`${testid}-more`}>{t('ui.BrainPage.showMore', { count: more, n: more.toLocaleString() })}</Go>}
    </div>
  );
  return card ? <div className="lk-card">{rows}</div> : rows;
}
