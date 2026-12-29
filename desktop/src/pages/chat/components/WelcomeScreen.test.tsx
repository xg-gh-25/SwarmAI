/**
 * WelcomeScreen.test.tsx — the v2 Welcome screen (design welcome-screen-v2.md).
 *
 * What is tested (acceptance tests, written before the rewrite):
 *   - Brand: logo, the Swarm wordmark and the slogan render.
 *   - One queue: the "Needs you" count is the attention query's blocking+review,
 *     at most 3 rows, and the card reads the shared ['overlay','needs-you'] key.
 *   - Rows: each shows the backend's plain title + summary; clicking the text
 *     fills the chat input with the item's prompt (not sent), ↑ sends it now;
 *     "N more" expands the list in place (bounded height, scrolls inside the
 *     card) and collapses again; "Open all" opens the Needs You page.
 *   - No dead reads: rendering issues no /system/briefing or /ddd/brains request.
 *   - Empty queue shows one calm line; a failed read hides the section.
 *   - Starters: shown to someone with fewer than 5 chats, after the Needs you card; not
 *     from the 5th chat on, nor while the count or the card is loading, nor when the count
 *     could not be read; a click fills the real ChatInput without sending and keeps what
 *     was typed.
 * Methodology: render the real component in a real QueryClientProvider with the
 * attention service and the api client mocked.
 */
import { atAppZoom } from '../../../__tests__/helpers/appZoom';
import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const fetchAttention = vi.fn();
vi.mock('../../../services/attention', async (orig) => ({
  ...(await orig<Record<string, unknown>>()),
  attentionService: { fetchAttention: () => fetchAttention() },
}));

const apiGet = vi.fn(async () => ({ data: {} }));
vi.mock('../../../services/api', () => ({ default: { get: (...a: unknown[]) => apiGet(...a), post: vi.fn() } }));

const dispatchUiCommand = vi.fn(() => true);
vi.mock('../../../utils/uiCommands', () => ({ dispatchUiCommand: (...a: unknown[]) => dispatchUiCommand(...a) }));

// t() returns the key, except this screen's own ui.WelcomeScreen.* text, the starters'
// sentences and the shared row's source label (NeedsYouRow: needYou.source.*), which the app's i18n
// (test-setup) turns into their real English.
vi.mock('react-i18next', async () => {
  const { default: i18n } = await import('../../../i18n');
  const real = (k: string) => k.startsWith('ui.WelcomeScreen.') || k.startsWith('needYou.source.')
    || k.startsWith('chat.welcome.starters.');
  return {
    initReactI18next: { type: '3rdParty', init: () => {} },
    useTranslation: () => ({
      t: (k: string, o?: Record<string, unknown>) => (real(k) ? i18n.t(k, o) : k),
    }),
  };
});

import { WelcomeScreen as WelcomeScreenImpl } from './WelcomeScreen';
import { personCount, useAttentionQueue } from '../../../hooks/useAttentionQueue';
import { flightKeyframes, landedTransform } from './welcomeBee';
import { INJECT_CHAT_INPUT, type InjectChatInputDetail } from '../injectChatInput';
import { ChatInput } from './ChatInput';
import { en, zh } from '../../../i18n/locales';

// Extra props (onFocusClick / onItemClick) are passed on purpose: the old screen
// took them and sent on click; the new one must ignore them.
const WelcomeScreen = WelcomeScreenImpl as React.ComponentType<Record<string, unknown>>;

const item = (i: number, brain: string | null = 'SwarmAI') => ({
  id: `a${i}`, source: 'governance' as const, tier: 'blocking' as const, brain,
  title: `Item ${i}`, summary: `Summary ${i}`, detail: '', dispatch: { message: `Prompt for item ${i}` },
});

let injected: InjectChatInputDetail[] = [];
const onInject = (e: Event) => injected.push((e as CustomEvent<InjectChatInputDetail>).detail);

function renderWelcome(props: Record<string, unknown> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return { qc, ...render(
    <QueryClientProvider client={qc}><WelcomeScreen {...props} /></QueryClientProvider>,
  ) };
}

beforeEach(() => {
  fetchAttention.mockReset(); apiGet.mockClear(); dispatchUiCommand.mockClear();
  injected = []; window.addEventListener(INJECT_CHAT_INPUT, onInject);
});
afterEach(() => { window.removeEventListener(INJECT_CHAT_INPUT, onInject); cleanup(); });

describe('WelcomeScreen v2', () => {
  it('shows the logo, the wordmark and the slogan', () => {
    fetchAttention.mockResolvedValue({ items: [], counts: { blocking: 0, review: 0 } });
    renderWelcome();
    expect(screen.getByAltText('SwarmAI')).toBeTruthy();
    expect(screen.getByTestId('welcome-wordmark').textContent).toBe('Swarm');
    const slogan = screen.getByTestId('welcome-slogan');
    expect(slogan.textContent).toBe('Grow your Brain. Deliver Anything.');
    // the two brand words keep their brand colour
    expect([...slogan.querySelectorAll('.welcome-brand-text')].map((e) => e.textContent)).toEqual(['Brain', 'Anything']);
  });

  it("count = the person's items from the attention query; what Swarm handles itself is left out; at most 3 rows", async () => {
    fetchAttention.mockResolvedValue({
      items: [...[1, 2, 3, 4, 5].map((i) => ({ ...item(i), handler: 'person' })),
        { ...item(6), handler: 'agent' }, { ...item(7), handler: 'agent' }],
      counts: { blocking: 5, review: 2, person: 5, agent: 2 },
    });
    renderWelcome();
    await waitFor(() => expect(screen.getByTestId('welcome-needs-count').textContent).toBe('5'));
    expect(screen.getAllByTestId('welcome-needs-row')).toHaveLength(3);
    expect(screen.getByTestId('welcome-needs-more').textContent).toContain('2');
    fireEvent.click(screen.getByTestId('welcome-needs-more'));
    expect(screen.getAllByTestId('welcome-needs-row')).toHaveLength(5);
  });

  it('Swarm\'s own items (handler agent) are neither counted nor shown', async () => {
    fetchAttention.mockResolvedValue({
      items: [{ ...item(1), handler: 'agent' }, { ...item(2), handler: 'person' }, item(3)],
      counts: { blocking: 3, review: 0, person: 2, agent: 1 },
    });
    renderWelcome();
    await waitFor(() => expect(screen.getByTestId('welcome-needs-count').textContent).toBe('2'));
    const rows = screen.getAllByTestId('welcome-needs-row').map((r) => r.textContent);
    expect(rows).toHaveLength(2);
    expect(rows.join(' ')).not.toContain('Item 1');
  });

  it('reads the shared needs-you query key (one cache with the pill and overlay)', async () => {
    fetchAttention.mockResolvedValue({ items: [item(1)], counts: { blocking: 1, review: 0 } });
    const { qc } = renderWelcome();
    await waitFor(() => expect(screen.getAllByTestId('welcome-needs-row')).toHaveLength(1));
    expect(qc.getQueryData(['overlay', 'needs-you'])).toBeTruthy();
  });

  it('the pill hook and the Welcome card share one request and one number', async () => {
    fetchAttention.mockResolvedValue({ items: [item(1)], counts: { blocking: 4, review: 4, person: 6, agent: 2 } });
    let pillCount = -1;
    function Pill() {
      const { counts } = useAttentionQueue();
      pillCount = counts.person;
      return null;
    }
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><Pill /><WelcomeScreen /></QueryClientProvider>);
    await waitFor(() => expect(screen.getByTestId('welcome-needs-count').textContent).toBe('6'));
    expect(pillCount).toBe(6);
  });

  it("with nothing for the person, Swarm's own items are named, not counted", async () => {
    fetchAttention.mockResolvedValue({ items: [{ ...item(1), handler: 'agent' }], counts: { blocking: 1, review: 0, person: 0, agent: 1 } });
    renderWelcome();
    const line = await screen.findByTestId('welcome-needs-swarm');
    expect(screen.queryByTestId('welcome-needs-count')).toBeNull();
    expect(screen.getByTestId('welcome-needs-empty')).toBeTruthy();
    fireEvent.click(line);
    expect(dispatchUiCommand).toHaveBeenCalledWith('show-needs-you');
    // the badge's own rule: the person's count, else every item not Swarm's
    expect(personCount({ items: [], counts: { blocking: 4, review: 4, person: 6, agent: 2 } })).toBe(6);
    expect(personCount({ items: [{ ...item(1), handler: 'person' }, { ...item(2), handler: 'agent' }],
      counts: { blocking: 2, review: 0 } } as never)).toBe(1);
    expect(fetchAttention).toHaveBeenCalledTimes(1);
  });

  it('a row shows the backend title and summary as-is, with a plain source label', async () => {
    fetchAttention.mockResolvedValue({ items: [item(1)], counts: { blocking: 1, review: 0 } });
    renderWelcome();
    const row = await screen.findByTestId('welcome-needs-row');
    expect(row.textContent).toContain('Item 1');
    expect(row.textContent).toContain('Summary 1');
    expect(row.textContent).toContain('Rule proposal');
  });

  it('clicking a row fills the input with its prompt and does not send', async () => {
    fetchAttention.mockResolvedValue({ items: [item(1)], counts: { blocking: 1, review: 0 } });
    const onFocusClick = vi.fn();
    const onItemClick = vi.fn();
    renderWelcome({ onFocusClick, onItemClick });
    fireEvent.click(await screen.findByTestId('welcome-needs-row-fill'));
    expect(injected).toEqual([{ text: 'Prompt for item 1', focus: true, autoSend: false }]);
    expect(dispatchUiCommand).not.toHaveBeenCalled();
    expect(onFocusClick).not.toHaveBeenCalled();
    expect(onItemClick).not.toHaveBeenCalled();
  });

  it('the ↑ button sends the prompt now', async () => {
    fetchAttention.mockResolvedValue({ items: [item(1)], counts: { blocking: 1, review: 0 } });
    renderWelcome();
    fireEvent.click(await screen.findByTestId('welcome-needs-row-send'));
    expect(injected).toEqual([{ text: 'Prompt for item 1', focus: true, autoSend: true }]);
  });

  it('"N more" expands in place inside a bounded list, and collapses again', async () => {
    fetchAttention.mockResolvedValue({
      items: [1, 2, 3, 4, 5, 6, 7, 8].map((i) => item(i)),
      counts: { blocking: 8, review: 0 },
    });
    renderWelcome();
    await waitFor(() => expect(screen.getAllByTestId('welcome-needs-row')).toHaveLength(3));
    const more = screen.getByTestId('welcome-needs-more');
    expect(more.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(more);
    expect(screen.getAllByTestId('welcome-needs-row')).toHaveLength(8);
    expect(more.getAttribute('aria-expanded')).toBe('true');
    // the expanded list scrolls inside the card instead of growing the page
    expect(screen.getByTestId('welcome-needs-list').className).toMatch(/max-h-\[[^\]]+\].*overflow-y-auto|overflow-y-auto.*max-h-\[[^\]]+\]/);
    fireEvent.click(more);
    expect(screen.getAllByTestId('welcome-needs-row')).toHaveLength(3);
    expect(dispatchUiCommand).not.toHaveBeenCalled();
  });

  it('Open all opens the Needs You page', async () => {
    fetchAttention.mockResolvedValue({ items: [item(1)], counts: { blocking: 1, review: 0 } });
    renderWelcome();
    fireEvent.click(await screen.findByTestId('welcome-needs-open'));
    expect(dispatchUiCommand).toHaveBeenCalledWith('show-needs-you');
    expect(injected).toEqual([]);
  });

  it('issues no /system/briefing or /ddd/brains request', async () => {
    fetchAttention.mockResolvedValue({ items: [item(1)], counts: { blocking: 1, review: 0 } });
    renderWelcome();
    await screen.findByTestId('welcome-needs-row');
    const urls = apiGet.mock.calls.map((c) => String(c[0]));
    expect(urls.filter((u) => /briefing|ddd\/brains/.test(u))).toEqual([]);
  });

  it('an empty queue shows one calm line', async () => {
    fetchAttention.mockResolvedValue({ items: [], counts: { blocking: 0, review: 0 } });
    renderWelcome();
    expect(await screen.findByTestId('welcome-needs-empty')).toBeTruthy();
    expect(screen.queryByTestId('welcome-needs-row')).toBeNull();
  });

  it('a failed read hides the section (the screen still works as a chat start)', async () => {
    fetchAttention.mockRejectedValue(new Error('down'));
    renderWelcome();
    await waitFor(() => expect(fetchAttention).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByTestId('welcome-needs')).toBeNull();
    expect(screen.getByTestId('welcome-wordmark')).toBeTruthy();
  });
});

// ---------------------------------------------------------------------------
// Starters: for someone new. The count is the session list ChatPage loads into the
// ['chatSessions', 'default'] query; the screen only reads that cache.
// ---------------------------------------------------------------------------

describe('WelcomeScreen starters', () => {
  const IDS = ['project', 'document', 'todo'] as const;
  const chats = (n: number) => Array.from({ length: n }, (_, i) => ({ id: `s${i}`, agentId: 'default', title: `Chat ${i}` }));
  const shown = () => screen.queryByTestId('welcome-starters');

  function renderWith(chatCount: number | undefined, extra?: React.ReactNode) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    if (chatCount !== undefined) qc.setQueryData(['chatSessions', 'default'], chats(chatCount));
    return { qc, ...render(<QueryClientProvider client={qc}><WelcomeScreen />{extra}</QueryClientProvider>) };
  }

  beforeEach(() => { fetchAttention.mockResolvedValue({ items: [], counts: { blocking: 0, review: 0 } }); });

  it.each([0, 4])('someone with %i chats sees the three, each a label and the sentence it fills', async (n) => {
    renderWith(n);
    await screen.findByTestId('welcome-starters');
    for (const id of IDS) {
      const { label, text } = en.chat.welcome.starters[id];
      const b = screen.getByTestId(`welcome-starter-${id}`);
      expect(b.tagName).toBe('BUTTON');               // reached with Tab, pressed with Enter
      expect(within(b).getByText(label)).toBeTruthy();
      expect(b.textContent).toContain(text);
    }
  });

  it.each([5, 40])('with %i chats the screen stays calm', async (n) => {
    renderWith(n);
    await screen.findByTestId('welcome-needs-empty');
    expect(shown()).toBeNull();
  });

  it('goes when the 5th chat arrives in the list', async () => {
    const { qc } = renderWith(4);
    await screen.findByTestId('welcome-starters');
    act(() => { qc.setQueryData(['chatSessions', 'default'], chats(5)); });
    await waitFor(() => expect(shown()).toBeNull());
  });

  it('while the count is unknown nothing shows, and the screen does not ask for it', async () => {
    renderWith(undefined);
    await screen.findByTestId('welcome-needs-empty');
    expect(shown()).toBeNull();
    expect(apiGet).not.toHaveBeenCalled();
  });

  it('a count that could not be read shows nothing', async () => {
    const { qc } = renderWith(undefined);
    await act(async () => {
      await qc.prefetchQuery({ queryKey: ['chatSessions', 'default'], queryFn: () => Promise.reject(new Error('down')) });
    });
    await screen.findByTestId('welcome-needs-empty');
    expect(shown()).toBeNull();
  });

  it('come after the Needs you card: not before it has landed, and below it', async () => {
    let land: (v: unknown) => void = () => {};
    fetchAttention.mockReturnValue(new Promise((r) => { land = r; }));
    renderWith(0);
    expect(shown()).toBeNull();
    await act(async () => { land({ items: [item(1)], counts: { blocking: 1, review: 0 } }); });
    const starters = await screen.findByTestId('welcome-starters');
    const card = screen.getByTestId('welcome-needs');
    expect(card.compareDocumentPosition(starters) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('still show when the Needs you read failed', async () => {
    fetchAttention.mockRejectedValue(new Error('down'));
    renderWith(0);
    expect(await screen.findByTestId('welcome-starters')).toBeTruthy();
    expect(screen.queryByTestId('welcome-needs')).toBeNull();
  });

  // The real ChatInput listens: what the click does is read from the box and onSend.
  function Box({ typed, onSend }: { typed: string; onSend: () => void }) {
    const [value, setValue] = React.useState(typed);
    return (
      <ChatInput inputValue={value} onInputChange={setValue} onSend={onSend} onStop={() => {}} isStreaming={false}
        selectedAgentId="default" attachments={[]} onAddFiles={() => {}} onRemoveFile={() => {}}
        isProcessingFiles={false} fileError={null} canAddMore isExpanded={false} onExpandedChange={() => {}} />
    );
  }

  it.each(IDS)('%s: a click fills the input and sends nothing', async (id) => {
    const onSend = vi.fn();
    renderWith(0, <Box typed="" onSend={onSend} />);
    fireEvent.click(await screen.findByTestId(`welcome-starter-${id}`));
    const box = screen.getByTestId('chat-input') as HTMLTextAreaElement;
    expect(box.value).toBe(en.chat.welcome.starters[id].text);
    await waitFor(() => expect(document.activeElement).toBe(box));
    expect(onSend).not.toHaveBeenCalled();
    expect(injected.map((d) => d.outcome)).toEqual(['filled']);
  });

  it('what was already typed is kept', async () => {
    const onSend = vi.fn();
    renderWith(0, <Box typed="my own words" onSend={onSend} />);
    fireEvent.click(await screen.findByTestId('welcome-starter-document'));
    expect((screen.getByTestId('chat-input') as HTMLTextAreaElement).value)
      .toBe(`my own words\n\n${en.chat.welcome.starters.document.text}`);
    expect(onSend).not.toHaveBeenCalled();
  });

  it('each sentence ends where the person completes it, in English and Chinese', () => {
    for (const id of IDS) {
      expect(en.chat.welcome.starters[id].text).toMatch(/: $/);
      expect(zh.chat.welcome.starters[id].text).toMatch(/：$/);
    }
  });
});

// ---------------------------------------------------------------------------
// The bee: flies in once (3.6s), lands on the logo; hovering the landed logo
// sends it on one 2.6s lap. Reduced motion / no WAAPI / a hidden tab: it just
// sits on the landing spot and nothing animates.
// ---------------------------------------------------------------------------

describe('WelcomeScreen bee', () => {
  type FakeAnim = { cancel: ReturnType<typeof vi.fn>; onfinish: (() => void) | null };
  let anims: Array<{ frames: Keyframe[]; opts: KeyframeAnimationOptions; a: FakeAnim }>;
  const origAnimate = (HTMLElement.prototype as { animate?: unknown }).animate;
  const origRect = HTMLElement.prototype.getBoundingClientRect;
  const origMatch = window.matchMedia;

  function useAnimate(width = 800) {
    anims = [];
    (HTMLElement.prototype as { animate?: unknown }).animate = function (frames: Keyframe[], opts: KeyframeAnimationOptions) {
      const a: FakeAnim = { cancel: vi.fn(), onfinish: null };
      anims.push({ frames, opts, a });
      return a;
    };
    HTMLElement.prototype.getBoundingClientRect = () =>
      ({ left: 0, top: 0, width, height: 600, right: width, bottom: 600, x: 0, y: 0, toJSON: () => ({}) }) as DOMRect;
  }
  function reducedMotion(on: boolean) {
    window.matchMedia = ((q: string) => ({
      matches: on && q.includes('reduce'), media: q,
      addEventListener: () => {}, removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia;
  }

  beforeEach(() => {
    fetchAttention.mockResolvedValue({ items: [], counts: { blocking: 0, review: 0 } });
    reducedMotion(false);
  });
  afterEach(() => {
    (HTMLElement.prototype as { animate?: unknown }).animate = origAnimate;
    HTMLElement.prototype.getBoundingClientRect = origRect;
    window.matchMedia = origMatch;
  });

  const bee = () => screen.getByTestId('welcome-bee');

  it('flies in once on mount (3.6s) and ends exactly on the landing spot', async () => {
    useAnimate();
    renderWelcome();
    expect(anims).toHaveLength(1);
    expect(anims[0].opts.duration).toBe(3600);
    expect(anims[0].frames[anims[0].frames.length - 1].transform).toBe(landedTransform);
    expect(bee().className).toContain('welcome-bee--flying');
    act(() => anims[0].a.onfinish?.());
    expect(bee().className).toContain('welcome-bee--landed');
    expect(bee().className).not.toContain('welcome-bee--flying');
  });

  it('at an app zoom it still starts just past the left edge of the screen', () => {
    const back = atAppZoom(1.25);
    useAnimate();
    HTMLElement.prototype.getBoundingClientRect = function (this: HTMLElement) {
      const [left, top] = this.dataset.testid === 'welcome-logo' ? [500, 300] : [0, 50];
      const width = this === document.documentElement ? window.innerWidth : 800;
      return { left, top, width, height: 600, right: left + width, bottom: top + 600, x: left, y: top, toJSON: () => ({}) } as DOMRect;
    };
    renderWelcome();
    expect(anims[0].frames[0].transform).toBe(flightKeyframes('in', { x: -400 - 40, y: -200 + 40 })[0].transform);
    back();
  });

  it('hovering the landed logo sends it on one 2.6s lap; hovering mid-flight does not', () => {
    useAnimate();
    renderWelcome();
    fireEvent.mouseEnter(screen.getByTestId('welcome-logo'));
    expect(anims).toHaveLength(1);                     // still flying in: ignored
    act(() => anims[0].a.onfinish?.());
    fireEvent.mouseEnter(screen.getByTestId('welcome-logo'));
    expect(anims).toHaveLength(2);
    expect(anims[1].opts.duration).toBe(2600);
    expect(anims[1].frames[0].transform).toBe(landedTransform);
  });

  it('reduced motion: no flight, no lap, the bee sits on the logo', () => {
    useAnimate();
    reducedMotion(true);
    renderWelcome();
    fireEvent.mouseEnter(screen.getByTestId('welcome-logo'));
    expect(anims).toHaveLength(0);
    expect(bee().className).toContain('welcome-bee--landed');
  });

  it('a hidden tab (zero width) does not fly; it is already landed when shown', () => {
    useAnimate(0);
    renderWelcome();
    expect(anims).toHaveLength(0);
    expect(bee().className).toContain('welcome-bee--landed');
  });

  it('without Web Animations (jsdom) the bee renders landed and nothing throws', () => {
    (HTMLElement.prototype as { animate?: unknown }).animate = undefined;
    renderWelcome();
    expect(bee().className).toContain('welcome-bee--landed');
  });

  it('unmounting mid-flight cancels the animation', () => {
    useAnimate();
    const { unmount } = renderWelcome();
    unmount();
    expect(anims[0].a.cancel).toHaveBeenCalled();
  });
});
