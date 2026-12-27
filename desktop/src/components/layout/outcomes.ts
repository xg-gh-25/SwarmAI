/**
 * outcomes — the files Swarm made, grouped into what they are parts of (the Outputs page).
 *
 * One piece of work leaves many files (a report and its pictures, a deck and its renders, a
 * Hive run and its evidence). The person looks for the piece of work, so one card is one
 * OUTCOME. Which files belong together is read from where they were put, never guessed from
 * their names' meaning (`outcomeKey`):
 *   - a Swarm Out run's files, wherever they are: the run;
 *   - a folder standing on a shelf (`Knowledge/<kind>`, a Brain's `deliverables`, `assets`,
 *     `Designs` or `Reports`): everything under it;
 *   - a file standing on a shelf by itself: that file, with its other formats (report.md and
 *     report.html).
 *
 * It also holds what every list of Swarm's files shares (the Outputs page, the Canvas list and
 * its search), so a FILE has one name wherever files are listed (an outcome is a piece of work:
 * a folder of files is called by the folder): `fileTitle` (what a file is called), `nameFiles`
 * (the same for a list, with what tells two files of one name apart), `madeIn`, `fileMatches`,
 * `byNewest`, `dayName`.
 *
 * All functions are pure. Exports: those, `groupOutcomes`, `outcomeKey`, `outputNames`, `dayKey`,
 * `fileBadge`, `fileRank`, `isImage`, `isPage`, `isVideo`, `friendlyTitle`, `baseName`, types `Outcome`, `OutcomeKind`, `NamedFile`, `FileName`.
 */
import type { Product } from '../../services/radar';

/** `deck`: decks and videos */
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

/** A readable title from a file or folder name: no date in front, no extension, words apart.
 *  A folder is given with its closing slash: a dot in its name (`v1.2/`) is no extension. */
export function friendlyTitle(name: string): string {
  const base = baseName(name.replace(/\/+$/, ''));
  const words = base.replace(/^\d{4}-\d{2}-\d{2}[-_ ]?/, '').replace(name.endsWith('/') ? '' : /\.[^.]+$/, '')
    .replace(/[-_]+/g, ' ').replace(/\s+/g, ' ').trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : base;
}

/** What a file's name is made from: a product row, or a row of the Canvas list. */
export type NamedFile = Pick<Product, 'path' | 'title' | 'displayLabel'> & { role?: string };

/** What a file is called in every list: a pipeline report by its task, a document by its own
 *  title, anything else by its file name in words; a page called `index` by its folder, since
 *  its own name says nothing (a run's folder is an id and says no more). */
export function fileTitle(p: NamedFile): string {
  const parts = norm(p.path).split('/');
  const name = parts[parts.length - 1];
  if (p.role === 'Pipeline' && p.displayLabel && p.displayLabel !== name) return p.displayLabel;
  if (p.title) return p.title;
  const folder = parts[parts.length - 2];
  return friendlyTitle(/^index\.[^.]+$/i.test(name) && folder && !RUN.test(folder) ? `${folder}/` : name);
}

/** A file's name in a list. `apart` only when another file of the list has the same name: the
 *  nearest folders that tell it from the others, or its file name beside one in its own folder. */
export interface FileName { name: string; apart?: string }

export function nameFiles(files: NamedFile[]): FileName[] {
  const all = files.map((f) => {
    const dirs = norm(f.path).split('/');
    const base = dirs.pop() as string;
    return { name: fileTitle(f), dirs, dir: dirs.join('/'), base };
  });
  const same = new Map<string, typeof all>();
  for (const f of all) same.set(f.name.toLowerCase(), [...(same.get(f.name.toLowerCase()) ?? []), f]);
  return all.map((f) => {
    const group = same.get(f.name.toLowerCase())!;
    const elsewhere = group.filter((o) => o.dir !== f.dir);
    const beside = group.some((o) => o !== f && o.dir === f.dir);
    let folder = '';
    for (let n = 1; elsewhere.length > 0 && n <= f.dirs.length; n++) {
      folder = f.dirs.slice(-n).join('/');
      if (elsewhere.every((o) => o.dirs.slice(-n).join('/') !== folder)) break;
    }
    const apart = [folder, beside || (elsewhere.length > 0 && !folder) ? f.base : ''].filter(Boolean).join('/');
    return apart ? { name: f.name, apart } : { name: f.name };
  });
}

/** Where a file was made: its Brain (null: the shared Knowledge folders) and its Swarm Out run. */
export function madeIn(path: string): { brain: string | null; run: string | null } {
  return { brain: norm(path).match(/^Projects\/([^/]+)\//)?.[1] ?? null, run: path.match(RUN)?.[0] ?? null };
}

/** Whether a file answers a search (`needle` in lower case): its path, or any name it goes by. */
export function fileMatches(p: NamedFile, needle: string): boolean {
  return `${p.path} ${fileTitle(p)} ${friendlyTitle(p.path)} ${p.title ?? ''} ${p.displayLabel ?? ''}`.toLowerCase().includes(needle);
}

const ext = (path: string) => (path.match(/\.([A-Za-z0-9]+)$/)?.[1] ?? '').toLowerCase();
const IMAGE = new Set(['png', 'jpg', 'jpeg', 'gif', 'svg', 'webp', 'avif']);
const DECK = new Set(['pptx', 'ppt', 'key']);
const PAGE = new Set(['html', 'htm']);
const VIDEO = new Set(['mp4', 'mov', 'webm']);
export const isImage = (path: string) => IMAGE.has(ext(path));
export const isPage = (path: string) => PAGE.has(ext(path));
export const isVideo = (path: string) => VIDEO.has(ext(path));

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

function kindOf(key: string, files: Product[], main: Product): OutcomeKind {
  const exts = files.map((f) => ext(f.path));
  // led by a video: one beside a page or a report is a part of that
  if (isVideo(main.path)) return 'deck';
  if (exts.some((e) => DECK.has(e)) || /(^|[-_/ ])(deck|slides)([-_/ .]|$)/i.test(key)) return 'deck';
  if (exts.every((e) => IMAGE.has(e))) return 'screenshot';
  if (exts.some((e) => PAGE.has(e)) && files.some((f) => /mock|prototype|wireframe|\/Designs\/|\/deliverables\//i.test(norm(f.path)))) return 'mockup';
  return 'document';
}

/** How likely a file is the one its outcome is about: 0 first. From 7 on it is a part (a
 *  picture, data), never what the rest belongs to. */
export function fileRank(path: string): number {
  const name = baseName(path).toLowerCase();
  const e = ext(name);
  if (/^index\.html?$/.test(name)) return 0;
  if (/^(report|readme)\.(md|html?)$/.test(name)) return 1;
  if (DECK.has(e)) return 2;
  if (PAGE.has(e)) return 3;
  if (e === 'pdf') return 4;
  if (VIDEO.has(e)) return 5;
  if (e === 'md' || e === 'markdown') return 6;
  return IMAGE.has(e) ? 8 : 7;
}

/** The file a click opens: the page or report the others belong to, else the newest one. */
function mainOf(files: Product[]): Product {
  return files.reduce((best, f) => (fileRank(f.path) < fileRank(best.path) ? f : best), files[0]);
}

export const byNewest = (a: Product, b: Product) => (Date.parse(b.lastTouched) || 0) - (Date.parse(a.lastTouched) || 0);

/** The outcomes of `files`, newest first. `runTitle` names a Swarm Out run by its id. */
export function groupOutcomes(files: Product[], runTitle: (id: string) => string | undefined = () => undefined): Outcome[] {
  const groups = new Map<string, Product[]>();
  for (const f of files) {
    const k = outcomeKey(f.path);
    const g = groups.get(k);
    if (g) g.push(f); else groups.set(k, [f]);
  }
  return [...groups].map(([key, list]): Outcome => {
    const sorted = [...list].sort(byNewest);
    const main = mainOf(sorted);
    const run = RUN.test(key) ? key : null;
    return {
      key, run, files: sorted, main,
      kind: kindOf(key, sorted, main),
      brain: madeIn(main.path).brain,
      // the run's name, else what its page or report calls itself, else the folder it is; an
      // outcome that is no folder is its file, by the file's own name
      title: (run && runTitle(run)) || main.title
        || (norm(main.path).startsWith(`${key}/`) ? friendlyTitle(`${key}/`) : fileTitle(main)),
      at: sorted[0].lastTouched,
    };
  }).sort((a, b) => byNewest(a.files[0], b.files[0]));
}

/** The local day of an ISO time as YYYY-MM-DD; '' when it cannot be read. */
export function dayKey(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** A day (`dayKey`) in words: today, yesterday, then its date, with the year when it is another
 *  one; `weekday` for a heading. `t` is the app's translate function. */
export function dayName(key: string, nowMs: number, t: (k: string) => string, language: string, weekday = false): string {
  if (!key) return t('ui.Outputs.noDate');
  if (key === dayKey(new Date(nowMs).toISOString())) return t('ui.Outputs.today');
  if (key === dayKey(new Date(nowMs - 86_400_000).toISOString())) return t('ui.Outputs.yesterday');
  const d = new Date(`${key}T12:00:00`);
  return d.toLocaleDateString(language, { ...(weekday ? { weekday: 'long' } : {}), month: 'short', day: 'numeric',
    ...(d.getFullYear() === new Date(nowMs).getFullYear() ? {} : { year: 'numeric' }) });
}
