/**
 * Do the two places that lay out a chat's messages (a chat tab, TabView; a chat read on a
 * page, Conversation) tell each plan card whether it is its plan's newest, and does the chat
 * tab's answer follow a message that arrives?
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useContext } from 'react';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { messageStoreRegistry } from '../../../../stores/MessageStore';
import type { Message, SwarmOutPlanContent } from '../../../../types';
import { chatService } from '../../../../services/chat';
import { PlanCardsContext } from '../../planCards';
import { TabView } from '../TabView';
import { Conversation } from '../../../../components/places/chats/Conversation';

vi.mock('../MessageBubble', () => ({
  MessageBubble: function Bubble({ message }: { message: Message }) {
    const places = useContext(PlanCardsContext);
    return <>{message.content.map((b) => { const c = b as SwarmOutPlanContent; return <i key={c.cardId} data-testid="place">{`${c.cardId} ${places?.get(c.cardId)}`}</i>; })}</>;
  },
}));

const msg = (id: string, cardId: string) => ({ id, role: 'assistant', timestamp: 'T', content: [{ type: 'swarm_out_plan', cardId, planId: 'pl_1', title: 't', did: 'sent',
  sent: [], notSent: [], dirty: [], compact: false, at: '' }] }) as unknown as Message;
const said = () => screen.getAllByTestId('place').map((e) => e.textContent);
const noop = () => {};

afterEach(() => { cleanup(); messageStoreRegistry.clear(); });

describe('which plan card is the newest', () => {
  it('is said in a chat tab, and moves on with a new message', async () => {
    messageStoreRegistry.getOrCreate('T').replace([msg('a1', 'a')]);
    render(<TabView tabId="T" isActive messages={[]} isStreaming={false} pendingQuestion={null} activeTabPendingQuestion={null} pendingPermissionRequestId={null}
      contextWarning={null} isWaitingForBusy={false} hasMoreMessages={false} isLoadingOlderMessages={false} onLoadOlder={noop} onAnswerQuestion={noop}
      onPermissionDecision={noop} onEscalationSelect={noop} onCancelQueued={noop} onContinue={noop} onRetryQueueTimeout={noop} />);
    expect(said()).toEqual(['a open']);
    act(() => { messageStoreRegistry.getOrCreate('T').append(msg('a2', 'b')); });
    await waitFor(() => expect(said()).toEqual(['a before', 'b open']));
  });

  it('is said in a chat read on a page', async () => {
    vi.spyOn(chatService, 'getSessionMessagesPage').mockResolvedValue({ hasMore: false, messages: [msg('a1', 'a'), msg('a2', 'b')] } as never);
    render(<QueryClientProvider client={new QueryClient()}><Conversation id="s1" onReady={noop} /></QueryClientProvider>);
    await waitFor(() => expect(said()).toEqual(['a before', 'b open']));
  });
});
