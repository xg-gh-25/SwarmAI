/**
 * navTable — the places of the app and the surfaces inside them: the single definition
 * the left nav, the bar of an open page and the light strand (SwarmFlow) all read.
 *
 * A PLACE is one entry of the left nav, named by the question it answers (what waits on
 * me, what was made, what Swarm knows, …). A SURFACE is one OverlayId: one page with its
 * own content. A place holds one surface or several, shown as the tabs of its header, so
 * a new surface becomes a tab of a place and the nav does not grow. Every surface keeps
 * its own id: a deep link, the agent's `ui_action` and a chat link open the surface, and
 * the place around it follows.
 *
 * Key exports:
 * - `PLACES`           Record<PlaceId, Place>: label, colour, tabs, in nav order
 * - `SURFACES`         Record<OverlayId, Surface>: each id's place and title (compile-time
 *                      complete: an id without a row does not build)
 * - `placeOf(id)`      the place a surface belongs to (null for an unknown id)
 *
 * Swarm Out is a place with no overlay: it is a chat tab (pages/chat/swarmOut). The one
 * surface it took from the overlays, `pipeline`, is opened there (OverlayContext routes it).
 *
 * Which ids the AGENT may open is NOT here: it stays the explicit ALL_SHOW_EVENTS literal
 * (useExclusiveOverlay.ts), the security allowlist the backend's ui_action mirrors.
 */
import type { OverlayId } from './overlayIds';

export type PlaceId = 'needs-you' | 'chats' | 'outputs' | 'swarm-out' | 'bots' | 'brain' | 'settings';

export interface Place {
  /** Its colour (theme variables, index.css): the nav key and the bar of its page. */
  tint: string;
  /** Its Material Symbol in the bar. */
  glyph: string;
  /** i18n key of the nav label, which is also the header's title. */
  labelKey: string;
  /** The surface a click on the nav entry opens; none for Swarm Out (a chat tab). */
  home?: OverlayId;
  /** The surfaces its header offers as tabs, in order. Absent: one surface, no tabs. */
  tabs?: OverlayId[];
  /** Its pages are a grouped list on the left (settingsPages) instead of tabs. */
  rail?: true;
  /** A file opened on its pages is shown beside them (places/PageCanvas). */
  files?: true;
}

export const PLACES: Record<PlaceId, Place> = {
  'needs-you': { tint: 'var(--color-waits)', glyph: 'notifications', labelKey: 'ui.navTable.needYou', home: 'needs-you', tabs: ['needs-you', 'todo'], files: true },
  chats: { tint: 'var(--color-zone-system)', glyph: 'history', labelKey: 'ui.navTable.history', home: 'history', files: true },
  outputs: { tint: 'var(--color-primary)', glyph: 'dashboard', labelKey: 'ui.navTable.outputs', home: 'artifacts', tabs: ['artifacts', 'pollinate', 'swarmws'], files: true },
  'swarm-out': { tint: 'var(--color-zone-work)', glyph: 'hive', labelKey: 'ui.navTable.swarmOut' },
  bots: { tint: 'var(--line-judge)', glyph: 'smart_toy', labelKey: 'ui.navTable.bots', home: 'bots' },
  brain: { tint: 'var(--color-zone-cognitive)', glyph: 'hub', labelKey: 'ui.navTable.brain', home: 'brain-hub', tabs: ['brain-hub', 'context', 'library', 'learning', 'health'], files: true },
  settings: { tint: 'var(--color-zone-system)', glyph: 'settings', labelKey: 'ui.navTable.settings', home: 'settings', rail: true },
};

export interface Surface {
  place: PlaceId;
  /** i18n key of its own name: its tab in the place's header, and the panel's label. */
  labelKey: string;
  /** The surface this one is opened from: the header shows the way back to it instead of
   *  the place's tabs (New Brain → All Brains). */
  parent?: OverlayId;
  /** Choosing its tab while it is shown brings it to its own first page: the header fires
   *  its `swarm:show-<id>` event with no target, which the surface reads as "go home"
   *  (Brain Hub → its gallery). Only for ids in ALL_SHOW_EVENTS. */
  tabGoesHome?: true;
}

export const SURFACES: Record<OverlayId, Surface> = {
  'needs-you': { place: 'needs-you', labelKey: 'ui.navTable.decisions' },
  todo: { place: 'needs-you', labelKey: 'ui.navTable.todo' },
  history: { place: 'chats', labelKey: 'ui.navTable.history' },
  artifacts: { place: 'outputs', labelKey: 'ui.navTable.artifacts' },
  pollinate: { place: 'outputs', labelKey: 'ui.navTable.pollinate' },
  swarmws: { place: 'outputs', labelKey: 'ui.navTable.workspace' },
  pipeline: { place: 'swarm-out', labelKey: 'ui.navTable.pipeline' },
  bots: { place: 'bots', labelKey: 'ui.navTable.bots' },
  jobs: { place: 'bots', labelKey: 'ui.navTable.jobsRuns' },
  'brain-hub': { place: 'brain', labelKey: 'ui.navTable.brainHub', tabGoesHome: true },
  'new-brain': { place: 'brain', labelKey: 'ui.navTable.newBrain', parent: 'brain-hub' },
  context: { place: 'brain', labelKey: 'ui.navTable.memory' },
  library: { place: 'brain', labelKey: 'ui.navTable.library' },
  learning: { place: 'brain', labelKey: 'ui.navTable.learning' },
  health: { place: 'brain', labelKey: 'ui.navTable.health' },
  settings: { place: 'settings', labelKey: 'ui.navTable.settings' },
  capabilities: { place: 'settings', labelKey: 'ui.navTable.capabilities' },
  eval: { place: 'settings', labelKey: 'ui.navTable.osEval' },
  usage: { place: 'settings', labelKey: 'ui.navTable.usage' },
};

const own = <T extends object>(o: T, k: string): boolean => Object.prototype.hasOwnProperty.call(o, k);

/** The surface's row, or undefined for an id that is not one. */
export function surfaceOf(id: string | null | undefined): Surface | undefined {
  return id != null && own(SURFACES, id) ? SURFACES[id as OverlayId] : undefined;
}

/** The place `id` is shown in, or null. */
export function placeOf(id: string | null | undefined): PlaceId | null {
  return surfaceOf(id)?.place ?? null;
}
