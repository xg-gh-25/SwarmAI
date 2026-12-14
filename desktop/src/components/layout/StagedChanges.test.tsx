/**
 * A staged context-file change is decided on its Needs You card (StagedChanges):
 * - the card shows the change and Adopt / Discard, not the chat buttons;
 * - Adopt calls the person-only adopt route for that id, then the queue is read again;
 * - a refused adopt shows the backend's reason; a change that cannot be applied keeps
 *   only Discard and says why;
 * - on the Welcome card the row opens Needs You instead of filling the chat.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import en from '../../i18n/locales/en.json';

vi.mock('react-i18next', () => {
  const look = (key: string) => key.split('.').reduce<unknown>(
    (node, part) => (node as Record<string, unknown> | undefined)?.[part], en) as string | undefined;
  return {
    useTranslation: () => ({
      t: (key: string, o?: Record<string, unknown>) => {
        const raw = (typeof o?.count === 'number' ? look(`${key}_${o.count === 1 ? 'one' : 'other'}`) : undefined)
          ?? look(key) ?? (o?.defaultValue as string | undefined) ?? key;
        return typeof raw === 'string' ? raw.replace(/\{\{(\w+)\}\}/g, (_, n: string) => String(o?.[n] ?? '')) : key;
      },
    }),
  };
});

const fetchAttention = vi.fn();
vi.mock('../../services/attention', async (orig) => ({
  ...(await orig<Record<string, unknown>>()),
  attentionService: { fetchAttention: (...a: unknown[]) => fetchAttention(...a) },
}));
const list = vi.fn();
const adopt = vi.fn();
const discard = vi.fn();
vi.mock('../../services/contextStaging', () => ({
  contextStagingService: {
    list: (...a: unknown[]) => list(...a),
    adopt: (...a: unknown[]) => adopt(...a),
    discard: (...a: unknown[]) => discard(...a),
  },
}));

import { NeedYouContent } from './NeedYouOverlay';
import { NeedsYouRow } from './NeedsYouRow';
import { bodyOf } from './StagedChanges';

const ITEM = {
  id: 'context_staging:TOOLS.md:bbbbbbbbbbbbbbbb', tier: 'review', source: 'context_staging', brain: null,
  title: 'An agent proposed a change to TOOLS.md — adopt or discard it?', summary: 'TOOLS.md · 2 staged changes',
  detail: 'An agent tool call tried to change TOOLS.md.', handler: 'person', since: null, auto: null,
  dispatch: { message: 'show me the staged changes', context: { kind: 'context_staged', file: 'TOOLS.md',
    ids: ['aaaaaaaaaaaaaaaa', 'bbbbbbbbbbbbbbbb'] } },
};
const queue = { items: [ITEM], counts: { blocking: 0, review: 1, person: 1, agent: 0 } };
const change = (id: string, at: string, extra: Record<string, unknown> = {}) => ({
  id, status: 'pending', name: 'TOOLS.md', adoptable: true, why_not_adoptable: null, staged_at: at,
  last_error: null, diff: `Replace:\n--- now\n+++ staged\n@@ -1 +1,2 @@\n keep\n+new line ${id}`, ...extra,
});

const freshQc = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });
const wrap = (qc: QueryClient) => ({ children }: { children: ReactNode }) =>
  <QueryClientProvider client={qc}>{children}</QueryClientProvider>;

beforeEach(() => {
  fetchAttention.mockReset().mockResolvedValue(queue);
  list.mockReset();
  adopt.mockReset().mockResolvedValue(undefined);
  discard.mockReset().mockResolvedValue(undefined);
});

describe('StagedChanges on the Needs You card', () => {
  it('shows each change, newest first, with Adopt and Discard instead of the chat buttons', async () => {
    list.mockResolvedValue([change('aaaaaaaaaaaaaaaa', '2026-12-13T01:00:00Z'), change('bbbbbbbbbbbbbbbb', '2026-12-14T01:00:00Z'),
      change('cccccccccccccccc', '2026-12-14T02:00:00Z', { name: 'USER.md' })]);
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(freshQc()) });
    const blocks = await screen.findAllByTestId('staged-change');
    // only the item's own ids, newest first
    expect(blocks.map((b) => b.getAttribute('data-id'))).toEqual(['bbbbbbbbbbbbbbbb', 'aaaaaaaaaaaaaaaa']);
    expect(blocks[0]).toHaveTextContent('+new line bbbbbbbbbbbbbbbb');
    expect(blocks[0]).toHaveTextContent('1 changed line');
    expect(screen.getAllByTestId('staged-adopt')[0]).toHaveTextContent('Adopt into TOOLS.md');
    expect(screen.queryByTestId('needs-you-send')).toBeNull();
    expect(screen.queryByTestId('needs-you-fill')).toBeNull();
    expect(screen.getByTestId('needs-you-ask')).toHaveTextContent(en.needYou.ask.context_staged);
  });

  it('Adopt calls the adopt route for that id, then the queue is read again', async () => {
    list.mockResolvedValue([change('bbbbbbbbbbbbbbbb', '2026-12-14T01:00:00Z')]);
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(freshQc()) });
    fireEvent.click(await screen.findByTestId('staged-adopt'));
    await waitFor(() => expect(adopt).toHaveBeenCalledWith('bbbbbbbbbbbbbbbb'));
    await waitFor(() => expect(fetchAttention).toHaveBeenCalledTimes(2));
    expect(list).toHaveBeenCalledTimes(2);
    expect(discard).not.toHaveBeenCalled();
  });

  it('a refused adopt shows the reason; nothing else happens', async () => {
    list.mockResolvedValue([change('bbbbbbbbbbbbbbbb', '2026-12-14T01:00:00Z')]);
    adopt.mockRejectedValue(new Error('TOOLS.md changed since this was staged'));
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(freshQc()) });
    fireEvent.click(await screen.findByTestId('staged-adopt'));
    expect(await screen.findByTestId('staged-error')).toHaveTextContent('TOOLS.md changed since this was staged');
    expect(fetchAttention).toHaveBeenCalledTimes(1);
  });

  it('a change that can no longer be applied says why and offers only Discard', async () => {
    list.mockResolvedValue([change('bbbbbbbbbbbbbbbb', '2026-12-14T01:00:00Z',
      { adoptable: false, why_not_adoptable: 'the text it replaces is gone' })]);
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(freshQc()) });
    expect(await screen.findByText('the text it replaces is gone')).toBeInTheDocument();
    expect(screen.queryByTestId('staged-adopt')).toBeNull();
    fireEvent.click(screen.getByTestId('staged-discard'));
    await waitFor(() => expect(discard).toHaveBeenCalledWith('bbbbbbbbbbbbbbbb'));
  });
});

describe('a staged change on the Welcome card', () => {
  it('opens Needs You instead of filling the chat', () => {
    const onFill = vi.fn();
    const seen = vi.fn();
    window.addEventListener('swarm:show-needs-you', seen);
    render(<NeedsYouRow item={ITEM as never} onFill={onFill} onSend={() => {}} />);
    fireEvent.click(screen.getByTestId('needs-you-row-fill'));
    expect(seen).toHaveBeenCalledTimes(1);
    expect(onFill).not.toHaveBeenCalled();
    expect(screen.queryByTestId('needs-you-row-send')).toBeNull();
    window.removeEventListener('swarm:show-needs-you', seen);
  });
});

describe('bodyOf', () => {
  it("drops the diff's headers but keeps a removed line that looks like one", () => {
    expect(bodyOf('Replace:\n--- now\n+++ staged\n@@ -1,2 +1,2 @@\n keep\n--- old rule\n+new\n@@ -9 +9 @@\n+more'))
      .toEqual(['Replace:', ' keep', '--- old rule', '+new', '+more']);
  });
});
