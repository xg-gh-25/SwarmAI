/**
 * seesView — a part of what Swarm was given, opened in the Canvas from "What Swarm sees in this
 * chat" (docs/design/2026-12-29-what-swarm-sees.md). It goes the way every file goes
 * (`swarm:open-file` -> hooks/useCanvasHost) and is remembered with the tab's file.
 *
 * It is shown from one of two sides: the context file itself, or the text Swarm was given. That
 * text is no file: it has no path, so nothing reads, writes, comments on or sends one.
 *
 * @exports SeesView, viewKey, showPart, showsGiven, hasBothSides
 */
import type { PromptPart } from '../../types';
import type { HitRef } from './seesData';

export interface SeesView {
  sessionId: string;
  /** The part's id. */
  part: string;
  /** The text Swarm was given; else the file. */
  given: boolean;
  /** Where it opens: one of the things looked up, or a line of the text. */
  hit?: HitRef;
  line?: number;
  /** The words it was come to backwards with: it begins at their last place, not the first. */
  last?: string;
}

/** Which text it is: another one replaces what the Canvas shows. */
export const viewKey = (v: SeesView): string => `given ${v.sessionId} ${v.part}`;

/** Show *part* in the Canvas of the chat in front. *name*: what the list calls it. */
export function showPart(part: Pick<PromptPart, 'file'>, name: string, view: SeesView): void {
  document.dispatchEvent(new CustomEvent('swarm:open-file', {
    detail: { sees: view, unfold: true, ...(view.given ? { name } : { path: `.context/${part.file}` }) },
  }));
}

/** Whether *part* opens as the text Swarm was given: whatever is no file here, or is not all of
 *  the file as it is now; what a key stands in, or may (its value is hidden in that text, not in
 *  the file); and all of them while words are searched for, which are counted in that text. */
export const showsGiven = (part: PromptPart, { local, key, searching }: { local: boolean; key: boolean; searching: boolean }): boolean =>
  !local || !part.file || key || searching || !!part.facts.changed || part.facts.load !== 'whole';

/** The file says something else than what Swarm was given, so both can be read. */
export const hasBothSides = (part: PromptPart, local: boolean): boolean =>
  local && !!part.file && (!!part.facts.changed || ['part', 'rules', 'summaries', 'shared'].includes(String(part.facts.load)));
