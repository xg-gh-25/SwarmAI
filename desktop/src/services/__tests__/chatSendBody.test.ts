/** What a message with files is on the wire (routers/chat.py /chat/stream). */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { chatService } from '../chat';
import type { ChatRequest } from '../../types';

afterEach(() => vi.unstubAllGlobals());

describe('chatService.streamChat', () => {
  it('names every attached file: the agent gets it under that name', async () => {
    const post = vi.fn(async (..._: unknown[]) => new Response('', { status: 200 }));
    vi.stubGlobal('fetch', post);
    const source = { type: 'base64', media_type: 'image/png', data: 'AAAA' };
    const content = [
      { type: 'text', text: 'see it' },
      { type: 'image', source, _filename: 'home-box-1-abc123.png' },
      { type: 'document', source: { ...source, media_type: 'application/pdf' }, _filename: 'plan.pdf' },
      { type: 'image', source },
    ];
    chatService.streamChat({ agentId: 'a', content } as unknown as ChatRequest, () => {}, () => {}, () => {});
    await vi.waitFor(() => expect(post).toHaveBeenCalled());
    const body = JSON.parse((post.mock.calls[0][1] as RequestInit).body as string);
    expect(body.content).toEqual(content);
  });
});
