/**
 * botPlugin — what a Bot plugin fills in for the Bots page, and who has one.
 *
 * The shared page knows no plugin by name. Which plugin draws a Bot is the backend's to say
 * (`RosterRow.plugin`, a name in ./plugins); what is added for what a Bot reads (settings, a
 * refresh, lines in its runs) is asked of every plugin, so a Bot that reads two things gets both.
 * What is optional is left out by a Bot that has no use for it: the page then shows what every
 * Bot has.
 *
 * The parts a person opens are lazy (the type says so): their code is loaded when they are
 * opened. The small ones drawn into another page (`ComponentType`) are not. A plugin that throws
 * costs only itself: its parts stand in ./PluginPart, what it is asked goes through `said`.
 *
 * It is no boundary of safety: a plugin is SwarmAI's own code (designs 2026-12-30-bots-as-plugins,
 * 2026-12-30-all-bots-as-plugins).
 *
 * @exports type BotPlugin, type BotRow, type HomeLine, plugins, pluginOf, sourceLook, readAheadOf, nameOf, lineOf, shownOf, addsTo, refreshesOf, weekOf
 */
import type { ComponentType, LazyExoticComponent } from 'react';
import type { BotDetail, DraftView, RosterRow, WeeklyReport, WorkRow } from '../../services/bots';
import type { ItemOut, LaneName } from '../../services/inbox';
import type { T } from '../layout/botsText';
import type { ChannelLook } from '../inbox/parts';
import type { AheadQuery, overlayQuery } from '../layout/overlayQueries';
import type { BotRow } from './roster';
export type { BotRow };
import type { WaitKind } from './waits';
import * as list from './plugins';

type Part<P> = LazyExoticComponent<ComponentType<P>>;
/** What a Bot has that can wait, on the overview; no `text`: nothing. */
export interface HomeLine { text: string; sub: string }

/** What Accept would accept now. */
type Current = NonNullable<BotDetail['current']>;
type Run = (fn: () => Promise<unknown>) => Promise<void>;

export interface BotPlugin {
  /** the Bots that are always its own (the backend's ids); none: it is for Bots the person makes */
  ids: readonly string[];
  icon: string;
  /** absent: by the Bot's id, so two of one plugin are told apart */
  hue?: number;
  /** absent: the name the Bot was given */
  name?: (id: string, t: T) => string;
  /** the second line of its row, '' for nothing to say; absent: what waits there */
  line?: (row: RosterRow, t: T) => string;
  /** its Bot stands in the list first, and its page opens before the list is read */
  early?: boolean;

  /** `bot`: a Bot of the person's once it is read; absent for one that has no definition.
   *  `channel`: what a link asked for of it (the link's `channel`), as it was typed there */
  Page: Part<{ id: string; bot?: BotDetail; channel?: string }>;
  /** nothing of the page can be shown before `bot` is read */
  needsBot?: boolean;
  /** the whole settings page is its own; absent: the one every Bot has, with what is below */
  Settings?: Part<{ id: string }>;
  /** its Bot (`ids`) owns channels: its settings list them, with one to add */
  channels?: {
    /** what they sent in the person's name has a page behind the gear */
    sends?: boolean;
    /** a channel can also be added by hand (a token, a mail server) */
    byHand?: boolean;
    /** in place of "add a channel": its channels come with it, and can be read more or less often */
    Instead?: Part<object>;
  };
  /** how each message source it brings looks where the channels are listed, by its kind (the
   *  `SOURCES` of its manifest) */
  sources?: Readonly<Record<string, ChannelLook>>;
  /** what is read ahead, with the code of the Bots page: the lists its part of the page opens on */
  ahead?: () => readonly AheadQuery[];
  /** where an item of its Bot's lists is on its page: a link from elsewhere finds it so */
  items?: {
    lanes: readonly LaneName[];
    read: (lane: LaneName) => ReturnType<typeof overlayQuery.inboxItems>;
    /** its zone and row, and the quiet group it is folded in */
    where: (lane: LaneName, item: ItemOut, all: ItemOut[]) => { zone: string; id: string; rest?: [string, string] };
  };

  /** what can wait for the person because of it (./waits), in the order it is said */
  waits?: readonly WaitKind[];
  /** its sections stand before what a Bot asks about itself */
  waitsFirst?: boolean;
  /** the sections of its kinds on the overview, for one Bot that has any */
  Waiting?: ComponentType<{ row: BotRow }>;
  /** a hook: it may read what the line needs */
  useHome?: (row: RosterRow) => HomeLine;

  /** what a Bot of the person's gets in the settings every Bot has, whatever page draws it */
  adds?: {
    to: (bot: BotDetail) => boolean;
    /** one more decision among the others (./SettingRow) */
    Row?: ComponentType<{ bot: BotDetail; busy: boolean; run: Run }>;
    /** a part of its own under them */
    Group?: Part<{ id: string }>;
  };
  /** the refresh in the page's bar; `reads`: what is read again after it */
  refresh?: { of: (id: string, bot: BotDetail | undefined) => boolean; run: (id: string) => Promise<unknown>; reads: 'bots' | 'messages' };
  /** what else the person accepts with the SOP, wherever they do: what says which text they were
   *  shown (sent with it, refused by the backend when it is another one), and the text itself, nothing for a Bot it
   *  has no part in */
  accepts?: { shown: (of: DraftView | Current) => Record<string, string>; Text: ComponentType<{ current: Current }> };
  /** a draft's enable form: what it adds, nothing for a draft it has no part in */
  Draft?: ComponentType<{ view: DraftView }>;
  /** the rows its own work leaves in a wake (`WorkRow`) */
  runs?: {
    mine: (row: WorkRow) => boolean;
    words: (count: number, t: T) => string;
    Rows: ComponentType<{ wake: string; rows: WorkRow[] }>;
    /** over all of them, nothing for a Bot it has no part in */
    Head?: ComponentType<{ bot: BotDetail }>;
  };
  /** what its work came to this week, in the report's sentence */
  week?: (report: WeeklyReport, t: T) => string[];

  /** its card on the "add" page; `onAdded` opens the Bot */
  AddCard?: Part<{ onAdded: (id: string) => void }>;
  /** what a Bot reads from, set up on the "add" page after the channels */
  AddSource?: Part<object>;
  /** what "Get back" calls its folders: workspace path to text key */
  storeNames?: Readonly<Record<string, string>>;
}

/** Every plugin. A function: a plugin's files read shared ones that read this list, so while the
 *  app's files load it may not be whole yet, and nothing is made of it then
 *  (src/__tests__/botPlugins.test.ts). */
export const plugins = (): readonly BotPlugin[] => Object.values(list);
/** The plugin that draws this Bot; none: the page every Bot has. */
export const pluginOf = (row: { plugin?: string } | undefined): BotPlugin | undefined => (Object.entries(list) as [string, BotPlugin][]).find(([name]) => name === row?.plugin)?.[1];
export const sourceLook = (kind: string): ChannelLook | undefined => plugins().find((p) => p.sources?.[kind])?.sources?.[kind];
export const readAheadOf = (): AheadQuery[] => plugins().flatMap((p) => said(() => p.ahead?.() ?? [], []));

/** The lists are drawn with these answers: one that throws is left out, not the list. */
function said<A>(of: () => A, otherwise: A): A {
  try {
    return of();
  } catch (e) {
    console.error('a Bot plugin could not answer', e);
    return otherwise;
  }
}
export const nameOf = (p: BotPlugin | undefined, r: Pick<RosterRow, 'id' | 'name'>, t: T): string => said(() => p?.name?.(r.id, t), undefined) ?? r.name ?? r.id;
export const lineOf = (p: BotPlugin, row: RosterRow, t: T): string => said(() => p.line?.(row, t) ?? '', '');
/** What every plugin sends with an acceptance of what the person was shown. One that cannot say it
 *  stops the acceptance: without its word the backend would take what was accepted before. */
export const shownOf = (of: DraftView | Current): Record<string, string> => Object.assign({}, ...plugins().map((p) => p.accepts?.shown(of)));
/** The plugins that add something to this Bot's settings. */
export const addsTo = (bot: BotDetail): BotPlugin[] => plugins().filter((p) => said(() => !!p.adds?.to(bot), false));
export const weekOf = (p: BotPlugin, report: WeeklyReport, t: T): string[] => said(() => p.week?.(report, t) ?? [], []);
export const refreshesOf = (id: string, bot: BotDetail | undefined) => plugins().flatMap((p) => (said(() => !!p.refresh?.of(id, bot), false) && p.refresh ? [p.refresh] : []));
