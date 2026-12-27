/**
 * memoryEntries — entries of what every reply carries, each opening in place: its whole text,
 * the file it is in (which opens beside the page) and "This is not right". The first few of a
 * list, the rest behind one line.
 *
 * @exports EntryList, FIRST
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Entry, Marked } from '../kit';
import { usePageCanvas } from '../PageCanvas';
import { EntryText, Inline } from './memoryEntryText';
import { useBrainPage } from './brainPageApi';
import { NotRight } from './Withdraw';
import { FILE_OF, around, contextFile, entryTitle, typeKey, type BrainEntry } from './memoryData';

/** How many entries a list shows before it is asked for all. */
export const FIRST = 6;

/** `plain`: the type its zone already says, not repeated in the rows. `all`: no folding. */
export function EntryList({ entries, plain, words = '', all = false }: { entries: BrainEntry[]; plain?: string; words?: string; all?: boolean }) {
  const { t } = useTranslation();
  const [whole, setWhole] = useState(false);
  const { gone } = useBrainPage();
  const left = entries.filter((e) => !e.anchor || !gone.has(e.anchor));
  const shown = all || whole ? left : left.slice(0, FIRST);
  return (
    <>
      <div>
        {shown.map((e) => <EntryRow key={e.key} entry={e} plain={plain} words={words} />)}
      </div>
      {!all && left.length > FIRST && (
        <button type="button" className="bt-link bv-more" aria-expanded={whole} onClick={() => setWhole(!whole)} data-testid="memory-more">
          {whole ? t('ui.MemoryView.showLess') : t('ui.MemoryView.showAll', { count: left.length })}
        </button>
      )}
    </>
  );
}

function EntryRow({ entry: e, plain, words }: { entry: BrainEntry; plain?: string; words: string }) {
  const { t } = useTranslation();
  const { file, open } = usePageCanvas();
  const at = contextFile(FILE_OF[e.source]);
  const title = entryTitle(e);
  const hit = words && !title.toLowerCase().includes(words.toLowerCase()) ? around(e.text, words) : '';
  const side = [e.id !== title && e.id, e.type !== plain && t(`ui.MemoryView.type_${typeKey(e.type)}`, { defaultValue: e.type }), e.date?.slice(5)];
  return (
    <Entry testid={`memory-entry-${e.source}`} side={side.filter(Boolean).join(' · ')}
      title={<><Inline text={title} words={words} />{hit && <small className="bv-hit"><Marked text={hit} words={words} /></small>}</>}>
      {e.text && <EntryText text={e.text} words={words} />}
      <div className="bv-foot">
        <button type="button" className="bt-link" aria-pressed={file?.path === at.path} onClick={() => open(at)} data-testid="memory-entry-file">{at.title}</button>
        {(e.date || e.meta) && <span>{[e.date, e.source === 'rules' && e.meta].filter(Boolean).join(' · ')}</span>}
        <NotRight entry={{ title, doc: at.title ?? '', anchor: e.anchor, brain: null, path: at.path }} testid="memory-not-right" />
      </div>
    </Entry>
  );
}
