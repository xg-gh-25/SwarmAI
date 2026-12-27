/**
 * useOutputNames — what the Canvas calls its files: the names of the Outputs page.
 *
 * The rule is the Outputs page's own (layout/outcomes `fileTitle`, `nameFiles`); this only
 * gives it what it needs. A row of this session carries its title and label from the backend.
 * A file being looked at is a path: when it is one of the outputs the Outputs page lists, it is
 * named from that list (the same cached read, GET /artifacts/products); any other file, a
 * source file for one, keeps its file name.
 *
 * @exports useOutputNames — the names of the list's rows and of the Browsing row
 * @exports useQuestionNames — two files named in one sentence, told apart when their names are one
 * @exports useShownFileName — the name of the file on show, as its row says it
 */
import { useCallback, useContext, useMemo } from 'react';
import { QueryClient, QueryClientContext, useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../layout/overlayQueries';
import { baseName, nameFiles, type FileName } from '../layout/outcomes';
import { orderOutputs } from '../../hooks/railSsot';
import type { GroupedReferencedFiles, ReferencedFile } from '../../hooks/useReferencedFiles';
import type { Product } from '../../services/radar';

/** Stands in where nothing provides a query client (a panel rendered alone): never fetches. */
const NO_CLIENT = new QueryClient();

const isAbsolute = (p: string) => p.startsWith('/') || /^[A-Za-z]:[\\/]/.test(p);

/** The product at *path*, from the Outputs page's list. The list's paths are relative to the
 *  workspace, and so is the path of an opened workspace file: an absolute one is no product. */
function useProduct(path: string | undefined): Product | undefined {
  const client = useContext(QueryClientContext);
  const { data } = useQuery({
    ...overlayQuery.artifactsProducts(),
    enabled: !!client && !!path && !isAbsolute(path),
    refetchOnWindowFocus: false,
    select: useCallback((rows: Product[]) => rows.find((p) => p.path === path), [path]),
  }, client ?? NO_CLIENT);
  return path ? data : undefined;
}

export interface OutputNames {
  rows: Map<ReferencedFile, FileName>;
  /** The file on show when it is none of *outputs*; null: it is one, or nothing is shown. */
  browsing: FileName | null;
}

export function useOutputNames(outputs: ReferencedFile[], shownPath: string | undefined): OutputNames {
  // an opened file's path is the resolved one, a row's is the display path: compare both
  const looking = shownPath && !outputs.some((f) => f.path === shownPath || f.absolutePath === shownPath)
    ? shownPath : undefined;
  const product = useProduct(looking);
  return useMemo(() => {
    const extra = looking ? [product ?? { path: looking, title: baseName(looking.replace(/\\/g, '/')) }] : [];
    const names = nameFiles([...outputs, ...extra]);
    return {
      rows: new Map(outputs.map((f, i) => [f, names[i]])),
      browsing: looking ? names[outputs.length] : null,
    };
  }, [outputs, looking, product]);
}

export function useShownFileName(files: GroupedReferencedFiles, shownPath: string | undefined): string {
  const outputs = useMemo(() => orderOutputs(files), [files]);
  const { rows, browsing } = useOutputNames(outputs, shownPath);
  if (browsing) return browsing.name;
  const row = outputs.find((f) => f.path === shownPath || f.absolutePath === shownPath);
  return (row && rows.get(row)?.name) ?? '';
}

export function useQuestionNames(files: GroupedReferencedFiles, a: string | undefined, b: string | undefined): [string, string] {
  const [first, second] = [useShownFileName(files, a), useShownFileName(files, b)];
  if (!a || !b) return [first, second];
  const said = nameFiles([{ path: a, title: first }, { path: b, title: second }])
    .map((n) => (n.apart ? `${n.name} (${n.apart})` : n.name));
  return [said[0], said[1]];
}
