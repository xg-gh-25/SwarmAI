/**
 * Workspace configuration service for Skills, MCPs, Knowledgebases, Context, and Audit Log.
 */
import api from './api';
import type { WorkspaceSkillConfig, WorkspaceKnowledgebaseConfig } from '../types/workspace-config';

/** Convert snake_case skill config to camelCase. */
export function skillConfigToCamelCase(data: Record<string, unknown>): WorkspaceSkillConfig {
  return {
    id: data.id as string,
    workspaceId: data.workspace_id as string,
    skillId: data.skill_id as string,
    enabled: data.enabled as boolean,
    createdAt: data.created_at as string,
    updatedAt: data.updated_at as string,
  };
}

/** Convert snake_case knowledgebase config to camelCase. */
export function kbConfigToCamelCase(data: Record<string, unknown>): WorkspaceKnowledgebaseConfig {
  return {
    id: data.id as string,
    workspaceId: data.workspace_id as string,
    sourceType: data.source_type as string,
    sourcePath: data.source_path as string,
    displayName: data.display_name as string,
    metadata: data.metadata as Record<string, unknown> | undefined,
    excludedSources: data.excluded_sources as string[] | undefined,
    createdAt: data.created_at as string,
    updatedAt: data.updated_at as string,
  };
}

/** Convert camelCase skill config to snake_case for API. */
export function skillConfigToSnakeCase(
  config: Partial<WorkspaceSkillConfig>
): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  if (config.skillId !== undefined) result.skill_id = config.skillId;
  if (config.enabled !== undefined) result.enabled = config.enabled;
  return result;
}

/** Convert camelCase knowledgebase config to snake_case for API. */
export function kbConfigToSnakeCase(
  config: Partial<WorkspaceKnowledgebaseConfig>
): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  if (config.sourceType !== undefined) result.source_type = config.sourceType;
  if (config.sourcePath !== undefined) result.source_path = config.sourcePath;
  if (config.displayName !== undefined) result.display_name = config.displayName;
  if (config.metadata !== undefined) result.metadata = config.metadata;
  if (config.excludedSources !== undefined) result.excluded_sources = config.excludedSources;
  return result;
}

export const workspaceConfigService = {
  // ---- Skills ----

  /** Get effective skills for a workspace. */
  async getSkills(workspaceId: string): Promise<WorkspaceSkillConfig[]> {
    const response = await api.get(`/workspaces/${workspaceId}/skills`);
    return response.data.map(skillConfigToCamelCase);
  },

  /** Update skill configurations for a workspace. */
  async updateSkills(
    workspaceId: string,
    configs: Partial<WorkspaceSkillConfig>[]
  ): Promise<void> {
    await api.put(
      `/workspaces/${workspaceId}/skills`,
      configs.map(skillConfigToSnakeCase)
    );
  },

  // ---- Knowledgebases ----

  /** Get knowledgebases for a workspace. */
  async getKnowledgebases(workspaceId: string): Promise<WorkspaceKnowledgebaseConfig[]> {
    const response = await api.get(`/workspaces/${workspaceId}/knowledgebases`);
    return response.data.map(kbConfigToCamelCase);
  },

  /** Add a knowledgebase to a workspace. */
  async addKnowledgebase(
    workspaceId: string,
    data: Partial<WorkspaceKnowledgebaseConfig>
  ): Promise<WorkspaceKnowledgebaseConfig> {
    const response = await api.post(
      `/workspaces/${workspaceId}/knowledgebases`,
      kbConfigToSnakeCase(data)
    );
    return kbConfigToCamelCase(response.data);
  },

  /** Update a knowledgebase in a workspace. */
  async updateKnowledgebase(
    workspaceId: string,
    kbId: string,
    data: Partial<WorkspaceKnowledgebaseConfig>
  ): Promise<WorkspaceKnowledgebaseConfig> {
    const response = await api.put(
      `/workspaces/${workspaceId}/knowledgebases/${kbId}`,
      kbConfigToSnakeCase(data)
    );
    return kbConfigToCamelCase(response.data);
  },

  /** Delete a knowledgebase from a workspace. */
  async deleteKnowledgebase(workspaceId: string, kbId: string): Promise<void> {
    await api.delete(`/workspaces/${workspaceId}/knowledgebases/${kbId}`);
  },
};
