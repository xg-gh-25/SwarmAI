/** Cross-turn focus request for an Agent tool call rendered in an earlier message. */
export const FOCUS_AGENT_EVENT = 'swarm:focus-agent';

export interface FocusAgentDetail {
  toolUseId: string;
  sessionId?: string;
}

/** Ask the message that owns this Agent call to reveal its folded ancestors and focus it. */
export function focusAgent(toolUseId: string, sessionId?: string): void {
  window.dispatchEvent(new CustomEvent<FocusAgentDetail>(FOCUS_AGENT_EVENT, {
    detail: { toolUseId, sessionId },
  }));
}

/** Bring an open question or approval into view (pages/chat/components/TabView, the tab
 *  showing the session). */
export const FOCUS_PROMPT_EVENT = 'swarm:focus-prompt';

export interface FocusPromptDetail {
  /** the question's tool call or the approval's request; null: not known, the newest message */
  promptId: string | null;
  sessionId?: string;
}

export function focusPrompt(promptId: string | null, sessionId?: string): void {
  window.dispatchEvent(new CustomEvent<FocusPromptDetail>(FOCUS_PROMPT_EVENT, { detail: { promptId, sessionId } }));
}
