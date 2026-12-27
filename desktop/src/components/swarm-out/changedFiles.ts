/**
 * What a run changed, arranged for reading: per repository, the files to read with care
 * first (its protected paths), then the code, then the tests. Pure: whether a file is a
 * test is read from its path alone, by names common to every language.
 *
 * @exports isTestPath, repoChanges, isLandable, firstFile, sumOf, baseName, dirOf
 */
import type { SwarmOutRepoFact, SwarmOutResult, SwarmOutReturn, SwarmOutReviewState } from '../../services/swarmOut';

export interface ChangedFile { path: string; added: number | null; deleted: number | null }

export interface RepoChanges {
  /** the repository's address: what its files are read by; null when it has none here */
  url: string | null;
  /** the directory it had on the Hive: what tells two repositories apart */
  dir: string;
  /** the last two parts of its directory or address */
  name: string;
  ref: string | null;
  head: string | null;
  commits: string[];
  commitsTotal: number;
  care: ChangedFile[];
  code: ChangedFile[];
  tests: ChangedFile[];
  filesTotal: number;
  added: number;
  deleted: number;
  /** files the record counts and does not list */
  unlisted: number;
  /** why its commits did not come back */
  bundleError: string | null;
}

export const baseName = (p: string): string => p.replace(/[/\\]+$/, '').split(/[/\\]/).pop() || p;
export const dirOf = (p: string): string => (p.includes('/') ? p.replace(/\/[^/]*$/, '') || '/' : '');

const TEST_DIRS = new Set(['tests', 'test', '__tests__', 'spec']);
const TEST_NAME = /^test_|_test\.[^.]+$|\.(?:test|spec)\.[^.]+$|(?:^|[a-z0-9_])Tests?\.[^.]+$/;

export function isTestPath(path: string): boolean {
  const parts = path.split('/');
  const name = parts.pop() ?? '';
  return parts.some((d) => TEST_DIRS.has(d)) || TEST_NAME.test(name);
}

const shortName = (x: SwarmOutRepoFact): string => {
  const p = (x.dir || (x.url ?? '').replace(/^[^/:]+@[^/:]+:/, '')).replace(/\.git$/, '').split('/').filter(Boolean);
  return p.slice(-1)[0] ?? '';
};

/** The repositories the run changed. ``reviews``: what this machine already took back;
 *  ``taken``: what was taken back since the pop-up opened (it lists the files as they land). */
export function repoChanges(full: SwarmOutResult | null, reviews: SwarmOutReviewState[] = [],
  taken: Record<string, SwarmOutReturn | undefined> = {}): RepoChanges[] {
  return (full?.work.repos ?? []).filter((x) => x.files.length || x.commits.length || x.commits_total > 0).map((x) => {
    const rev = x.url ? taken[x.url] : undefined;
    const files: ChangedFile[] = rev?.files ?? x.files;
    const careful = new Set(rev?.protected_files ?? reviews.find((v) => v.url === x.url)?.protected_files ?? []);
    const total = rev?.files_total ?? x.files_total;
    return {
      url: x.url, dir: x.dir ?? x.url ?? '', name: shortName(x), ref: x.ref, head: x.head,
      commits: x.commits, commitsTotal: x.commits_total,
      care: files.filter((f) => careful.has(f.path)),
      code: files.filter((f) => !careful.has(f.path) && !isTestPath(f.path)),
      tests: files.filter((f) => !careful.has(f.path) && isTestPath(f.path)),
      filesTotal: total, added: x.added, deleted: x.deleted, unlisted: Math.max(0, total - files.length),
      bundleError: x.bundle?.error ?? null,
    };
  });
}

/** Whether a repository's commits can land here, by the backend's own rule
 *  (core/swarm_out_settle ``_code``: a sealed bundle with a directory). */
export function isLandable(x: SwarmOutRepoFact): boolean {
  return !!x.dir && !!x.bundle && !x.bundle.error && !!(x.bundle.sha256 || x.bundle.available);
}

/** The file the changes open on: the first to read with care, else the first of the code. */
export function firstFile(repos: RepoChanges[]): { url: string; path: string } | null {
  for (const pick of [(r: RepoChanges) => r.care, (r: RepoChanges) => r.code, (r: RepoChanges) => r.tests]) {
    for (const r of repos) if (r.url && pick(r).length) return { url: r.url, path: pick(r)[0].path };
  }
  return null;
}

export const sumOf = (files: ChangedFile[]): { added: number; deleted: number } =>
  files.reduce((n, f) => ({ added: n.added + (f.added ?? 0), deleted: n.deleted + (f.deleted ?? 0) }), { added: 0, deleted: 0 });
