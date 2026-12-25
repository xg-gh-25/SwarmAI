/**
 * Search service: full-text search over chat messages (the History overlay).
 */
import api from './api';
import type { ChatSession } from '../types';
import { toSessionCamelCase } from './chat';

export const searchService = {
  /**
   * Full-text search over chat MESSAGE CONTENT → matching sessions.
   * Powers the History overlay search box. Reuses the session converter
   * (toSessionCamelCase) — the endpoint returns the ChatSessionResponse shape,
   * NOT the thread-summary shape.
   */
  async searchSessions(query: string): Promise<ChatSession[]> {
    const params = new URLSearchParams();
    params.append('query', query);
    params.append('limit', '100');   // History splits them: the person's own chats, and the rest

    const response = await api.get(`/search/sessions?${params.toString()}`);
    return (response.data as Record<string, unknown>[]).map(toSessionCamelCase);
  },
};
