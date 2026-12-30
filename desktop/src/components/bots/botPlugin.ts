/**
 * botPlugin — what the Bots page asks of a Bot that brings its own page, and who has one.
 *
 * The shared page knows no plugin by name: it asks `pluginOf(id)`, and everything it shows of
 * one comes from here. The parts a person opens are lazy (the type says so): their code is
 * loaded when they are opened. A plugin that throws costs only itself: its parts stand in
 * ./PluginPart, its words go through `lineOf` / `nameOf`.
 *
 * It is no boundary of safety: a plugin is SwarmAI's own code (design 2026-12-30-bots-as-plugins).
 *
 * @exports type BotPlugin, type HomeLine, PLUGINS, pluginOf, nameOf, lineOf
 */
import type { ComponentType, LazyExoticComponent } from 'react';
import type { RosterRow } from '../../services/bots';
import type { T } from '../layout/botsText';
import * as list from './plugins';

type Part<P> = LazyExoticComponent<ComponentType<P>>;
/** What a Bot has that can wait, on the overview; no `text`: nothing. */
export interface HomeLine { text: string; sub: string }

export interface BotPlugin {
  /** the Bots it brings (the backend's ids) */
  ids: readonly string[];
  icon: string;
  hue: number;
  name: (id: string, t: T) => string;
  /** the second line of its row; '' for nothing to say */
  line: (row: RosterRow, t: T) => string;
  Page: Part<{ id: string }>;
  Settings: Part<{ id: string }>;
  /** its card on the "add" page; `onAdded` opens the Bot */
  AddCard: Part<{ onAdded: (id: string) => void }>;
  /** a hook: it may read what the line needs */
  useHome: (row: RosterRow) => HomeLine;
  /** what "Get back" calls its folders: workspace path to text key */
  storeNames: Readonly<Record<string, string>>;
}

export const PLUGINS: readonly BotPlugin[] = Object.values(list);
export const pluginOf = (id: string): BotPlugin | undefined => PLUGINS.find((p) => p.ids.includes(id));

/** Every list of Bots is drawn with these words: one that throws is left out, not the list. */
function said(of: () => string, otherwise: string): string {
  try {
    return of();
  } catch (e) {
    console.error('a Bot plugin could not say its words', e);
    return otherwise;
  }
}
export const nameOf = (p: BotPlugin, id: string, t: T): string => said(() => p.name(id, t), id);
export const lineOf = (p: BotPlugin, row: RosterRow, t: T): string => said(() => p.line(row, t), '');
