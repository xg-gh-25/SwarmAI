/**
 * outcomes — the files Swarm made, grouped into what they are parts of (the Artifacts list).
 *
 * One piece of work leaves many files (a report and its pictures, a deck and its renders, a
 * Hive run and its evidence). The person looks for the piece of work, so one row is one
 * OUTCOME. Which files belong together is read from where they were put, never guessed from
 * their names' meaning (`outcomeKey`):
 *   - a Swarm Out run's files, wherever they are: the run;
 *   - a folder standing on a shelf (`Knowledge/<kind>`, a Brain's `deliverables`, `assets`,
 *     `Designs` or `Reports`): everything under it;
 *   - a file standing on a shelf by itself: that file, with its other formats (report.md and
 *     report.html).
 *
 * All functions are pure. Exports: `groupOutcomes`, `outcomeKey`, `outputNames`, `dayKey`, `fileBadge`,
 * `friendlyTitle`, `baseName`, types `Outcome`, `OutcomeKind`.
 */
import type { Product } from '../../services/radar';

export type OutcomeKind = 'document' | 'deck' | 'mockup' | 'screenshot';
export const OUTCOME_KINDS: OutcomeKind[] = ['document', 'deck', 'mockup', 'screenshot'];

export interface Outcome {
  key: string;
  kind: OutcomeKind;
  /** the run that made it, when a Swarm Out run did */
  run: string | null;
  /** the Brain it belongs to; null: none (the shared Knowledge folders) */
  brain: string | null;
  title: string;
  /** newest first */
  files: Product[];
  /** the file a click opens */
  main: Product;
  /** when its newest file changed (ISO) */
  at: string;
}

const RUN = /so_[0-9a-f]{12}/;
const norm = (p: string) => p.replace(/\\/g, '/').replace(/^\/+/, '');

export function baseName(path: string): string {
  return path.slice(path.lastIndexOf('/') + 1);
}

/** The folders of a Brain that hold one output beside the other (the backend's product
 *  folders, product_registry.derive_role). */
const BRAIN_SHELVES = new Set(['deliverables', 'assets', 'Designs', 'Reports']);

/** How many leading folders of a path are the shelf its outcomes stand on. */
function shelfDepth(dirs: string[]): number {
  if (dirs[0] === 'Knowledge') return 2;
  if (dirs[0] === 'Projects') return BRAIN_SHELVES.has(dirs[2]) ? 3 : 2;
  return 1;
}

export function outcomeKey(path: string): string {
  const p = norm(path);
  const run = p.match(RUN)?.[0];
  if (run) return run;
  const parts = p.split('/');
  const dirs = parts.slice(0, -1);
  const shelf = shelfDepth(dirs);
  if (dirs.length > shelf) return dirs.slice(0, shelf + 1).join('/');
  // on the shelf itself: the file, whatever its format
  return [...dirs, parts[parts.length - 1].replace(/\.[^.]+$/, '')].join('/');
}

/** What to look for in the chats to find the one that made an outcome, the surest first: its
 *  run, else its path, else its bare name when that says enough to be only this one (dated,
 *  or of three words and more; `report` or `index` would find any chat). */
export function outputNames(o: Outcome): string[] {
  if (o.run) return [o.run];
  const path = norm(o.files.length === 1 ? o.main.path : o.key);
  const name = baseName(path).replace(/\.[^.]+$/, '');
  return /\d{4}-\d{2}-\d{2}/.test(name) || name.split(/[-_ ]+/).length >= 3 ? [path, name] : [path];
}

/** A readable title from a file or folder name: no date in front, no extension, words apart. */
export function friendlyTitle(name: string): string {
  const base = baseName(name.replace(/\/+$/, ''));
  const words = base.replace(/^\d{4}-\d{2}-\d{2}[-_ ]?/, '').replace(/\.[^.]+$/, '')
    .replace(/[-_]+/g, ' ').replace(/\s+/g, ' ').trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : base;
}

const ext = (path: string) => (path.match(/\.([A-Za-z0-9]+)$/)?.[1] ?? '').toLowerCase();
const IMAGE = new Set(['png', 'jpg', 'jpeg', 'gif', 'svg', 'webp', 'avif']);
const DECK = new Set(['pptx', 'ppt', 'key']);
const PAGE = new Set(['html', 'htm']);

/** The short type mark of a file and its colour (theme tokens). */
export function fileBadge(path: string): { badge: string; color: string } {
  const e = ext(path);
  if (DECK.has(e)) return { badge: 'DECK', color: 'var(--color-status-warning)' };
  if (IMAGE.has(e)) return { badge: 'IMG', color: 'var(--color-icon-image)' };
  if (PAGE.has(e)) return { badge: 'HTML', color: 'var(--color-status-success)' };
  if (e === 'md' || e === 'markdown') return { badge: 'MD', color: 'var(--color-icon-markdown)' };
  if (e === 'pdf') return { badge: 'PDF', color: 'var(--color-status-error)' };
  return { badge: e ? e.slice(0, 4).toUpperCase() : 'FILE', color: 'var(--color-text-muted)' };
}

function kindOf(key: string, files: Product[]): OutcomeKind {
  const exts = files.map((f) => ext(f.path));
  if (exts.some((e) => DECK.has(e)) || /(^|[-_/ ])(deck|slides)([-_/ .]|$)/i.test(key)) return 'deck';
  if (exts.every((e) => IMAGE.has(e))) return 'screenshot';
  if (exts.some((e) => PAGE.has(e)) && files.some((f) => /mock|prototype|wireframe|\/Designs\/|\/deliverables\//i.test(norm(f.path)))) return 'mockup';
  return 'document';
}

/** The file a click opens: the page or report the others belong to, else the newest one. */
function mainOf(files: Product[]): Product {
  const rank = (f: Product): number => {
    const name = baseName(f.path).toLowerCase();
    const e = ext(name);
    if (/^index\.html?$/.test(name)) return 0;
    if (/^(report|readme)\.(md|html?)$/.test(name)) return 1;
    if (DECK.has(e)) return 2;
    if (PAGE.has(e)) return 3;
    if (e === 'pdf') return 4;
    if (e === 'md' || e === 'markdown') return 5;
    return IMAGE.has(e) ? 7 : 6;
  };
  return files.reduce((best, f) => (rank(f) < rank(best) ? f : best), files[0]);
}

const newest = (a: Product, b: Product) => (Date.parse(b.lastTouched) || 0) - (Date.parse(a.lastTouched) || 0);

/** The outcomes of `files`, newest first. `runTitle` names a Swarm Out run by its id. */
export function groupOutcomes(files: Product[], runTitle: (id: string) => string | undefined = () => undefined): Outcome[] {
  const groups = new Map<string, Product[]>();
  for (const f of files) {
    const k = outcomeKey(f.path);
    const g = groups.get(k);
    if (g) g.push(f); else groups.set(k, [f]);
  }
  return [...groups].map(([key, list]): Outcome => {
    const sorted = [...list].sort(newest);
    const main = mainOf(sorted);
    const run = RUN.test(key) ? key : null;
    return {
      key, run, files: sorted, main,
      kind: kindOf(key, sorted),
      brain: norm(main.path).match(/^Projects\/([^/]+)\//)?.[1] ?? null,
      // the run's name, else what its page or report calls itself, else the file or folder name
      title: (run && runTitle(run)) || main.title || friendlyTitle(run ? main.path : key),
      at: sorted[0].lastTouched,
    };
  }).sort((a, b) => newest(a.files[0], b.files[0]));
}

/** The local day of an ISO time as YYYY-MM-DD; '' when it cannot be read. */
export function dayKey(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}
