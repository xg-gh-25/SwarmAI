/**
 * mainPlaceStore — what the main area (below any open page) is showing, for the parts of
 * the shell that live outside ChatPage: the left nav and the light strand (SwarmFlow).
 *
 * ChatPage owns the tabs and publishes here on change; the shell only reads. One small
 * object with a stable identity while nothing changed, so a streaming chat re-renders
 * nothing outside itself.
 *
 * The way back is events, handled by ChatPage:
 * - `GO_CHATS_EVENT`      show the person's own chats (from Swarm Out: the chat they left)
 * - `GO_SWARM_OUT_EVENT`  show Swarm Out; `detail.view` opens one of its views
 *
 * @exports MainPlace, publishMainPlace, useMainPlace, goChats, goSwarmOut, and the events
 */
import { useSyncExternalStore } from 'react';

export interface MainPlace {
  /** a chat of the person's own, or Swarm Out (its tab, or a Hive session opened from it) */
  at: 'chats' | 'swarm-out';
  /** one of the person's chats has a turn running */
  working: boolean;
  /** Swarm Out's own conversation waits on the person */
  swarmOutWaits: boolean;
  /** changes when the tab strip changed (tabs, their marks, the current one): the strand
   *  is measured again */
  strip: string;
}

export const GO_CHATS_EVENT = 'swarm:go-chats';
export const GO_SWARM_OUT_EVENT = 'swarm:go-swarm-out';

/** The views of the Swarm Out dashboard. */
export type SwarmOutView = 'run' | 'history' | 'pipelines' | 'settings';

let current: MainPlace = { at: 'chats', working: false, swarmOutWaits: false, strip: '' };
const listeners = new Set<() => void>();

export function publishMainPlace(next: MainPlace): void {
  if (next.at === current.at && next.working === current.working
    && next.swarmOutWaits === current.swarmOutWaits && next.strip === current.strip) return;
  current = next;
  listeners.forEach((l) => l());
}

const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
const snapshot = () => current;

export function useMainPlace(): MainPlace {
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}

export function goChats(): void {
  window.dispatchEvent(new CustomEvent(GO_CHATS_EVENT));
}

export function goSwarmOut(view?: SwarmOutView): void {
  window.dispatchEvent(new CustomEvent(GO_SWARM_OUT_EVENT, view ? { detail: { view } } : undefined));
}
