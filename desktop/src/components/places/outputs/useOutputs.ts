/**
 * useOutputs — what the Outputs page reads: the product list, Pollinate's works and the
 * names of the Swarm Out runs, as outcomes; and the star, which is written at once.
 *
 * The product list is filled in the background on the first run of the app: while it is empty
 * it is read again every POLL_MS, until POLL_MAX_MS after the first empty answer, so an empty
 * workspace is not asked for ever. A list that could never be read waits for the person. Nothing
 * else here is polled.
 *
 * @exports useOutputs, Outputs
 */
import { useCallback, useMemo, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { radarService, type Product } from '../../../services/radar';
import { ARTIFACTS_WORKSPACE, overlayQuery } from '../../layout/overlayQueries';
import { useRuns } from '../../swarm-out/live';
import { madeOf, starOf, type Made } from './model';

const POLL_MS = 2500;
const POLL_MAX_MS = 45_000;
const PRODUCTS_KEY = overlayQuery.artifactsProducts().queryKey;

export interface Outputs {
  /** `failed`: the list of files could not be read and none was read before, so nothing is known */
  state: 'loading' | 'failed' | 'ready';
  /** the works could not be read; what else was made is listed */
  worksFailed: boolean;
  retry: () => void;
  rows: Product[];
  /** the paths of `rows` */
  listed: ReadonlySet<string>;
  made: Made[];
  toggleStar: (o: Made) => void;
  toggleFileStar: (p: Product) => void;
}

export function useOutputs(): Outputs {
  const qc = useQueryClient();
  const emptySince = useRef(0);
  const products = useQuery({
    ...overlayQuery.artifactsProducts(),
    refetchInterval: (query) => {
      const rows = query.state.data as Product[] | undefined;
      if (!Array.isArray(rows) || rows.length > 0) return false;
      emptySince.current ||= Date.now();
      return Date.now() - emptySince.current > POLL_MAX_MS ? false : POLL_MS;
    },
  });
  const works = useQuery(overlayQuery.pollinateWorks());
  const runs = useRuns(false);
  const rows = useMemo(() => (Array.isArray(products.data) ? products.data : []), [products.data]);
  const listed = useMemo(() => new Set(rows.map((r) => r.path)), [rows]);
  const made = useMemo(() => {
    const titles = new Map((runs.data?.runs ?? []).map((r) => [r.dispatch_id, r.title]));
    return madeOf(rows, works.data?.works ?? [], (id) => titles.get(id));
  }, [rows, works.data, runs.data]);

  // the star is a file's: shown at once, put back when it could not be written
  const setStar = useCallback(async (path: string, starred: boolean) => {
    const patch = (on: boolean) => qc.setQueryData<Product[]>(PRODUCTS_KEY, (list) =>
      (list ?? []).map((r) => (r.path === path ? { ...r, starred: on } : r)));
    patch(starred);
    try {
      await radarService.setStarred(ARTIFACTS_WORKSPACE, path, starred);
      void qc.invalidateQueries({ queryKey: PRODUCTS_KEY });
    } catch {
      patch(!starred);
    }
  }, [qc]);
  const toggleFileStar = useCallback((p: Product) => {
    const now = qc.getQueryData<Product[]>(PRODUCTS_KEY)?.find((r) => r.path === p.path)?.starred ?? p.starred ?? false;
    void setStar(p.path, !now);
  }, [qc, setStar]);
  const toggleStar = useCallback((o: Made) => {
    const { on, file } = starOf(o, listed);
    // an outcome is starred by any of its files, so none of them stays starred
    if (on) o.files.filter((f) => f.starred).forEach((f) => { void setStar(f.path, false); });
    else if (file) void setStar(file.path, true);
  }, [listed, setStar]);

  const { refetch: readFiles } = products;
  const { refetch: readWorks } = works;
  const retry = useCallback(() => { void readFiles(); void readWorks(); }, [readFiles, readWorks]);
  return {
    // the works are waited for too: a deck that arrives a moment later would move every card
    state: products.isPending || works.isPending ? 'loading' : products.isError && !products.data?.length ? 'failed' : 'ready',
    worksFailed: works.isError && !works.data, retry, rows, listed, made, toggleStar, toggleFileStar,
  };
}
