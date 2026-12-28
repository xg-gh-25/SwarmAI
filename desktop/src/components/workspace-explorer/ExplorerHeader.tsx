/**
 * ExplorerHeader — the tools of the SwarmWS tree, in one row: a filter over the names that are
 * loaded (ExplorerContext: setSearchQuery → matchedPaths, which VirtualizedTree marks; Escape
 * empties it), show hidden items, sort, fold and unfold all, open a file from the disk, and add files from the computer to the folder
 * that is selected (its name is on the button; ./addFiles). The
 * location's name and refresh are in the row above (LocationHeader).
 *
 * Sort: cycles default → name-asc → name-desc → git-first → default. 'default'
 * keeps the built-in ordering (dirs-first + date-desc for Knowledge/Attachments).
 * There is no mtime/size sort — TreeNode carries no timestamp field.
 */

import { useTreeData, useSearch, useSelection, type SortMode } from '../../contexts/ExplorerContext';
import { useTranslation } from 'react-i18next';
import { clearOnEscape } from '../bots/kit';
import { OpenFileButton } from './OpenFileButton';

/** Sort cycle order + the icon/label (an i18n key) shown for each mode. */
const SORT_CYCLE: SortMode[] = ['default', 'name-asc', 'name-desc', 'git-first'];
const SORT_META: Record<SortMode, { icon: string; label: string }> = {
  'default': { icon: 'sort', label: 'ui.ExplorerHeader.sortDefault' },
  'name-asc': { icon: 'sort_by_alpha', label: 'ui.ExplorerHeader.sortNameAsc' },
  'name-desc': { icon: 'sort_by_alpha', label: 'ui.ExplorerHeader.sortNameDesc' },
  'git-first': { icon: 'commit', label: 'ui.ExplorerHeader.sortGitFirst' },
};

/** Small icon button matching the existing header action style. */
function HeaderIconButton({
  icon, title, onClick, testId, active = false,
}: {
  icon: string;
  title: string;
  onClick: () => void;
  testId: string;
  active?: boolean;
}) {
  return (
    <button
      onClick={onClick}
      title={title}
      aria-label={title}
      data-testid={testId}
      className={`icon-btn transition-colors ${
        active
          ? 'text-[var(--color-text)] bg-[var(--color-hover)]'
          : 'text-[var(--color-text-muted)] hover:bg-[var(--color-hover)] hover:text-[var(--color-text)]'
      }`}
    >
      <span className="material-symbols-outlined icon-sm">{icon}</span>
    </button>
  );
}

/** `onAdd`: add files to `addTo`, a folder's path. `adding`: some are on their way. */
export default function ExplorerHeader({ addTo, onAdd, adding = false }: { addTo: string; onAdd: (folder: string) => void; adding?: boolean }) {
  const { t } = useTranslation();
  const { showHidden, setShowHidden } = useTreeData();
  const { searchQuery, setSearchQuery } = useSearch();
  const { collapseAll, expandAll, sortMode, setSortMode } = useSelection();

  const cycleSort = () => {
    const idx = SORT_CYCLE.indexOf(sortMode);
    const next = SORT_CYCLE[(idx + 1) % SORT_CYCLE.length];
    setSortMode(next);
  };

  return (
    <div data-testid="explorer-header" className="ou-tools">
      <label className="ou-filter">
        <span className="material-symbols-outlined icon-sm" aria-hidden>search</span>
        <input type="search" value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)} onKeyDown={clearOnEscape(searchQuery, setSearchQuery)}
          placeholder={t('ui.ExplorerHeader.filterLoaded')} aria-label={t('ui.ExplorerHeader.searchWorkspace')}
          data-testid="explorer-search-input" data-workspace-filter="" />
      </label>
      <HeaderIconButton
        icon={showHidden ? 'visibility' : 'visibility_off'}
        title={showHidden ? t('ui.ExplorerHeader.hideHidden') : t('ui.ExplorerHeader.showHidden')}
        onClick={() => setShowHidden(!showHidden)}
        testId="explorer-show-hidden"
        active={showHidden}
      />
      <HeaderIconButton
        icon={SORT_META[sortMode].icon}
        title={t(SORT_META[sortMode].label)}
        onClick={cycleSort}
        testId="explorer-sort-toggle"
        active={sortMode !== 'default'}
      />
      <HeaderIconButton icon="unfold_less" title={t('ui.ExplorerHeader.collapseAll')} onClick={collapseAll} testId="explorer-collapse-all" />
      <HeaderIconButton icon="unfold_more" title={t('ui.ExplorerHeader.expandAll')} onClick={expandAll} testId="explorer-expand-all" />
      <OpenFileButton />
      <button type="button" className="btn-sm btn-secondary ou-add" onClick={() => onAdd(addTo)} disabled={adding} aria-busy={adding || undefined}
        title={addTo} data-testid="explorer-add-files">
        <span className={`material-symbols-outlined icon-xs${adding ? ' animate-spin' : ''}`} aria-hidden>{adding ? 'progress_activity' : 'upload_file'}</span>
        <span>{t('ui.ExplorerHeader.addTo', { folder: addTo.split('/').pop() })}</span>
      </button>
    </div>
  );
}
