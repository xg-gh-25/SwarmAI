/**
 * BrainList — the views of the Brain page as a list: the overview, those that go with the
 * person, every Brain (those with news in two lines, quiet ones in one). It stands left of any
 * view but the overview. With a file open, or on a narrow page, it is folded and the page's
 * title becomes the way to switch (`Switch`: the same rows in a menu). The look is the Bots
 * page's roster (bots.css) in the Brain's green; every name in it is in the full text colour.
 *
 * `CellList` is the honeycomb as rows, for a page too narrow for it: they stand on the page, so
 * each has the chevron of what opens.
 *
 * @exports BrainList, Switch, CellList, useOwnCells
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueries, useQuery, type UseQueryResult } from '@tanstack/react-query';
import { clearOnEscape, Ic, Mark } from '../../bots/kit';
import { Chevron } from '../../look';
import { overlayQuery } from '../../layout/overlayQueries';
import { useEscape } from '../../../hooks/useLayer';
import { BETTER, FILES, HOME, LIBRARY, MEMORY, type BrainRow, type ViewKey } from './brainRows';
import { MORE, NEW, type OwnCell } from './Honeycomb';
import { SOURCES, type ContextLite, type EntryGraph } from './memoryData';

/** From this many Brains the list has a search. */
const SEARCH_FROM = 10;
const BRAIN_HUE = 1;

interface LibraryWeek { this_week?: number; count?: number }

const total = (all: UseQueryResult<EntryGraph>[]) => all.reduce((n, q) => n + (q.data?.total ?? 0), 0);

/** What goes with the person. They are there at once; what each says comes when its
 *  own page's first read did (already read once the app runs: warmPlaces). */
export function useOwnCells(): OwnCell[] {
  const { t } = useTranslation();
  // counted as its own view counts them
  const kept = useQueries({ queries: SOURCES.map((s) => overlayQuery.brainEntries<EntryGraph>(s)), combine: total });
  const library = useQuery(overlayQuery.libraryRecent<LibraryWeek>()).data;
  const carried = useQuery(overlayQuery.contextLite<ContextLite>()).data?.token_block?.per_file.length ?? 0;
  return useMemo(() => {
    const files = library?.this_week ?? library?.count ?? 0;
    return [
      { key: LIBRARY, name: t('ui.BrainPage.library'), icon: 'menu_book', hue: 0,
        says: files > 0 ? t('ui.BrainPage.librarySays', { count: files, n: files.toLocaleString() }) : t('ui.BrainPage.libraryIs') },
      { key: MEMORY, name: t('ui.BrainPage.memory'), icon: 'psychology', hue: 2,
        says: kept > 0 ? t('ui.BrainPage.entries', { count: kept, n: kept.toLocaleString() }) : t('ui.BrainPage.memoryIs') },
      { key: FILES, name: t('ui.BrainPage.contextFiles'), icon: 'description', hue: 5,
        says: carried > 0 ? t('ui.BrainPage.contextFilesSays', { count: carried }) : t('ui.BrainPage.contextFilesIs') },
      { key: BETTER, name: t('ui.BrainPage.better'), icon: 'trending_up', hue: 3, says: t('ui.BrainPage.betterIs') },
    ];
  }, [kept, library, carried, t]);
}

function Row({ row, icon, hue, current, onOpen, overview, onPage }: {
  row: Pick<BrainRow, 'key' | 'name' | 'says' | 'mark'> & { quiet?: boolean }; icon: string; hue?: number; current: ViewKey; onOpen: (key: ViewKey) => void; overview?: boolean; onPage?: boolean;
}) {
  const line = row.quiet ? '' : row.mark && !row.says ? row.mark : row.says;
  return (
    <button type="button" className="bt-row text-left" data-quiet={line ? undefined : ''} data-overview={overview} data-testid={`brains-item-${row.key}`}
      aria-current={row.key === current ? 'page' : undefined} title={[row.name, row.mark ?? row.says].filter(Boolean).join(': ')}
      aria-label={[row.name, row.mark, row.says].filter(Boolean).join(', ')} onClick={() => onOpen(row.key)}>
      <Mark icon={icon} hue={hue} tone={row.mark ? 'warning' : undefined} label={row.mark} />
      <span className="bt-row-text"><span className="bt-row-name">{row.name}</span>{line && <span className="bt-row-line">{line}</span>}</span>
      {onPage && <Chevron />}
    </button>
  );
}

interface ListProps { rows: BrainRow[]; own: OwnCell[]; current: ViewKey; onOpen: (key: ViewKey) => void; note?: ReactNode }

function Rows({ rows, own, current, onOpen, note, autoFocus }: ListProps & { autoFocus?: boolean }) {
  const { t } = useTranslation();
  const [words, setWords] = useState('');
  const list = useRef<HTMLDivElement>(null);
  const q = words.trim().toLowerCase();
  const fits = (r: { name: string }) => !q || r.name.toLowerCase().includes(q);
  const brains = rows.filter(fits), mine = own.filter(fits);
  const goesWith = [MEMORY, FILES, LIBRARY, BETTER].flatMap((k) => mine.filter((o) => o.key === k));
  const first = [...goesWith, ...brains][0];
  const open = (key: ViewKey) => { setWords(''); onOpen(key); };
  useEffect(() => { list.current?.querySelector('[aria-current]')?.scrollIntoView?.({ block: 'nearest' }); }, [current]);
  return (
    <>
      {rows.length > SEARCH_FROM && (
        <input className="bt-search" value={words} onChange={(e) => setWords(e.target.value)} placeholder={t('ui.BrainPage.findBrain')} aria-label={t('ui.BrainPage.findBrain')}
          autoFocus={autoFocus} data-testid="brains-find" onKeyDown={(e) => {
            clearOnEscape(words, setWords)(e);
            if (e.key === 'Enter' && q && first) open(first.key);
          }} />
      )}
      <div className="bt-roster-list" ref={list}>
        {!q && <Row row={{ key: HOME, name: t('ui.BrainPage.overview'), says: t('ui.BrainPage.overviewIs') }} icon="hub" current={current} onOpen={open} overview />}
        {mine.length > 0 && (
          <div role="group" aria-label={t('ui.BrainPage.withYou')}>
            <h5 aria-hidden>{t('ui.BrainPage.withYou')}</h5>
            {goesWith.map((o) => <Row key={o.key} row={o} icon={o.icon} hue={o.hue} current={current} onOpen={open} />)}
          </div>
        )}
        {brains.length > 0 && (
          <div role="group" aria-label={t('ui.BrainPage.projectBrains')}>
            <h5 aria-hidden>{t('ui.BrainPage.projectBrains')}</h5>
            {brains.map((r) => <Row key={r.key} row={r} icon="hexagon" hue={BRAIN_HUE} current={current} onOpen={open} />)}
          </div>
        )}
        {q && !first && <p>{t('ui.BrainPage.findNone')}</p>}
        {note}
      </div>
      <div className="bt-foot">
        <button type="button" onClick={() => open(NEW)} data-testid="brains-item-new"><Ic n="add" /><span className="bt-foot-label">{t('ui.BrainPage.newBrain')}</span></button>
      </div>
    </>
  );
}

export function BrainList(props: ListProps) {
  const { t } = useTranslation();
  return <nav className="bt-roster" aria-label={t('ui.BrainPage.allBrains')} data-testid="brain-list"><Rows {...props} /></nav>;
}

/** The page's title as the way to another view, shown only while the list is folded
 *  (brain.css). ↑ and ↓ walk the rows, Escape closes the menu and nothing else. */
export function Switch({ name, ...props }: ListProps & { name: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const close = () => { setOpen(false); button.current?.focus(); };
  useEscape(open, close, menu);
  useLayoutEffect(() => {
    if (open && !menu.current?.contains(document.activeElement)) (menu.current?.querySelector<HTMLElement>('[aria-current]') ?? menu.current?.querySelector('button'))?.focus();
  }, [open]);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e: PointerEvent) => { if (!menu.current?.contains(e.target as Node) && !button.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('pointerdown', away);
    return () => document.removeEventListener('pointerdown', away);
  }, [open]);
  const walk = (e: KeyboardEvent) => {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const all = Array.from(menu.current?.querySelectorAll<HTMLElement>('input, button') ?? []);
    all[(all.indexOf(document.activeElement as HTMLElement) + (e.key === 'ArrowDown' ? 1 : -1) + all.length) % all.length]?.focus();
  };
  return (
    <span className="br-switch">
      <button ref={button} type="button" className="br-switch-name" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="brain-switch"
        title={t('ui.BrainPage.switch')}>{name}<Ic n="unfold_more" /></button>
      {open && (
        <div ref={menu} className="bt-roster br-menu" role="dialog" aria-label={t('ui.BrainPage.switch')} data-own-arrows onKeyDown={walk} data-testid="brain-switch-menu">
          <Rows {...props} autoFocus onOpen={(key) => { setOpen(false); props.onOpen(key); }} />
        </div>
      )}
    </span>
  );
}

/** Every cell as a row; `onlyBrains`: the list behind the honeycomb's last cell. */
export function CellList({ rows, own, onOpen, onlyBrains }: Pick<ListProps, 'rows' | 'own' | 'onOpen'> & { onlyBrains?: boolean }) {
  const { t } = useTranslation();
  const says = (r: BrainRow) => [r.says, r.mark].filter(Boolean).join(t('ui.BrainPage.comma'));
  return (
    <div className="br-cells" data-only={onlyBrains || undefined} data-testid="cell-list">
      {!onlyBrains && own.map((o) => <Row key={o.key} row={o} icon={o.icon} hue={o.hue} current={MORE} onOpen={onOpen} onPage />)}
      {rows.map((r) => <Row key={r.key} row={{ ...r, quiet: false, says: says(r) }} icon="hexagon" hue={BRAIN_HUE} current={MORE} onOpen={onOpen} onPage />)}
      <Row row={{ key: NEW, name: t('ui.BrainPage.newBrain'), says: t('ui.BrainPage.newBrainIs') }} icon="add" current={MORE} onOpen={onOpen} onPage />
    </div>
  );
}
