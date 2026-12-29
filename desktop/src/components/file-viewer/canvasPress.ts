/**
 * canvasPress — whether a press was in the Canvas, also in what the Canvas draws outside itself
 * (a menu, a dialog, a comment box are portaled, and React hands their presses to the Canvas all
 * the same). For what stands over the chat and is worked beside the Canvas: the panel "What Swarm
 * sees in this chat" closes on a press elsewhere, not on one there.
 *
 * @exports pressedInCanvas, wasInCanvas
 */
import type { MouseEvent as ReactMouseEvent } from 'react';

const presses = new WeakSet<Event>();

export const pressedInCanvas = (e: ReactMouseEvent): void => { presses.add(e.nativeEvent); };
export const wasInCanvas = (e: Event): boolean => presses.has(e);
