/**
 * ExplorerHeader — the tools of the SwarmWS tree: a filter over the names that are loaded
 * (ExplorerContext: setSearchQuery → matchedPaths, which VirtualizedTree marks; Escape empties
 * it), show hidden items, sort, fold and unfold all, open a file from the disk. They stand in the
 * page's one bar, between the location's facts and its refresh (LocationHeader).
 * `AddFiles` is the button that adds files of the computer to the folder that is selected (its
 * name is on it; ./addFiles); it stands beside the page's title.
 *
 * Sort: cycles default → name-asc → name-desc → git-first → default. 'default'
 * keeps the built-in ordering (dirs-first + date-desc for Knowledge/Attachments).
 * There is no mtime/size sort — TreeNode carries no timestamp field.
 *
 * @exports ExplorerHeader, AddFiles
 */

import { useTreeData, useSearch, useSelection, type SortMode } from '../../contexts/ExplorerContext';
import { useTranslation } from 'react-i18next';
import { clearOnEscape } from '../bots/kit';
import { Act, Find } from '../look';
import { OpenFileButton } from './OpenFileButton';

/** Sort cycle order + the icon/label (an i18n key) shown for each mode. */
const SORT_CYCLE: SortMode[] = ['default', 'name-asc', 'name-desc', 'git-first'];
const SORT_META: Record<SortMode, { icon: string; label: string }> = {
  'default': { icon: 'sort', label: 'ui.ExplorerHeader.sortDefault' },
  'name-asc': { icon: 'sort_by_alpha', label: 'ui.ExplorerHeader.sortNameAsc' },
  'name-desc': { icon: 'sort_by_alpha', label: 'ui.ExplorerHeader.sortNameDesc' },
  'git-first': { icon: 'commit', label: 'ui.ExplorerHeader.sortGitFirst' },
};

/** `onAdd`: add files to `addTo`, a folder's path. `adding`: some are on their way. */
export function AddFiles({ addTo, onAdd, adding = false }: { addTo: string; onAdd: (folder: string) => void; adding?: boolean }) {
  const { t } = useTranslation();
  return (
    <span className="ou-add" data-busy={adding || undefined}>
      <Act icon={adding ? 'progress_activity' : 'upload_file'} onClick={() => onAdd(addTo)} disabled={adding} aria-busy={adding || undefined} title={addTo} data-testid="explorer-add-files">
        <span className="lk-cut">{t('ui.ExplorerHeader.addTo', { folder: addTo.split('/').pop() })}</span>
      </Act>
    </span>
  );
}

export default function ExplorerHeader() {
  const { t } = useTranslation();
  const { showHidden, setShowHidden } = useTreeData();
  const { searchQuery, setSearchQuery } = useSearch();
  const { collapseAll, expandAll, sortMode, setSortMode } = useSelection();

  const cycleSort = () => {
    const idx = SORT_CYCLE.indexOf(sortMode);
    const next = SORT_CYCLE[(idx + 1) % SORT_CYCLE.length];
    setSortMode(next);
  };
  const tool = (icon: string, label: string, onClick: () => void, testid: string, on?: boolean) => (
    <Act icon={icon} title={label} aria-label={label} aria-pressed={on} onClick={onClick} data-testid={testid} />
  );

  return (
    <div data-testid="explorer-header" className="ou-tools">
      <Find type="search" value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)} onKeyDown={clearOnEscape(searchQuery, setSearchQuery)}
        placeholder={t('ui.ExplorerHeader.filterLoaded')} aria-label={t('ui.ExplorerHeader.searchWorkspace')}
        data-testid="explorer-search-input" data-workspace-filter="" />
      {tool(showHidden ? 'visibility' : 'visibility_off', t(showHidden ? 'ui.ExplorerHeader.hideHidden' : 'ui.ExplorerHeader.showHidden'), () => setShowHidden(!showHidden), 'explorer-show-hidden', !!showHidden)}
      {tool(SORT_META[sortMode].icon, t(SORT_META[sortMode].label), cycleSort, 'explorer-sort-toggle', sortMode !== 'default')}
      {tool('unfold_less', t('ui.ExplorerHeader.collapseAll'), collapseAll, 'explorer-collapse-all')}
      {tool('unfold_more', t('ui.ExplorerHeader.expandAll'), expandAll, 'explorer-expand-all')}
      <OpenFileButton />
    </div>
  );
}
