/**
 * SearchBrains — what was found for the words typed above it: whole entries, best first, of
 * everything Swarm knows, or of one Brain (`brain`). Asked once the person paused; what was
 * found before stays until the next answer is there. A store that could not be searched is
 * named, so "nothing" is never said for what was not read.
 *
 * Two answers. The entries with the typed words stand at once and are never put in another
 * order. What fits best (a model looks for the meaning, in any language) comes some seconds
 * later into a card above them, whose place is kept from the start: a person may be reading by
 * then, and that nobody can tell, so nothing may move. It is asked for once per finished search,
 * not for a word still being typed or composed, and not when the first entry carries exactly
 * what was typed (`further`). When none answers it the card says so; when the model cannot be
 * asked, it points to the entries under it.
 *
 * @exports SearchBrains, searching
 */
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import type { BrainHit } from '../../../services/ddd';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { useComposing } from '../kit';
import { usePageFileOrder } from '../PageCanvas';
import { useBrainPage } from './brainPageApi';
import type { ViewKey } from './brainRows';
import { docsOf, KnowledgeEntries } from './KnowledgeEntry';
import { errorText } from './betterParts';

const PAUSE_MS = 350;
/** Without a letter for this long the search is finished: what fits best is looked for. */
const FINISHED_MS = 800;
/** From two characters on: the search has no word of one, in any script. */
export const searching = (words: string) => words.trim().length > 1;
/** The most one answer holds (backend brain_find.MAX_HITS). */
const MAX = 40;
/** Of what fits best, those in sight; the card is as high as they are (brain.css .br-fits). */
const FITS = 3;
const NONE: BrainHit[] = [];

const STORE: Record<string, string> = { brain: 'ui.BrainPage.allBrains', memory: 'ui.BrainPage.storeMemory', corrections: 'ui.BrainPage.storeCorrections',
  library: 'ui.BrainPage.library', repository: 'ui.BrainPage.repositories', code: 'ui.BrainPage.codeGraph' };

/** *words* once they did not change for *ms*. */
function usePaused(words: string, ms: number): string {
  const [paused, setPaused] = useState('');
  useEffect(() => {
    const id = setTimeout(() => setPaused(words), ms);
    return () => clearTimeout(id);
  }, [words, ms]);
  return paused;
}

/** Whether *words* did not change for *ms*; false again with every letter, also one taken back. */
function useStill(words: string, ms: number): boolean {
  const [still, setStill] = useState(false);
  useEffect(() => {
    setStill(false);
    const id = setTimeout(() => setStill(true), ms);
    return () => clearTimeout(id);
  }, [words, ms]);
  return still;
}

export function SearchBrains({ words, brain, within }: { words: string; brain?: string; within?: ViewKey }) {
  const { t } = useTranslation();
  const typed = words.trim();
  const asked = usePaused(typed, PAUSE_MS);
  const finished = useStill(typed, FINISHED_MS);
  const composing = useComposing();
  const q = useQuery({ ...overlayQuery.brainSearch(asked, brain), enabled: searching(asked), placeholderData: keepPreviousData });
  const { data } = q;
  const busy = q.isPlaceholderData || asked !== typed;
  // said by the first answer to these words, and kept: read again (a withdrawal, the window's
  // focus) it may differ, and a card that came or went would move what is being read
  const [said, setSaid] = useState({ query: '', further: false });
  if (data && said.query !== data.query) setSaid({ query: data.query, further: !!data.further });
  const further = !!data && (said.query === data.query ? said.further : !!data.further);
  const look = overlayQuery.brainFurther(data?.query ?? '', brain);
  const f = useQuery({ ...look, enabled: further && !busy && finished && !composing });
  // going on typing gives up what was asked for: it never shows once a newer search is under way
  const qc = useQueryClient();
  const key = look.queryKey.join('\n');
  useEffect(() => { if (busy) void qc.cancelQueries({ queryKey: look.queryKey }); }, [busy, key]); // eslint-disable-line react-hooks/exhaustive-deps -- the key by its words
  const { gone } = useBrainPage();
  const hits = data?.items ?? NONE;
  const best = useMemo(() => f.data?.items.slice(0, f.data.best).filter((h) => !h.anchor || !gone.has(h.anchor)) ?? NONE, [f.data, gone]);
  // those of the words first: ↑ and ↓ go on from the open file as they did before the others came
  usePageFileOrder(useMemo(() => docsOf([...hits, ...best]), [best, hits]));
  if (q.isError && !data) return <OverlayError testid="brain-search-error" message={t('ui.BrainPage.searchFailed', { error: errorText(q.error) })} onRetry={() => { void q.refetch(); }} />;
  if (!data) return <OverlayLoading label={t('ui.BrainPage.searching')} testid="brain-searching" />;
  const looking = further && !f.data && !f.isError;
  // with no entry of the words there is none to point to, and nothing that could move
  const fits = further && (hits.length > 0 || looking || best.length > 0);
  const n = hits.length;
  const heading = n === 0 ? t('ui.BrainPage.foundNone', { words: data.query })
    : fits ? t(n < MAX ? 'ui.BrainPage.withWords' : 'ui.BrainPage.withWordsMost', { count: n, n })
      : t(n < MAX ? 'ui.BrainPage.found' : 'ui.BrainPage.foundMost', { count: n, n, words: data.query });
  return (
    <section aria-busy={busy} data-testid="brain-found">
      {fits && (
        <div className="br-fits" data-testid="brain-fits" aria-busy={looking}>
          <h3>{t('ui.BrainPage.fits')}</h3>
          <p className={best.length > 0 ? 'sr-only' : 'lk-card'} role="status">{best.length > 0 ? t('ui.BrainPage.fitsFound', { count: best.length })
            : t(looking ? 'ui.BrainPage.fitsLooking' : f.data?.looked ? 'ui.BrainPage.fitsNone' : 'ui.BrainPage.fitsWords')}</p>
          <KnowledgeEntries card key={data.query} hits={best} first={FITS} words={data.query} within={within} preview testid="brain-fits-hits" />
        </div>
      )}
      {(n > 0 || !fits) && <h3 className="br-found" role="status">{heading}</h3>}
      {data.unread.length > 0 && (
        <OverlayError compact testid="brain-search-unread" onRetry={() => { void q.refetch(); }}
          message={t('ui.BrainPage.notSearched', { stores: data.unread.map((s) => t(STORE[s] ?? s)).join(t('ui.BrainPage.comma')) })} />
      )}
      <KnowledgeEntries card key={data.query} hits={hits} first={MAX} words={data.query} within={within} preview testid="brain-hits" />
    </section>
  );
}
