/**
 * What a chat's model is given: the reads behind the "What Swarm sees in this chat" panel
 * (backend routers/tscc.py; docs/design/2026-12-29-what-swarm-sees.md). Each only reads what
 * was recorded when it was given: none runs a recall or touches a send.
 *
 * - getSystemPromptMetadata  every part with its text
 * - getRecallSnapshot        what was looked up for the message
 * - getSecurityScan          passwords, keys and addresses in it
 * - promptMetadataToCamelCase  the same payload as the turn's event carries it, without texts
 */

import type {
  SystemPromptMetadata,
  ProjectAgentFact,
  PromptPart,
  RecallHit,
  RecallSnapshot,
  SecretPlace,
  SecurityScanResult,
} from '../types';
import api from './api';
import { remotePath } from './remoteSession';

type Raw = Record<string, unknown>;

const list = (v: unknown): Raw[] => (Array.isArray(v) ? v.filter((x): x is Raw => !!x && typeof x === 'object') : []);
const str = (v: unknown): string => (typeof v === 'string' ? v : '');
const num = (v: unknown): number => (typeof v === 'number' ? v : 0);

/** snake_case → camelCase. One mapper for both ways the payload arrives, the endpoint below
 *  and the `system_prompt_metadata` event: a cast of the event left every multi-word field
 *  undefined. */
export function promptMetadataToCamelCase(data: Raw): SystemPromptMetadata {
  return {
    parts: list(data.parts).map((p): PromptPart => ({
      id: str(p.id),
      group: p.group as PromptPart['group'],
      nameKey: str(p.name_key),
      file: str(p.file) || null,
      tokens: num(p.tokens),
      text: str(p.text),
      missing: p.missing === true,
      facts: (p.facts as PromptPart['facts']) ?? {},
    })),
    totalTokens: num(data.total_tokens),
    window: num(data.window),
    degraded: str(data.degraded),
    projectAgent: projectAgentFact(data.project_agent),
  };
}

/** The ``project_agent`` value as the chat input reads it; null unless it names a Brain. */
function projectAgentFact(raw: unknown): ProjectAgentFact | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Raw;
  if (typeof r.brain !== 'string' || !r.brain) return null;
  return { brain: r.brain, pinned: r.pinned === true, mode: str(r.mode) };
}

const read = async (sessionId: string, what: string): Promise<Raw> =>
  (await api.get<Raw>(remotePath(sessionId, `/chat/${sessionId}/${what}`))).data;

export async function getSystemPromptMetadata(sessionId: string): Promise<SystemPromptMetadata> {
  return promptMetadataToCamelCase(await read(sessionId, 'system-prompt'));
}

export async function getRecallSnapshot(sessionId: string): Promise<RecallSnapshot> {
  const data = await read(sessionId, 'recall');
  return {
    ran: data.ran === true,
    keywords: (data.keywords as string[]) ?? [],
    hits: list(data.hits).map((h): RecallHit => ({
      kind: h.kind as RecallHit['kind'],
      title: str(h.title),
      folder: str(h.folder),
      date: str(h.date),
      text: str(h.text),
      path: str(h.path),
      sessionId: str(h.session_id),
    })),
  };
}

export async function getSecurityScan(sessionId: string): Promise<SecurityScanResult> {
  const data = await read(sessionId, 'security-scan');
  return {
    scanned: data.scanned === true,
    secrets: list(data.secrets).map((s): SecretPlace => ({ part: str(s.part), line: num(s.line), value: str(s.value) })),
    secretCount: num(data.secret_count),
    emails: (data.emails as string[]) ?? [],
  };
}
