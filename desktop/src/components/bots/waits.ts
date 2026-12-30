/**
 * waits — the kinds of things that wait for the person on a Bot (`RosterRow.waits`), in words: the
 * two every Bot can have, and what a Bot plugin fills in for its own (`BotPlugin.waits`).
 *
 * @exports type WaitKind, type WaitForm, waitWords, ASKS, DRAFT, waitsOf
 */
import type { T } from '../layout/botsText';
import type { Hue } from '../look';

/** `short`: in the roster; `long`: a sentence of its own; `tally`: under its number; `sec`: over its section. */
export type WaitForm = 'short' | 'long' | 'tally' | 'sec';
export interface WaitKind {
  kind: string;
  text: (form: WaitForm, count: number, t: T) => string;
  /** how the overview shows it; absent: it is said in words only, in no number there */
  look?: { hue: Hue; icon: string };
}

const TEXT: Record<WaitForm, (kind: string, count: number, t: T) => string> = {
  short: (kind, count, t) => t(`ui.Bots.short_${kind}`, { count }),
  long: (kind, count, t) => t(`ui.Bots.long_${kind}`, { count }),
  tally: (kind, count, t) => t(`ui.Bots.tally_${kind}`, { count }),
  sec: (kind, _count, t) => t(`ui.Bots.sec_${kind}`),
};
/** The words of a kind whose texts stand in Bots.json. */
export const waitWords = (kind: string): WaitKind['text'] => (form, count, t) => TEXT[form](kind, count, t);

/** What a Bot asks about itself, whatever it is: a question, a new way to work, changed records. */
export const ASKS: WaitKind = { kind: 'asks', text: waitWords('asks'), look: { hue: 2, icon: 'help' } };
/** A Bot built and not enabled yet. */
export const DRAFT: WaitKind = { kind: 'draft', text: waitWords('draft'), look: { hue: 2, icon: 'smart_toy' } };

/** How many of a kind wait. */
export const waitsOf = (waits: Record<string, number> | undefined, of: WaitKind): number =>
  (of === ASKS ? ['escalation', 'proposal', 'records'] : [of.kind]).reduce((n, k) => n + (waits?.[k] ?? 0), 0);
