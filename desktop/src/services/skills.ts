/**
 * Filesystem-based skills service for the SwarmAI desktop app.
 *
 * Communicates with the backend Skills API which operates directly on the
 * three-tier filesystem (built-in, user, plugin). Skills are identified by
 * folder name (kebab-case) instead of database UUIDs.
 *
 * Key exports:
 * - ``skillsService``               — API methods for skill CRUD and rescan
 * - ``SkillGenerateWithAgentRequest`` — Request type for AI skill generation
 * - ``toCamelCase``                  — Snake-to-camel field mapper (exported for testing)
 */
import api from './api';
import type { Skill, SkillHealthMap } from '../types';

// Convert snake_case backend response to camelCase frontend Skill
export const toCamelCase = (data: Record<string, unknown>): Skill => {
  return {
    folderName: (data.folder_name as string) ?? '',
    name: (data.name as string) ?? '',
    description: (data.description as string) || '',
    version: (data.version as string) || '1.0.0',
    sourceTier: (data.source_tier as 'built-in' | 'ddd' | 'user' | 'plugin') || 'user',
    readOnly: (data.read_only as boolean) ?? false,
    content: data.content as string | undefined,
    category: (data.category as string) || 'Utilities',
    visibility: (data.visibility as 'public' | 'internal') || 'public',
    tier: (data.tier as 'always' | 'lazy') || 'lazy',
  };
};

export const skillsService = {
  // List all skills (cached, without content)
  async list(): Promise<Skill[]> {
    const response = await api.get<Record<string, unknown>[]>('/skills');
    return response.data.map(toCamelCase);
  },

  // Per-skill qualitative health status (Capabilities panel scannable dot, run_a85e6641).
  // LAZY-loaded separately from list() so the skill list renders instantly; the caller
  // is responsible for fail-safe (catch → render no dots) — the backend already returns
  // {} rather than 500 on any metrics-DB error.
  async getHealth(): Promise<SkillHealthMap> {
    const response = await api.get<SkillHealthMap>('/skills/health');
    return response.data ?? {};
  },

};
