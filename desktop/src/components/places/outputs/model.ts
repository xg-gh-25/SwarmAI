/**
 * model — what the Outputs page lists: the outcomes of layout/outcomes.ts with Pollinate's
 * works among them, counted, narrowed and searched. Pure functions.
 *
 * A Pollinate work is an outcome of the kind "decks and videos". It takes the files under its
 * folder with it, so a deck is one card: the work's title, picture, version and stage. Most of
 * what a work renders (`out/`) is not in the list of products, so what it opens is what the
 * work names as its main output.
 *
 * @exports Made, Kind, KINDS, madeOf, countMade, inWindow, partsOf, find, starOf, pictureOf,
 * placeOf, outcomeOf, WINDOW_DAYS
 */
import type { PollinateWork } from '../../../services/pollinate';
import type { Product } from '../../../services/radar';
import { baseName, dayKey, fileMatches, fileRank, fileTitle, groupOutcomes, isImage, isPage, isVideo, type Outcome, type OutcomeKind } from '../../layout/outcomes';

export type Kind = 'all' | OutcomeKind | 'starred';
export const KINDS: Kind[] = ['all', 'document', 'deck', 'mockup', 'screenshot', 'starred'];

export interface Made extends Outcome {
  work?: PollinateWork;
  /** the file a click opens; null: nothing of it can be shown (yet) */
  opens: string | null;
}

const DAY_MS = 86_400_000;
/** What is listed at once; older outcomes wait behind one line. */
export const WINDOW_DAYS = 14;
const time = (iso: string) => Date.parse(iso) || 0;

/** The registered work a file is in, by the nearest folder above it. */
function workAbove(path: string, byDir: ReadonlyMap<string, PollinateWork>): PollinateWork | undefined {
  for (let at = path.lastIndexOf('/'); at > 0; at = path.lastIndexOf('/', at - 1)) {
    const w = byDir.get(path.slice(0, at));
    if (w) return w;
  }
  return undefined;
}

function ofWork(w: PollinateWork, files: Product[]): Made {
  const own = [...files].sort((a, b) => time(b.lastTouched) - time(a.lastTouched));
  const newest = own[0]?.lastTouched ?? '';
  const at = time(w.updated ?? '') >= time(newest) ? w.updated ?? newest : newest;
  const best = own.reduce<Product | undefined>((a, b) => (!a || fileRank(b.path) < fileRank(a.path) ? b : a), undefined);
  // nothing outside the workspace can be opened beside a page
  const opens = w.inWorkspace ? w.mainOutput ?? best?.path ?? null : null;
  const main = own.find((f) => f.path === opens)
    ?? { path: opens ?? w.path, role: 'Deliverables', kind: 'content', gitignored: false, firstProduced: at, lastTouched: at };
  return {
    key: `work:${w.path}`, kind: 'deck', run: null, brain: w.brain === 'General' ? null : w.brain, title: w.title,
    files: !opens || own.includes(main) ? own : [main, ...own], main, at, work: w, opens,
  };
}

/** Every outcome, newest first. `rows`: the product list, of any role; only deliverables are
 *  outcomes. `runTitle` names a Swarm Out run by its id. */
export function madeOf(rows: Product[], works: PollinateWork[], runTitle: (id: string) => string | undefined): Made[] {
  const byDir = new Map(works.filter((w) => w.inWorkspace).map((w) => [w.path, w]));
  const inWork = new Map<string, Product[]>();
  const rest: Product[] = [];
  for (const f of rows) {
    if (f.role !== 'Deliverables') continue;
    const w = byDir.size ? workAbove(f.path, byDir) : undefined;
    if (!w) rest.push(f);
    else inWork.set(w.path, [...(inWork.get(w.path) ?? []), f]);
  }
  return [
    ...groupOutcomes(rest, runTitle).map((o): Made => ({ ...o, opens: o.main.path })),
    ...works.map((w) => ofWork(w, inWork.get(w.path) ?? [])),
  ].sort((a, b) => time(b.at) - time(a.at));
}

export const inWindow = (o: Made, now: number, days = WINDOW_DAYS) => now - time(o.at) < days * DAY_MS;

/** The page's first line: how many were made today, else in seven days, else in all. A work
 *  still being made is counted by itself. */
export function countMade(list: Made[], now: number): { when: 'today' | 'week' | 'all'; n: number; recent: number; total: number; making: number } {
  const done = list.filter((o) => !o.work?.inProgress);
  const rest = { recent: done.filter((o) => inWindow(o, now)).length, total: done.length, making: list.length - done.length };
  const day = dayKey(new Date(now).toISOString());
  const today = done.filter((o) => dayKey(o.at) === day).length;
  if (today) return { when: 'today', n: today, ...rest };
  const week = done.filter((o) => inWindow(o, now, 7)).length;
  return week ? { when: 'week', n: week, ...rest } : { when: 'all', n: done.length, ...rest };
}

/** Files are named by where they are under what they have in common, when a name is not enough. */
function labels(paths: string[]): (path: string) => string {
  const seen = new Map<string, number>();
  for (const p of paths) seen.set(baseName(p), (seen.get(baseName(p)) ?? 0) + 1);
  const dirs = paths.map((p) => p.split('/').slice(0, -1));
  let same = 0;
  while (dirs.length > 1 && dirs[0][same] !== undefined && dirs.every((d) => d[same] === dirs[0][same])) same += 1;
  return (p) => ((seen.get(baseName(p)) ?? 0) > 1 ? p.split('/').slice(same).join('/') : baseName(p));
}

/** Up to this many files are listed the newest first; more are read by name. */
const BY_TIME = 12;

/** The files of one outcome as the header beside the page lists them: what it is about first.
 *  `shown`: a file of it that is not in its list (a page of a deck), listed too while open. */
export function partsOf(o: Made, shown?: string): Array<{ path: string; label: string }> {
  const lead = o.opens ? [o.opens] : [];
  const others = o.files.map((f) => f.path).filter((p) => p !== o.opens);
  const few = others.length < BY_TIME;
  const main = few ? [] : others.filter((p) => fileRank(p) < 7).sort((a, b) => fileRank(a) - fileRank(b) || a.localeCompare(b));
  const rest = few ? others : others.filter((p) => fileRank(p) >= 7).sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  const paths = [...lead, ...main, ...rest];
  if (shown && !paths.includes(shown)) paths.push(shown);
  const label = labels(paths);
  return paths.map((path) => ({ path, label: label(path) }));
}

/** Whether an outcome is starred, and the file its star is kept on: a star belongs to a file
 *  of the product list, which a work's own output is often not in. */
export function starOf(o: Made, listed: ReadonlySet<string>): { on: boolean; file: Product | null } {
  const set = o.files.find((f) => f.starred);
  return { on: !!set, file: set ?? (listed.has(o.main.path) ? o.main : o.files.find((f) => listed.has(f.path)) ?? null) };
}

/** What can be asked for a picture: the file a click opens, else a picture among its files. */
export function pictureOf(o: Made): string | null {
  const can = (p: string) => isImage(p) || isPage(p) || isVideo(p);
  if (o.opens && can(o.opens)) return o.opens;
  return o.files.find((f) => isImage(f.path))?.path ?? null;
}

/** Where an outcome is in the workspace: the folder of a work, the file, or the files' folder. */
export const placeOf = (o: Made) => o.work?.path ?? (o.files.length === 1 ? o.main.path : o.key);

/** The outcome that has this file: listed among its own, else rendered by its work. A work can
 *  be in the folder of another one: the nearest has it. */
function ownerOf(path: string, made: Made[]): Made | undefined {
  return made.find((o) => o.opens === path || o.files.some((f) => f.path === path))
    ?? made.reduce<Made | undefined>((best, o) => (o.work && path.startsWith(`${o.work.path}/`) && o.work.path.length > (best?.work?.path.length ?? 0) ? o : best), undefined);
}

/** The outcome a file belongs to, else the one it is by itself, under a key of its own (its
 *  folder can be a card's); undefined: not in the list. */
export function outcomeOf(path: string, made: Made[], rows: Product[]): Made | undefined {
  const o = ownerOf(path, made);
  const row = o ? undefined : rows.find((r) => r.path === path);
  return o ?? (row && { ...groupOutcomes([row])[0], key: `file:${path}`, title: fileTitle(row), opens: path });
}

/** Outcomes, and single files that are none of them by themselves, that hold the words
 *  and are starred when `starred`. Every file of the list is read, whatever its kind, role
 *  or age. */
export function find(rows: Product[], made: Made[], { words, starred }: { words: string; starred: boolean }): { cards: Made[]; files: Array<{ p: Product; name: string }> } {
  const w = words.trim().toLowerCase();
  const has = (...text: Array<string | null | undefined>) => !w || text.some((x) => x?.toLowerCase().includes(w));
  const cards = made.filter((o) => (!starred || o.files.some((f) => f.starred)) && has(o.title, placeOf(o), o.brain, o.work?.style));
  // what a card already says is not said again: the one file it is, the file its star is on.
  // The other files of a card shown are listed for what they are called themselves
  const said = new Set(cards.flatMap((o) => (starred ? [o.files.find((f) => f.starred)!.path] : o.files.length === 1 ? [o.main.path] : [])));
  const inCard = new Set(cards.flatMap((o) => o.files.map((f) => f.path)));
  const files = rows.filter((p) => !said.has(p.path) && (!starred || p.starred)
    && (!w || fileMatches(inCard.has(p.path) ? { ...p, path: baseName(p.path) } : p, w)))
    .sort((a, b) => time(b.lastTouched) - time(a.lastTouched));
  return { cards, files: files.map((p) => ({ p, name: fileTitle(p) })) };
}
