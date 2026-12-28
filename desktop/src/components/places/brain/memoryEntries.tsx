/**
 * memoryEntries — entries of what every reply carries, each opening in place: its whole text,
 * the file it is in (which opens beside the page) and "This is not right". Closed it is its
 * title and where it is from: what it was noticed by (its signal) is in the text. The first
 * few of a list, the rest behind one button (`EntriesMore`).
 *
 * @exports EntryList, EntriesMore, useLeft, FIRST
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Act } from '../../look';
import { Entry, Marked } from '../kit';
import { usePageCanvas } from '../PageCanvas';
import { EntryText, Inline } from './memoryEntryText';
import { Unfold } from './betterParts';
import { useBrainPage } from './brainPageApi';
import { NotRight } from './Withdraw';
import { FILE_OF, around, contextFile, entryTitle, shortTitle, typeKey, type BrainEntry } from './memoryData';

/** How many entries a list shows before it is asked for all. */
export const FIRST = 6;

/** The entries that were not just withdrawn. */
export function useLeft(entries: BrainEntry[]): BrainEntry[] {
  const { gone } = useBrainPage();
  return entries.filter((e) => !e.anchor || !gone.has(e.anchor));
}

/** `plain`: the type its zone already says, not repeated in the rows. `all`: no folding. */
export function EntryList({ entries, plain, words = '', all = false }: { entries: BrainEntry[]; plain?: string; words?: string; all?: boolean }) {
  const left = useLeft(entries);
  return <div className="bv-rows">{(all ? left : left.slice(0, FIRST)).map((e) => <EntryRow key={e.key} entry={e} plain={plain} words={words} />)}</div>;
}

export function EntriesMore({ count, whole, onWhole }: { count: number; whole: boolean; onWhole: (v: boolean) => void }) {
  const { t } = useTranslation();
  if (count <= FIRST) return null;
  return <div className="bv-more"><Unfold open={whole} onClick={() => onWhole(!whole)} testid="memory-more">{whole ? t('ui.MemoryView.showLess') : t('ui.MemoryView.showAll', { count })}</Unfold></div>;
}

function EntryRow({ entry: e, plain, words }: { entry: BrainEntry; plain?: string; words: string }) {
  const { t } = useTranslation();
  const { file, open } = usePageCanvas();
  const at = contextFile(FILE_OF[e.source]);
  const [opened, setOpened] = useState(false);
  const title = entryTitle(e);
  const shown = opened ? title : shortTitle(title);
  const has = (s: string) => s.toLowerCase().includes(words.toLowerCase());
  const hit = !words || has(shown) ? '' : around(has(title) ? title : e.text, words);
  const side = [e.id !== title && e.id, e.type !== plain && t(`ui.MemoryView.type_${typeKey(e.type)}`, { defaultValue: e.type }), e.date?.slice(5)];
  return (
    <Entry testid={`memory-entry-${e.source}`} open={opened} onToggle={() => setOpened(!opened)} side={side.filter(Boolean).join(' · ')}
      title={<><span className="bv-title" data-long={e.source === 'rules' || undefined}><Inline text={shown} words={words} /></span>
        {hit && <span className="bv-hit"><Marked text={hit} words={words} /></span>}</>}>
      {e.text && <EntryText text={e.text} words={words} />}
      <div className="bv-foot">
        <Act small icon="description" aria-pressed={file?.path === at.path} onClick={() => open(at)} data-testid="memory-entry-file">{at.title}</Act>
        {(e.date || e.meta) && <span>{[e.date, e.source === 'rules' && e.meta].filter(Boolean).join(' · ')}</span>}
        <NotRight entry={{ title, doc: at.title ?? '', anchor: e.anchor, brain: null, path: at.path }} testid="memory-not-right" />
      </div>
    </Entry>
  );
}
