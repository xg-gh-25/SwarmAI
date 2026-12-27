/**
 * The payload of something dragged onto the message box.
 *
 * @exports DropPayload
 */

/** Discriminated on `type`. */
export type DropPayload =
  | { type: 'file'; path: string; name: string }
  | { type: 'radar-todo'; id: string; title: string; context?: string }
  | { type: 'radar-artifact'; path: string; title: string };
