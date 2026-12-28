/**
 * overlayChunks — the code of each overlay's content, loaded on demand (design
 * docs/design/left-nav-overlay-single-source.md S4).
 *
 * Every overlay's content is its own chunk: the app's first bundle no longer carries
 * them. `OVERLAY_CHUNK[id]()` is the one dynamic import per overlay — overlaySurfaces
 * builds its `lazy()` components from it, and the nav calls it on hover/focus
 * (prefetchNav) so the chunk is in the browser's module cache before the click.
 * A dynamic import resolves once and is cached, so calling it again is free.
 *
 * Key exports: `OVERLAY_CHUNK`, `loadOverlayChunk(id)`.
 */
import type { OverlayId } from './overlayIds';

export const OVERLAY_CHUNK = {
  history: () => import('../places/chats/ChatsPage'),
  artifacts: () => import('../places/outputs/OutputsPage'),
  'needs-you': () => import('../places/needs/NeedsPage'),
  // the Brain page's five ids
  'brain-hub': () => import('../places/brain/BrainPage'),
  context: () => import('../places/brain/BrainPage'),
  library: () => import('../places/brain/BrainPage'),
  learning: () => import('../places/brain/BrainPage'),
  health: () => import('../places/brain/BrainPage'),
  'new-brain': () => import('./NewBrainOverlay'),
  bots: () => import('../bots/BotsContent'),
  todo: () => import('../places/needs/NeedsPage'),
  // a view of Swarm Out (overlayIds.ROUTED_IDS): its evaluation, opened from the last 7 days
  pipeline: () => import('./PipelineEval'),
  pollinate: () => import('../places/outputs/OutputsPage'),
  swarmws: () => import('../places/outputs/OutputsPage'),
  jobs: () => import('../bots/BotsContent'),
  capabilities: () => import('./CapabilitiesOverlay'),
  usage: () => import('./UsageOverlay'),
  eval: () => import('../../pages/eval/EvalOverlay'),
  settings: () => import('../../pages/SettingsPage'),
} satisfies Partial<Record<OverlayId, () => Promise<unknown>>>;

/** Start loading an overlay's code (no-op when loaded). Never throws. */
export function loadOverlayChunk(id: OverlayId): void {
  const load = (OVERLAY_CHUNK as Partial<Record<OverlayId, () => Promise<unknown>>>)[id];
  void load?.().catch(() => { /* the lazy() render reports it */ });
}
