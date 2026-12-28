/**
 * librarySearch — what the library's search finds, the way a chat finds it (GET
 * /library/search): notes and documents, and what is in the added folders. A row opens its
 * file beside the page. A hit in a project's own code names its file from that project's root:
 * where it is on this machine is asked when it is opened (GET /workspace/file/resolve).
 *
 * @exports LibrarySearch
 */
import { useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import api from '../../../services/api';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { FileRow, Marked, Rows } from '../kit';
import { usePageCanvas } from '../PageCanvas';
import { pageFiles } from '../pageFiles';
import { toast, useMore, type More } from './betterParts';
import type { SearchHit, SearchResult } from './libraryData';

/** Already as a file is opened: from the workspace's root, or a whole path. */
const known = (source: string) => source.startsWith('Knowledge/') || source.startsWith('/');

export function LibrarySearch({ typed, words, waiting, more }: { typed: string; words: string; waiting: boolean; more: More }) {
  const { t } = useTranslation();
  const { file, open } = usePageCanvas();
  const q = useQuery({ ...overlayQuery.librarySearch<SearchResult>(words), enabled: !!words });
  const [found, setFound] = useState<Record<string, string>>({});
  const asked = useRef(0);
  const pending = waiting || q.isFetching;
  // a search that did not run is answered as no hits with an error: never "nothing found"
  const failed = !pending && (q.isError || !!q.data?.error);
  const hits = useMemo(() => (waiting || q.data?.error ? [] : q.data?.hits ?? []).filter((h) => h.source), [waiting, q.data]);
  const pathOf = (h: SearchHit) => (known(h.source) ? h.source : found[h.source]);
  const fileOf = (h: SearchHit, path: string) => ({ path, title: h.title || undefined });
  useMore(more, useMemo(() => hits.flatMap((h) => {
    const path = known(h.source) ? h.source : found[h.source];
    return path ? [{ path, title: h.title || undefined }] : [];
  }), [hits, found]));

  // several passages of one file can be found: the one that was opened is lit, else the first
  const [at, setAt] = useState(-1);
  const here = hits.map((h, i) => (file && pathOf(h) === file.path ? i : -1)).filter((i) => i >= 0);
  const lit = here.includes(at) ? at : here[0];

  const show = (h: SearchHit, i: number) => {
    const mine = ++asked.current;
    const path = pathOf(h);
    setAt(i);
    // another passage of the file that is open: it stays open (folded away, it is shown again)
    if (path && here.includes(i) && i !== lit && pageFiles.of('brain').side !== 'folded') return;
    if (path) { open(fileOf(h, path)); return; }
    void api.get<{ resolved_path: string }>('/workspace/file/resolve', { params: { path: h.source } }).then(({ data }) => {
      setFound((f) => ({ ...f, [h.source]: data.resolved_path }));
      // a later click wins, whatever answers first
      if (mine === asked.current) open(fileOf(h, data.resolved_path));
    }, () => { if (mine === asked.current) toast(t('ui.useCanvasHost.fileNotFound', { path: h.source }), 'warning'); });
  };
  return (
    <section data-testid="library-found" aria-busy={pending}>
      <h3 className="pl-zone" data-first role="status" data-testid="library-found-status">
        {pending ? t('ui.LibraryView.searching') : failed ? typed : t('ui.LibraryView.hits', { count: hits.length, query: typed })}
      </h3>
      {failed && <OverlayError testid="library-search-error" retryTestid="library-search-retry" message={t('ui.LibraryView.searchFailed')} onRetry={() => { void q.refetch(); }} />}
      {pending && hits.length === 0 && <OverlayLoading />}
      {!pending && !failed && hits.length === 0 && <p className="lk-card bv-none bv-pad" data-testid="library-found-none">{t('ui.LibraryView.noHits')}</p>}
      {/* several passages of one file can match: the place in the list keeps the keys apart */}
      {hits.length > 0 && <Rows>{hits.map((h, i) => (
        <FileRow key={`${h.source}#${i}`} testid="library-search-hit" icon={h.domain === 'codeintel' ? 'code' : 'description'} hue={h.domain === 'codeintel' ? 1 : 0} hint={h.source}
          open={i === lit} onOpen={() => show(h, i)}
          title={<Marked text={h.title || h.source} words={typed} />}
          side={[t(h.domain === 'codeintel' ? 'ui.LibraryView.kindCode' : 'ui.LibraryView.kindDocs'), h.mount_id && t('ui.LibraryView.inMount'), h.title && h.title !== h.source && h.source].filter(Boolean).join(' · ')} />
      ))}</Rows>}
    </section>
  );
}
