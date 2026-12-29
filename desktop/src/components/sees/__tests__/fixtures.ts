/** What the tests of "What Swarm sees in this chat" are given: parts, hits and a scan, made up. */
import type { PromptPart, RecallHit, RecallSnapshot, SecurityScanResult, SystemPromptMetadata } from '../../../types';

export const part = (id: string, group: PromptPart['group'], tokens: number, over: Partial<PromptPart> = {}): PromptPart =>
  ({ id, group, nameKey: id, file: null, tokens, text: `text of ${id}`, missing: false, facts: {}, ...over });
const whole = { load: 'whole', version: '1:1' };
export const PARTS = [
  part('looked', 'chat', 550, { text: 'as the model reads it' }),
  part('brain', 'chat', 130, { facts: { brain: 'Atlas' }, text: '## Atlas\n\nA rule of the Brain.' }),
  part('soul', 'works', 6400, { file: 'SOUL.md', facts: whole, text: '## Soul\n\nA rule, and another **Rule**.' }),
  part('agent', 'works', 31_000, { file: 'AGENT.md', facts: whole, text: 'Working words.' }),
  part('frame', 'works', 594),
  part('tools', 'you', 160, { file: 'TOOLS.md', facts: whole, text: '## Deploy\n\n- region: us-west-2\n- key = AK***\n- ask' }),
  part('evolution', 'learned', 8300, { file: 'EVOLUTION.md', facts: { load: 'rules', titles: 12, file_tokens: 91_400, version: '1:1' }, text: '## Corrections\n\nThe last rule.' }),
  part('memory', 'learned', 830, { file: 'MEMORY.md', facts: whole }),
  part('timeline', 'learned', 850, { file: 'TIMELINE.md', facts: { load: 'summaries', file_tokens: 179_200, version: '1:1' } }),
];
export const meta = (over: Partial<SystemPromptMetadata> = {}, parts = PARTS): SystemPromptMetadata =>
  ({ parts, totalTokens: parts.reduce((n, p) => n + p.tokens, 0), window: 1_000_000, degraded: '', projectAgent: null, ...over });
/** PARTS with one of them changed. */
export const withPart = (id: string, over: Partial<PromptPart>) => PARTS.map((p) => (p.id === id ? { ...p, ...over } : p));
export const hit = (over: Partial<RecallHit>): RecallHit => ({ kind: 'doc', title: '', folder: '', date: '', text: '', path: '', sessionId: '', ...over });
export const HITS = [
  hit({ title: 'Export design', folder: 'Designs', date: '2025-04-28', path: 'Knowledge/Designs/e.md', text: 'The *export* goes on.' }),
  hit({ kind: 'chat', title: 'Where did the export button go?', sessionId: 's-old', text: 'Under the **file tree**.' }),
];
export const recall = (over: Partial<RecallSnapshot> = {}): RecallSnapshot => ({ ran: true, keywords: ['export', 'button'], hits: HITS, ...over });
export const scan = (over: Partial<SecurityScanResult> = {}): SecurityScanResult => ({ scanned: true, secrets: [], secretCount: 0, ...over });
export const KEY = scan({ secrets: [{ part: 'tools', line: 4, value: 'AK***' }], secretCount: 1 });
