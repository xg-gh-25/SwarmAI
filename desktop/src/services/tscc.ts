/**
 * TSCC (Thread-Scoped Cognitive Context) API service.
 *
 * Provides methods to fetch system prompt metadata, recall snapshots and
 * security scans.
 * Handles snake_case → camelCase conversion per the API naming convention.
 *
 * Key exports:
 * - ``getSystemPromptMetadata``    — Fetch system prompt metadata for a session
 */

import type {
  SystemPromptMetadata,
  ProjectAgentFact,
  RecallSnapshot,
  SecurityScanResult,
} from '../types';
import api from './api';
import { remotePath } from './remoteSession';

// ---------------------------------------------------------------------------
// snake_case → camelCase converters and API methods
// ---------------------------------------------------------------------------

/** snake_case → camelCase for system prompt metadata.
 *
 *  Exported because the SAME payload arrives by two routes: the HTTP endpoint
 *  below, and the `system_prompt_metadata` SSE event, which spreads the backend
 *  dict verbatim. The SSE handler used to cast that dict straight to the
 *  camelCase type, so every multi-word field (`total_tokens`,
 *  `effective_token_budget`) silently read as undefined on the live path. One
 *  shared mapper is the only way both routes stay in sync. */
export function promptMetadataToCamelCase(
  data: Record<string, unknown>,
): SystemPromptMetadata {
  const files = (data.files as Record<string, unknown>[]) ?? [];
  return {
    files: files.map((f) => ({
      filename: f.filename as string,
      tokens: f.tokens as number,
      truncated: f.truncated as boolean,
    })),
    totalTokens: (data.total_tokens as number) ?? 0,
    fullText: (data.full_text as string) ?? '',
    effectiveTokenBudget: (data.effective_token_budget as number) ?? 0,
    degraded: (data.degraded as string) ?? '',
    projectAgent: projectAgentFact(data.project_agent),
  };
}

/** The ``project_agent`` value as the chat input reads it; null unless it names a Brain. */
function projectAgentFact(raw: unknown): ProjectAgentFact | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  if (typeof r.brain !== 'string' || !r.brain) return null;
  return { brain: r.brain, pinned: r.pinned === true, mode: typeof r.mode === 'string' ? r.mode : '' };
}

/** Fetch system prompt metadata for a session (snake_case → camelCase).
 *  Returns null if the session hasn't been initialized yet (404). */
export async function getSystemPromptMetadata(
  sessionId: string,
): Promise<SystemPromptMetadata | null> {
  try {
    const response = await api.get(remotePath(sessionId, `/chat/${sessionId}/system-prompt`));
    return promptMetadataToCamelCase(
      response.data as Record<string, unknown>,
    );
  } catch (err: unknown) {
    // 404 is expected when session hasn't been initialized yet
    if (err && typeof err === 'object' && 'response' in err) {
      const axiosErr = err as { response?: { status?: number } };
      if (axiosErr.response?.status === 404) {
        return null;
      }
    }
    throw err;
  }
}

/** Fetch the recalled-knowledge snapshot for a session (read-only).
 *  The backend never triggers recall here — it reads a snapshot captured
 *  fire-and-forget during the first message. Returns null on 404. */
export async function getRecallSnapshot(
  sessionId: string,
): Promise<RecallSnapshot | null> {
  try {
    const response = await api.get(remotePath(sessionId, `/chat/${sessionId}/recall`));
    const data = response.data as Record<string, unknown>;
    const hits = (data.hits as Record<string, unknown>[]) ?? [];
    return {
      ran: (data.ran as boolean) ?? false,
      hits: hits.map((h) => ({
        domain: (h.domain as string) ?? '',
        source: (h.source as string) ?? '',
        score: (h.score as number) ?? 0,
        hasScore: (h.has_score as boolean) ?? false,
        method: (h.method as string) ?? '',
        text: (h.text as string) ?? '',
      })),
      body: (data.body as string) ?? '',
      tokens: (data.tokens as number) ?? 0,
      latencyMs: (data.latency_ms as number) ?? 0,
      keywords: (data.keywords as string[]) ?? [],
    };
  } catch (err: unknown) {
    if (err && typeof err === 'object' && 'response' in err) {
      const axiosErr = err as { response?: { status?: number } };
      if (axiosErr.response?.status === 404) {
        return null;
      }
    }
    throw err;
  }
}

/** Fetch the prompt security-scan result for a session (read-only).
 *  Runs the scan server-side only when called (panel open) — never on the
 *  chat send path. Returns null on 404. */
export async function getSecurityScan(
  sessionId: string,
): Promise<SecurityScanResult | null> {
  try {
    const response = await api.get(remotePath(sessionId, `/chat/${sessionId}/security-scan`));
    const data = response.data as Record<string, unknown>;
    const findings = (data.findings as Record<string, unknown>[]) ?? [];
    return {
      grade: (data.grade as string) ?? 'n/a',
      findings: findings.map((f) => ({
        detector: f.detector as string,
        severity: f.severity as SecurityScanResult['findings'][number]['severity'],
        status: f.status as SecurityScanResult['findings'][number]['status'],
        count: (f.count as number) ?? 0,
        detail: (f.detail as string) ?? '',
      })),
      critical: (data.critical as number) ?? 0,
      high: (data.high as number) ?? 0,
      medium: (data.medium as number) ?? 0,
      info: (data.info as number) ?? 0,
      scannedFiles: (data.scanned_files as number) ?? 0,
    };
  } catch (err: unknown) {
    if (err && typeof err === 'object' && 'response' in err) {
      const axiosErr = err as { response?: { status?: number } };
      if (axiosErr.response?.status === 404) {
        return null;
      }
    }
    throw err;
  }
}
