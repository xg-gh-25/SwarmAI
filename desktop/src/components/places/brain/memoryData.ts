/**
 * memoryData — what MemoryView reads and how it is arranged: the entries of the three files
 * every reply carries (GET /eval/brain-graph), in the three groups the page shows them in, and
 * the sizes of the files (GET /eval/context-health/lite). Pure; nothing is counted twice.
 *
 * @exports BrainEntry, EntryGraph, Source, SOURCES, FILE_OF, GROUPS, Group, groupOf, typeKey, withSource,
 *   entryTitle, shortTitle, matches, around, and for the files: TokenFileRow, TokenBlock, NorthStar,
 *   ContextLite, OWNERS_BAR, OWNERS_LIST, ownerHue, groupsOf, earlierOf, partlyInjected, k1,
 *   kRound, pctOf, baseName, contextFile, ArchiveList, ArchiveHit
 */
import type { Hue } from '../../look';
import type { PageFile } from '../pageFiles';

export type Source = 'memory' | 'evolution' | 'rules';
export const SOURCES: Source[] = ['evolution', 'memory', 'rules'];
export const FILE_OF: Record<Source, string> = { memory: 'MEMORY.md', evolution: 'EVOLUTION.md', rules: 'STEERING.md' };

/** One entry as served (backend core/brain_graph). */
export interface RawEntry {
  title: string; meta: string; type: string; date: string | null; text: string;
  /** what POST /ingestion/redact takes; null: it cannot be withdrawn from here */
  anchor: string | null;
  id?: string | null; label?: string;
}
export interface EntryGraph { nodes: Array<{ type: string; count: number }>; entries: RawEntry[]; total: number }
export interface BrainEntry extends RawEntry { source: Source; key: string }

/** The order the page reads in: what was corrected, what was concluded, what the person asks. */
export const GROUPS = ['corrections', 'judgments', 'rules'] as const;
export type Group = typeof GROUPS[number];

/** EVOLUTION holds corrections in several shapes; what is no correction there is a competence. */
export function groupOf(e: { source: Source; type: string }): Group {
  if (e.source === 'rules') return 'rules';
  return e.type === 'correction' || (e.source === 'evolution' && e.type !== 'competence') ? 'corrections' : 'judgments';
}

/** The i18n key of a type's name (`ui.MemoryView.type_…`). */
export const typeKey = (type: string) => type.replace(/-/g, '_');

/** An entry with an id and no title of its own is called by the id. */
export const entryTitle = (e: RawEntry) => e.label || (e.label === '' && e.id) || e.title;

/** A title without what a correction is noticed by ("…; signal: …", "…; the signal is …"): that
 *  part is for its opened row. */
export const shortTitle = (title: string) => title.replace(/\s*[;；]\s*(?:the\s+)?signal(?:\s+is\b|\s*[:：]).*$/is, '') || title;

/** The entries of a file, each with a key that stays its own when another one leaves. */
export function withSource(source: Source, g: EntryGraph | undefined): BrainEntry[] {
  const seen = new Map<string, number>();
  return (g?.entries ?? []).map((e) => {
    const own = e.anchor ?? `${source}:${e.id ?? ''}:${e.date ?? ''}:${e.title}`;
    const n = seen.get(own) ?? 0;
    seen.set(own, n + 1);
    return { ...e, source, key: n ? `${own}:${n}` : own };
  });
}

export function matches(e: BrainEntry, words: string): boolean {
  const w = words.trim().toLowerCase();
  return [entryTitle(e), e.title, e.id ?? '', e.text].some((s) => s.toLowerCase().includes(w));
}

/** The part of a text around the searched words, when the title does not show them. */
export function around(text: string, words: string): string {
  const flat = text.replace(/\*\*/g, '').replace(/\s+/g, ' ');
  const at = flat.toLowerCase().indexOf(words.trim().toLowerCase());
  if (at < 0) return '';
  const from = Math.max(0, at - 40), to = Math.min(flat.length, at + words.length + 80);
  return `${from ? '…' : ''}${flat.slice(from, to)}${to < flat.length ? '…' : ''}`;
}

// ── the files and their sizes ──
export interface TokenFileRow {
  name: string;
  /** what the file puts in the prompt */
  tokens: number;
  /** the whole file on disk */
  disk_tokens?: number;
  /** system | user | agent | auto | … */
  owner: string;
  priority: number;
  locked: boolean;
  health_counts?: { entries: number; duplicate: number } | null;
}
export interface TokenBlock { total_tokens: number; budget: number; over_budget: boolean; per_file: TokenFileRow[] }
export interface NorthStar {
  at: string;
  measures: { cdf?: { every_turn?: Record<string, [number, number]>; every_turn_days?: Record<string, number> } | null } & Record<string, unknown>;
}
export interface ContextLite { token_block?: TokenBlock | null; north_star?: NorthStar | null }
export interface ArchiveList { files: Array<{ name: string; period?: string; entry_count: number }>; total_files: number }
export interface ArchiveHit { title: string; snippet: string; source_file: string; shard: string }

export const OWNERS_BAR = ['system', 'user', 'agent', 'auto'];
/** what changes first */
export const OWNERS_LIST = ['agent', 'user', 'system', 'auto'];
// the person's and what Swarm learned as on the page above; generated: never a second grey
const OWNER_HUE: Record<string, Hue> = { system: 5, user: 2, agent: 3, auto: 0 };
export const ownerHue = (o: string): Hue => OWNER_HUE[o] ?? 1;

/** A size in K with one decimal: 15269 → "15.3K". */
export const k1 = (n: number) => `${(n / 1000).toFixed(1)}K`;
/** A headline size in whole K: 71896 → "72K". */
export const kRound = (n: number) => (n >= 10_000 ? `${Math.round(n / 1000)}K` : k1(n));
export const pctOf = (a: number, b: number) => (b > 0 ? Math.round((a / b) * 100) : 0);
export const baseName = (f: string) => f.replace(/\.md$/i, '');
/** Only partly put in the prompt (TIMELINE: its summaries): the file on disk is 10x. */
export const partlyInjected = (f: TokenFileRow) => typeof f.disk_tokens === 'number' && f.tokens > 0 && f.disk_tokens >= 10 * f.tokens;
export const contextFile = (name: string): PageFile => ({ path: `.context/${name}`, title: name });

export function groupsOf(rows: TokenFileRow[], order: string[]): Array<{ owner: string; files: TokenFileRow[]; total: number }> {
  const owners = [...order.filter((o) => rows.some((r) => r.owner === o)),
    ...[...new Set(rows.map((r) => r.owner))].filter((o) => !order.includes(o))];
  return owners.map((owner) => {
    const files = rows.filter((r) => r.owner === owner).sort((a, b) => b.tokens - a.tokens);
    return { owner, files, total: files.reduce((n, f) => n + f.tokens, 0) };
  });
}

/** A file's earlier size: the oldest day of the 8-day window it was measured in and how many
 *  days ago that was. Null when no earlier day is on record: no "N days ago" is better than a
 *  wrong one. */
export function earlierOf(ns: NorthStar | null | undefined, file: string): { tokens: number; days: number } | null {
  const name = baseName(file);
  const v = ns?.measures?.cdf?.every_turn?.[name];
  const days = ns?.measures?.cdf?.every_turn_days?.[name];
  return Array.isArray(v) && typeof v[1] === 'number' && typeof days === 'number' && days > 0 ? { tokens: v[1], days } : null;
}
