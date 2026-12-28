/**
 * mainPlaceStore — what the main area (below any open page) is showing, for the parts of
 * the shell that live outside ChatPage: the left nav, the light strand (SwarmFlow) and the
 * list of all chats.
 *
 * ChatPage owns the tabs and publishes here on change; the shell only reads. One small
 * object with a stable identity while nothing changed, so a streaming chat re-renders
 * nothing outside itself.
 *
 * The way back is events, handled by ChatPage:
 * - `GO_CHATS_EVENT`      show the person's own chats (from Swarm Out: the chat they left)
 * - `GO_SWARM_OUT_EVENT`  show Swarm Out as it was left, a run's page and its session with it;
 *                         `detail.view` opens one of its views in their place
 *
 * Beside it, whether Swarm Out's own conversation asks the person something itself
 * (`publishSwarmOutAsks`, pages/chat/useTaskStates): a run that waits is counted as a run.
 *
 * @exports MainPlace, publishMainPlace, useMainPlace, publishSwarmOutAsks, useSwarmOutAsks, ChatState, useChatStates, goChats, goSwarmOut, and the events
 */
import { useMemo, useSyncExternalStore } from 'react';

export interface MainPlace {
  /** a chat of the person's own, or Swarm Out (its tab, or a Hive session opened from it) */
  at: 'chats' | 'swarm-out';
  /** one of the person's chats has a turn running */
  working: boolean;
  /** Swarm Out's own conversation waits on the person, for a question of its own or for a run it
   *  sent (what only its own question is: `useSwarmOutAsks`) */
  swarmOutWaits: boolean;
  /** changes when the tab strip changed (tabs, their marks, the current one): the strand
   *  is measured again */
  strip: string;
  /** what the strip says of the chats that work or wait on the person: `<session id>=<kind>`,
   *  one per line (read with `useChatStates`) */
  states?: string;
}

/** What a chat does now, as its tab says it. */
export type ChatState = 'working' | 'waiting';

export const GO_CHATS_EVENT = 'swarm:go-chats';
export const GO_SWARM_OUT_EVENT = 'swarm:go-swarm-out';

/** The ways into Swarm Out: its two views, `run` and `settings`, and two into the first one:
 *  `history` with the last 7 days open, `pipelines` with "pipelines only" on. */
export type SwarmOutView = 'run' | 'history' | 'pipelines' | 'settings';

let current: MainPlace = { at: 'chats', working: false, swarmOutWaits: false, strip: '' };
const listeners = new Set<() => void>();

export function publishMainPlace(next: MainPlace): void {
  if (next.at === current.at && next.working === current.working
    && next.swarmOutWaits === current.swarmOutWaits && next.strip === current.strip && next.states === current.states) return;
  current = next;
  listeners.forEach((l) => l());
}

const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
const snapshot = () => current;

export function useMainPlace(): MainPlace {
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}

let asks = false;

export function publishSwarmOutAsks(next: boolean): void {
  if (next === asks) return;
  asks = next;
  listeners.forEach((l) => l());
}

export function useSwarmOutAsks(): boolean {
  return useSyncExternalStore(subscribe, () => asks, () => asks);
}

/** The chats that work or wait on the person, by session id; no other chat is in it. */
export function useChatStates(): Readonly<Record<string, ChatState>> {
  const { states } = useMainPlace();
  return useMemo(() => Object.fromEntries((states ?? '').split('\n').filter(Boolean).map((line) => {
    const at = line.lastIndexOf('=');
    return [line.slice(0, at), line.slice(at + 1) === 'running' ? 'working' : 'waiting'];
  })), [states]);
}

export function goChats(): void {
  window.dispatchEvent(new CustomEvent(GO_CHATS_EVENT));
}

export function goSwarmOut(view?: SwarmOutView): void {
  window.dispatchEvent(new CustomEvent(GO_SWARM_OUT_EVENT, view ? { detail: { view } } : undefined));
}
