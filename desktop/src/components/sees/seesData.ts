/**
 * seesData — what the "What Swarm sees in this chat" panel shows, worked out from the parts
 * the backend recorded (docs/design/2026-12-29-what-swarm-sees.md). One name per part, the
 * same in a tile, in the reader's list and in its title.
 *
 * - useSees     the three reads, each once per opening and once more after a turn ended
 * - nameOf, sizeOf, factOf, whereOf, dayOf   what a part or a hit is called and says beside it
 * - listSizeOf, listTotalOf, partSizeOf, loadOf   a size and the way of loading in the list of
 *               context files, and so in the reader
 * - sentences   sentences put one after another, as the language does
 * - wordsIn     what "Find in all of it" looks through in a part
 *
 * @exports useSees, Sees, Load, GROUPS, groupOf, READING_ORDER, HIT_ICON, nameOf, sizeOf, listSizeOf, listTotalOf, partSizeOf, loadOf, factOf, whereOf, dayOf, sentences, wordsIn
 */
import { useEffect, useState } from 'react';
import type { TFunction } from 'i18next';
import type { PartGroup, PromptPart, RecallHit, RecallSnapshot, SecurityScanResult, SystemPromptMetadata } from '../../types';
import { blocksOf } from './seesFind';
import { getRecallSnapshot, getSecurityScan, getSystemPromptMetadata } from '../../services/tscc';

export type Load = 'loading' | 'ready' | 'failed';

export interface Sees {
  /** The parts, first as the last turn's event named them (no texts), then as read. */
  meta: SystemPromptMetadata | null;
  metaLoad: Load;
  recall: RecallSnapshot | null;
  recallLoad: Load;
  scan: SecurityScanResult | null;
  scanLoad: Load;
  retry: () => void;
}

/** `named`: the parts as the last turn's event carried them. A new one means a turn ended, so
 *  everything is read again, once. Nothing here runs a recall: all three read what was kept. */
export function useSees(sessionId: string, named: SystemPromptMetadata | null): Sees {
  const [meta, setMeta] = useState<SystemPromptMetadata | null>(null);
  const [recall, setRecall] = useState<RecallSnapshot | null>(null);
  const [scan, setScan] = useState<SecurityScanResult | null>(null);
  const [load, setLoad] = useState<Record<'meta' | 'recall' | 'scan', Load>>({ meta: 'loading', recall: 'loading', scan: 'loading' });
  const [again, setAgain] = useState(0);

  useEffect(() => {
    let alive = true;
    const take = <T,>(key: 'meta' | 'recall' | 'scan', from: Promise<T>, put: (v: T) => void) => {
      from.then((v) => { if (alive) { put(v); setLoad((l) => ({ ...l, [key]: 'ready' })); } },
        () => { if (alive) setLoad((l) => ({ ...l, [key]: 'failed' })); });
    };
    take('meta', getSystemPromptMetadata(sessionId), setMeta);
    take('recall', getRecallSnapshot(sessionId), setRecall);
    take('scan', getSecurityScan(sessionId), setScan);
    return () => { alive = false; };
  }, [sessionId, named, again]);

  // a Hive with an older SwarmAI answers with a total and no parts: that is not "nothing yet"
  const unread = load.meta === 'ready' && !!meta && meta.parts.length === 0 && meta.totalTokens > 0;
  return {
    meta: meta ?? named, metaLoad: unread ? 'failed' : load.meta,
    recall, recallLoad: load.recall, scan, scanLoad: load.scan,
    retry: () => { setLoad({ meta: 'loading', recall: 'loading', scan: 'loading' }); setAgain((n) => n + 1); },
  };
}

/** The groups in the panel's order, each with its colour (components/look `data-hue`). */
export const GROUPS: ReadonlyArray<{ key: PartGroup; hue: number; icon: string }> = [
  { key: 'chat', hue: 3, icon: 'forum' },
  { key: 'works', hue: 0, icon: 'hub' },
  { key: 'you', hue: 1, icon: 'person' },
  { key: 'learned', hue: 2, icon: 'school' },
];
export const groupOf = (key: PartGroup) => GROUPS.find((g) => g.key === key) ?? GROUPS[0];
/** The reader lists what is in every chat first, this chat's own last. */
export const READING_ORDER: readonly PartGroup[] = ['works', 'you', 'learned', 'chat'];

export const HIT_ICON: Record<RecallHit['kind'], string> = {
  log: 'history', doc: 'description', chat: 'forum', memory: 'school',
};

export function nameOf(p: Pick<PromptPart, 'nameKey' | 'file' | 'facts'>, t: TFunction): string {
  if (p.nameKey === 'brain' && p.facts.brain === 'General') return t('ui.WhatSwarmSees.generalBrain');
  return t(`ui.WhatSwarmSees.part_${p.nameKey}`, { brain: p.facts.brain ?? '', defaultValue: p.file ?? p.nameKey });
}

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
/** The total of what the rows say, so that whoever adds them up gets it. */
export const listTotalOf = (parts: ReadonlyArray<PromptPart>): string => listSizeOf(parts.reduce((n, p) => n + said(p.tokens), 0));

/** A part's size: '6.4K', and '850 of 179K' for a file that is not given whole. */
export function partSizeOf(p: PromptPart, t: TFunction): string {
  if (p.group === 'chat') return sizeOf(p.tokens);
  const file = Number(p.facts.file_tokens ?? 0);
  return file > p.tokens ? t('ui.WhatSwarmSees.sizeOfFile', { size: listSizeOf(p.tokens), file: sizeOf(file) }) : listSizeOf(p.tokens);
}

const LOAD: Record<string, string> = {
  whole: 'ui.WhatSwarmSees.load_whole', rules: 'ui.WhatSwarmSees.load_rules', summaries: 'ui.WhatSwarmSees.load_summaries', shared: 'ui.WhatSwarmSees.load_shared',
};
/** How a context file is loaded, as the backend recorded it; '' when it does not say. */
export function loadOf(p: PromptPart, t: TFunction): string {
  const titles = Number(p.facts.titles ?? 0);
  if (p.facts.load === 'rules' && !titles) return t('ui.WhatSwarmSees.load_rulesOnly');
  return LOAD[p.facts.load] ? t(LOAD[p.facts.load], { count: titles }) : '';
}

/** What a tile says before its size; '' when the part has nothing to say. */
export function factOf(p: PromptPart, t: TFunction): string {
  const count = Number(p.facts.count ?? 0);
  switch (p.nameKey) {
    case 'brain': return t('ui.WhatSwarmSees.fact_brain');
    case 'north': return t('ui.WhatSwarmSees.fact_north');
    case 'ui': return t(p.facts.canvas === 'open' ? 'ui.WhatSwarmSees.fact_canvasOpen' : p.facts.canvas === 'folded' ? 'ui.WhatSwarmSees.fact_canvasFolded' : 'ui.WhatSwarmSees.fact_canvasClosed');
    case 'runs': {
      const running = Number(p.facts.running ?? 0);
      return running ? t('ui.WhatSwarmSees.fact_running', { count: running }) : count ? t('ui.WhatSwarmSees.fact_runs', { count }) : '';
    }
    case 'days': case 'chats': case 'mcp': case 'hives':
      return count ? t(`ui.WhatSwarmSees.fact_${p.nameKey}`, { count }) : '';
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

/** A Chinese full stop carries its own space. */
export const sentences = (said: ReadonlyArray<string | false | undefined>, lang: string): string => said.filter(Boolean).join(lang.startsWith('zh') ? '' : ' ');

/** A part's texts as the reader shows them: what was looked up is shown hit by hit. */
export function wordsIn(p: PromptPart, recall: RecallSnapshot | null): string[] {
  return p.id === 'looked' && recall?.hits.length ? recall.hits.flatMap((h) => [h.title, ...blocksOf(h.text)]) : blocksOf(p.text);
}
