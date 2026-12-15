/**
 * Default workspace ID — single-workspace model, all entities use this.
 * Backend assigns 'swarmws' to all todos, sessions, and config.
 */
export const DEFAULT_WORKSPACE_ID = 'swarmws';

export interface WorkspaceSkillConfig {
  id: string;
  workspaceId: string;
  skillId: string;
  enabled: boolean;
  createdAt: string;
  updatedAt: string;
}

export interface WorkspaceKnowledgebaseConfig {
  id: string;
  workspaceId: string;
  sourceType: string;
  sourcePath: string;
  displayName: string;
  metadata?: Record<string, unknown>;
  excludedSources?: string[];
  createdAt: string;
  updatedAt: string;
}
