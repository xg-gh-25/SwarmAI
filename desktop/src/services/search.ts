/**
 * Search service: full-text search over what was said in the chats (All Chats).
 */
import api from './api';
import type { ChatSession } from '../types';
import { toSessionCamelCase } from './chat';

/** The backend refuses a longer one (routers/search.py). */
const QUERY_MAX = 512;

export interface FoundChat extends ChatSession {
  /** the sentence that holds the words, whole, and who said it; null: only the chat's name
   *  or a step of its work matched */
  match: { role: 'user' | 'assistant'; text: string } | null;
}

export const searchService = {
  /** The chats in which the words were said, best first. The endpoint returns the session
   *  list's rows (hence toSessionCamelCase) with `match`. */
  async searchSessions(query: string): Promise<FoundChat[]> {
    // All Chats splits them: the person's own chats, and what started by itself
    const params = new URLSearchParams({ query: query.slice(0, QUERY_MAX), limit: '100' });
    const response = await api.get<Array<Record<string, unknown> & Pick<FoundChat, 'match'>>>(`/search/sessions?${params.toString()}`);
    return response.data.map((r) => ({ ...toSessionCamelCase(r), match: r.match ?? null }));
  },
};
