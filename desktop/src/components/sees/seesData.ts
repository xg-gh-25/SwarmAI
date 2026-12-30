/**
 * seesData — what the list of "What Swarm sees in this chat" and the Canvas say of a part, worked
 * out from what the backend recorded (docs/design/2026-12-29-what-swarm-sees.md). One name per
 * part, the same in the list, in the Canvas and in a sentence.
 *
 * - GROUPS, hueOf, readable    the list's order and colours
 * - nameOf, calledOf           a part's plain name; what it is called (a file: its file name)
 * - sizeOf, listSizeOf, partSizeOf, loadOf, partlyOf   its size, and how a file is loaded
 * - HIT_ICON, whereOf, dayOf, fromOf   a thing that was looked up
 * - refOf, atOf                which one it was, also when the next turn looked up others
 * - sentences                  sentences put one after another, as the language does
 *
 * @exports GROUPS, hueOf, readable, HIT_ICON, nameOf, calledOf, sizeOf, listSizeOf, partSizeOf, loadOf, partlyOf, whereOf, dayOf, fromOf, HitRef, refOf, atOf, sentences
 */
import type { TFunction } from 'i18next';
import type { PartGroup, PromptPart, RecallHit } from '../../types';

/** The groups in the list's order, each with its colour (components/look `data-hue`): what is in
 *  every chat first, this chat's own last. */
export const GROUPS: ReadonlyArray<{ key: PartGroup; hue: number }> = [
  { key: 'works', hue: 0 }, { key: 'you', hue: 1 }, { key: 'learned', hue: 2 }, { key: 'chat', hue: 3 },
];
export const hueOf = (key: PartGroup): number => GROUPS.find((g) => g.key === key)?.hue ?? 0;

/** The parts that went in, in the list's order. */
export const readable = (parts: ReadonlyArray<PromptPart>): PromptPart[] =>
  GROUPS.flatMap((g) => parts.filter((p) => p.group === g.key && !p.missing));

export const HIT_ICON: Record<RecallHit['kind'], string> = {
  log: 'history', doc: 'description', chat: 'forum', memory: 'school',
};

export function nameOf(p: Pick<PromptPart, 'nameKey' | 'file' | 'facts'>, t: TFunction): string {
  if (p.nameKey === 'brain' && p.facts.brain === 'General') return t('ui.WhatSwarmSees.generalBrain');
  return t(`ui.WhatSwarmSees.part_${p.nameKey}`, { brain: p.facts.brain ?? '', defaultValue: p.file ?? p.nameKey });
}

/** What the list, the Canvas and a sentence call a part: a context file by its file name. */
export const calledOf = (p: Pick<PromptPart, 'nameKey' | 'file' | 'facts'>, t: TFunction): string => p.file ?? nameOf(p, t);

/** 7 · 480 · 7.1K · 38K */
export function sizeOf(tokens: number): string {
  if (tokens < 10) return String(tokens);
  if (tokens < 995) return String(Math.round(tokens / 10) * 10);
  return `${(tokens / 1000).toFixed(tokens < 9950 ? 1 : 0)}K`;
}

/** What a list says of *tokens*, as a number: to the tenth of a K. */
const said = (tokens: number) => (tokens < 1000 ? tokens : Math.round(tokens / 100) * 100);
/** 7 · 483 · 7.1K · 38.4K */
export const listSizeOf = (tokens: number): string => (said(tokens) < 1000 ? String(tokens) : `${(said(tokens) / 1000).toFixed(1)}K`);
/** A part's size: '6.4K', and '850 of 179K' for a file that is not given whole. */
export function partSizeOf(p: PromptPart, t: TFunction): string {
  if (p.group === 'chat') return sizeOf(p.tokens);
  const file = Number(p.facts.file_tokens ?? 0);
  return file > p.tokens ? t('ui.WhatSwarmSees.sizeOfFile', { size: listSizeOf(p.tokens), file: sizeOf(file) }) : listSizeOf(p.tokens);
}

/** How a context file is loaded, in a word or two, as the backend recorded it when it put it in
 *  (never worked out from the file's name); '' when it does not say, as an older SwarmAI. */
export function loadOf(p: PromptPart, t: TFunction): string {
  return ['whole', 'part', 'rules', 'summaries', 'shared'].includes(String(p.facts.load)) ? t(`ui.WhatSwarmSees.load_${p.facts.load}`) : '';
}

/** What of a file that is not given whole goes in, in a sentence. */
export function partlyOf(p: PromptPart, t: TFunction): string {
  const count = Number(p.facts.titles ?? 0);
  switch (p.facts.load) {
    case 'rules': return t(count ? 'ui.WhatSwarmSees.partly_titles' : 'ui.WhatSwarmSees.partly_rules', { count });
    case 'part': return t('ui.WhatSwarmSees.partly_part');
    case 'summaries': return t('ui.WhatSwarmSees.partly_summaries');
    case 'shared': return t('ui.WhatSwarmSees.partly_shared');
    default: return '';
  }
}

/** Where a hit is from, in the app's words. */
export function whereOf(h: RecallHit, t: TFunction): string {
  if (h.kind === 'chat' || h.kind === 'memory') return t(`ui.WhatSwarmSees.from_${h.kind}`);
  if (h.folder === 'repo') return t('ui.WhatSwarmSees.from_repo');
  const library = t('ui.WhatSwarmSees.from_library');
  return h.folder ? `${library} · ${t(`ui.WhatSwarmSees.folder_${h.folder}`, { defaultValue: h.folder })}` : library;
}

/** '8 Aug', with the year when it is another one; '' when the day is not known. */
export function dayOf(date: string, lang: string, now = new Date()): string {
  const at = date ? new Date(`${date}T00:00:00`) : null;
  if (!at || Number.isNaN(at.getTime())) return '';
  return at.toLocaleDateString(lang.startsWith('zh') ? 'zh-CN' : 'en-GB',
    { day: 'numeric', month: 'short', ...(at.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }) });
}

/** Where a hit is from and when, in one line; '' when neither is known. */
export const fromOf = (h: RecallHit, t: TFunction, lang: string): string => [whereOf(h, t), dayOf(h.date, lang)].filter(Boolean).join(' · ');

/** One of the things looked up: its place among them, and what tells it from the others. */
export interface HitRef { at: number; is: string; text: string }
const isOf = (h: RecallHit) => [h.kind, h.sessionId, h.path, h.title].join('\n');
export const refOf = (hits: ReadonlyArray<RecallHit>, at: number): HitRef => ({ at, is: isOf(hits[at]), text: hits[at].text });
/** Where it stands among *hits* now; -1 when it is not one of them any more. */
export const atOf = (hits: ReadonlyArray<RecallHit>, ref: HitRef): number =>
  [hits.findIndex((h, i) => i === ref.at && isOf(h) === ref.is && h.text === ref.text),
    hits.findIndex((h) => isOf(h) === ref.is && h.text === ref.text), hits.findIndex((h) => isOf(h) === ref.is)].find((i) => i >= 0) ?? -1;

/** A Chinese full stop carries its own space. */
export const sentences = (said: ReadonlyArray<string | false | undefined>, lang: string): string => said.filter(Boolean).join(lang.startsWith('zh') ? '' : ' ');
