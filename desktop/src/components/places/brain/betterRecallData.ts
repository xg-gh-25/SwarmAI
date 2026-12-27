/** betterRecallData — how often something was looked up and brought back (GET
 *  /recall/knowledge), as served.
 *
 *  @exports RecallKnowledge, RecallWindow, LEGS */
export interface RecallWindow { runs: number; hits: number; prev_runs: number; prev_hits: number }
export interface RecallKnowledge {
  window_days: number;
  contexts: Record<string, RecallWindow>;
  stores: {
    projects: { brains: number; entries: number } | null;
    general: { files: number } | null;
    sessions: number | null;
    archives: { files: number; entries: number } | null;
  };
}
/** The three moments something is looked up. */
export const LEGS = ['session_prompt', 'session_followup', 'session_ddd'] as const;
