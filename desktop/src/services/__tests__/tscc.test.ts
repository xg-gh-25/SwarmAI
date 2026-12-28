/** What a chat's model is given: the three reads, and the one mapper of the two ways the
 *  parts arrive (the endpoint, with texts; the turn's event, without). */
import { describe, it, expect, vi, beforeEach } from 'vitest';

vi.mock('../api', () => ({ default: { get: vi.fn() } }));

import api from '../api';
import { getRecallSnapshot, getSecurityScan, getSystemPromptMetadata, promptMetadataToCamelCase } from '../tscc';

const answer = (data: unknown) => vi.mocked(api.get).mockResolvedValue({ data });
beforeEach(() => vi.clearAllMocks());

describe('the TSCC service', () => {
  it('reads the parts of a chat', async () => {
    answer({
      parts: [{ id: 'soul', group: 'works', name_key: 'soul', file: 'SOUL.md', tokens: 6400, text: '# Soul' },
        { id: 'self', group: 'works', name_key: 'self', file: 'SELF.md', tokens: 0, text: '', missing: true },
        { id: 'days', group: 'chat', name_key: 'days', tokens: 80, text: 'x', facts: { count: 3 } }],
      total_tokens: 6480, window: 200000, degraded: 'missing: SELF.md', project_agent: { brain: 'Atlas', pinned: true, mode: 'code' },
    });
    const meta = await getSystemPromptMetadata('s1');
    expect(api.get).toHaveBeenCalledWith('/chat/s1/system-prompt');
    expect(meta).toEqual({
      parts: [{ id: 'soul', group: 'works', nameKey: 'soul', file: 'SOUL.md', tokens: 6400, text: '# Soul', missing: false, facts: {} },
        { id: 'self', group: 'works', nameKey: 'self', file: 'SELF.md', tokens: 0, text: '', missing: true, facts: {} },
        { id: 'days', group: 'chat', nameKey: 'days', file: null, tokens: 80, text: 'x', missing: false, facts: { count: 3 } }],
      totalTokens: 6480, window: 200000, degraded: 'missing: SELF.md', projectAgent: { brain: 'Atlas', pinned: true, mode: 'code' },
    });
  });

  it('an event has no texts, and an older backend has no parts', () => {
    expect(promptMetadataToCamelCase({ parts: [{ id: 'soul', group: 'works', name_key: 'soul', tokens: 5 }], total_tokens: 5 }).parts[0].text).toBe('');
    expect(promptMetadataToCamelCase({ files: [], total_tokens: 41000, full_text: 'x' }))
      .toEqual({ parts: [], totalTokens: 41000, window: 0, degraded: '', projectAgent: null });
  });

  it('reads what was looked up', async () => {
    answer({ ran: true, keywords: ['export'], hits: [{ kind: 'chat', title: 'T', folder: '', date: '2026-12-01', text: 'x', path: '', session_id: 's9' }] });
    expect(await getRecallSnapshot('s1')).toEqual({ ran: true, keywords: ['export'],
      hits: [{ kind: 'chat', title: 'T', folder: '', date: '2026-12-01', text: 'x', path: '', sessionId: 's9' }] });
    answer({ ran: false });
    expect(await getRecallSnapshot('s1')).toEqual({ ran: false, keywords: [], hits: [] });
  });

  it('reads where a key stands', async () => {
    answer({ scanned: true, secrets: [{ part: 'tools', line: 4, value: 'AK***' }], secret_count: 1, emails: ['jo***@example.com'] });
    expect(await getSecurityScan('s1')).toEqual({ scanned: true, secrets: [{ part: 'tools', line: 4, value: 'AK***' }], secretCount: 1, emails: ['jo***@example.com'] });
  });
});
