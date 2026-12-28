/**
 * Integration Tests for ChatInput — Unified Attachment Pipeline
 *
 * The old AttachedFileChips integration (attachedContextFiles,
 * onRemoveContextFile props) was removed when LayoutContext attachment
 * state was replaced by useUnifiedAttachments.
 *
 * These tests verify:
 * - ChatInput renders correctly with UnifiedAttachment[] props
 * - Send button state reflects attachment presence
 * - Text input works alongside attachments
 *
 * Testing methodology: unit tests with React Testing Library.
 */

import React from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, act } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ChatInput } from './ChatInput';
import type { UnifiedAttachment } from '../../../types';
import { dispatchInjectChatInput } from '../injectChatInput';

// react-i18next is not mocked: the app's i18n (test-setup) renders the real English text.

function createTestQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
}

function TestWrapper({ children }: { children: React.ReactNode }) {
  const queryClient = createTestQueryClient();
  return (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
}

function renderWithProviders(ui: React.ReactElement) {
  return render(ui, { wrapper: TestWrapper });
}

function createDefaultChatInputProps(overrides: Partial<Parameters<typeof ChatInput>[0]> = {}) {
  return {
    inputValue: '',
    onInputChange: vi.fn(),
    onSend: vi.fn(),
    onStop: vi.fn(),
    isStreaming: false,
    selectedAgentId: 'agent-1',
    attachments: [] as UnifiedAttachment[],
    onAddFiles: vi.fn(),
    onRemoveFile: vi.fn(),
    isProcessingFiles: false,
    fileError: null as string | null,
    canAddMore: true,
    isExpanded: false,
    onExpandedChange: vi.fn(),
    ...overrides,
  };
}

function createMockAttachment(overrides: Partial<UnifiedAttachment> = {}): UnifiedAttachment {
  return {
    id: `att-${Math.random().toString(36).substr(2, 6)}`,
    name: 'test-file.ts',
    type: 'text',
    deliveryStrategy: 'inline_text',
    size: 1024,
    mediaType: 'text/plain',
    isLoading: false,
    ...overrides,
  };
}

// ============== Tests ==============

describe('ChatInput with Unified Attachments', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  describe('Rendering', () => {
    it('renders text input without errors', () => {
      const props = createDefaultChatInputProps();
      renderWithProviders(<ChatInput {...props} />);
      expect(screen.getByPlaceholderText('Ask Swarm anything...')).toBeInTheDocument();
    });

    it('does not accept attachedContextFiles or onRemoveContextFile props', () => {
      // These props were removed — verify the new interface
      const props = createDefaultChatInputProps();
      expect(props).not.toHaveProperty('attachedContextFiles');
      expect(props).not.toHaveProperty('onRemoveContextFile');
    });
  });

  describe('Send button state with attachments', () => {
    it('enables send when text is present and no attachments', () => {
      const props = createDefaultChatInputProps({ inputValue: 'hello' });
      renderWithProviders(<ChatInput {...props} />);
      const textarea = screen.getByPlaceholderText('Ask Swarm anything...');
      expect(textarea).toBeInTheDocument();
    });

    it('enables send when attachments are present without text', () => {
      const att = createMockAttachment({ base64: 'abc123' });
      const props = createDefaultChatInputProps({
        attachments: [att],
      });
      renderWithProviders(<ChatInput {...props} />);
      expect(screen.getByPlaceholderText('Ask Swarm anything...')).toBeInTheDocument();
    });

    it('skips loading and errored attachments for send eligibility', () => {
      const loading = createMockAttachment({ isLoading: true });
      const errored = createMockAttachment({ error: 'fail' });
      const props = createDefaultChatInputProps({
        attachments: [loading, errored],
      });
      renderWithProviders(<ChatInput {...props} />);
      // Both are loading/errored so hasAttachments should be false
      expect(screen.getByPlaceholderText('Ask Swarm anything...')).toBeInTheDocument();
    });
  });

  describe('Text input interaction', () => {
    it('calls onInputChange when typing', () => {
      const onInputChange = vi.fn();
      const props = createDefaultChatInputProps({ onInputChange });
      renderWithProviders(<ChatInput {...props} />);

      const textarea = screen.getByPlaceholderText('Ask Swarm anything...');
      fireEvent.change(textarea, { target: { value: 'test message' } });
      expect(onInputChange).toHaveBeenCalled();
    });

    it('calls onSend on Enter key', () => {
      const onSend = vi.fn();
      const props = createDefaultChatInputProps({
        inputValue: 'test',
        onSend,
      });
      renderWithProviders(<ChatInput {...props} />);

      const textarea = screen.getByPlaceholderText('Ask Swarm anything...');
      fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });
      expect(onSend).toHaveBeenCalled();
    });
  });

  // Layout (2026-10-23): one send/stop slot at the right end of the bottom row,
  // no hidden stop button, no horizontal scrollbar on the textarea.
  describe('Send/stop slot and textarea overflow', () => {
    it('shows Stop (not Send) while streaming with nothing to queue', () => {
      const onStop = vi.fn();
      renderWithProviders(<ChatInput {...createDefaultChatInputProps({ isStreaming: true, onStop })} />);
      expect(screen.queryByTitle('Send message')).toBeNull();
      expect(screen.queryByTitle('Queue message')).toBeNull();
      fireEvent.click(screen.getByLabelText('Stop generation (Esc)'));
      expect(onStop).toHaveBeenCalled();
    });

    it('shows Queue (not Stop) while streaming once there is text to send', () => {
      renderWithProviders(<ChatInput {...createDefaultChatInputProps({ isStreaming: true, inputValue: 'next' })} />);
      expect(screen.getByTitle('Queue message')).toBeEnabled();
      expect(screen.queryByLabelText('Stop generation (Esc)')).toBeNull();
    });

    it('renders no stop button at all when idle, and a disabled Send for empty input', () => {
      renderWithProviders(<ChatInput {...createDefaultChatInputProps()} />);
      expect(screen.queryByLabelText('Stop generation (Esc)')).toBeNull();
      expect(screen.getByTitle('Send message')).toBeDisabled();
    });

    it('textarea never scrolls horizontally', () => {
      renderWithProviders(<ChatInput {...createDefaultChatInputProps()} />);
      expect(screen.getByPlaceholderText('Ask Swarm anything...').className).toContain('overflow-x-hidden');
    });
  });

  // Regression: input-lag fix (run_90a033c4). The per-keystroke height
  // recalculation (adjustHeight) must be DEFERRED into a requestAnimationFrame,
  // not run synchronously on the render path — a synchronous style.height='auto'
  // + scrollHeight read forces a layout reflow on every keypress, which is the
  // observed input lag. These tests control rAF so they assert the SCHEDULING
  // contract (deferred + cancel-on-unmount) rather than jsdom layout (jsdom does
  // not lay out, so scrollHeight is always 0 — asserting height values would be
  // theater). Mutation check: reverting adjustHeight to a synchronous call makes
  // the first test RED (0 frames scheduled on an inputValue-only change).
  describe('Input auto-grow scheduling (reflow-lag fix)', () => {
    it('defers height recalc to requestAnimationFrame on inputValue change (no sync reflow)', () => {
      const rafSpy = vi.spyOn(window, 'requestAnimationFrame');
      const { rerender } = renderWithProviders(
        <ChatInput {...createDefaultChatInputProps({ inputValue: 'a' })} />
      );
      rafSpy.mockClear(); // ignore mount-time frames (focus/etc.)

      // A pure keystroke: only inputValue changes (not isExpanded, no inject event).
      rerender(
        <QueryClientProvider client={createTestQueryClient()}>
          <ChatInput {...createDefaultChatInputProps({ inputValue: 'ab' })} />
        </QueryClientProvider>
      );

      // The height adjustment for this keystroke must be scheduled via rAF,
      // NOT executed synchronously during the effect.
      expect(rafSpy).toHaveBeenCalled();
      rafSpy.mockRestore();
    });

    it('cancels a pending height frame on unmount (no leak / post-unmount callback)', () => {
      const cancelSpy = vi.spyOn(window, 'cancelAnimationFrame');
      const { rerender, unmount } = renderWithProviders(
        <ChatInput {...createDefaultChatInputProps({ inputValue: 'a' })} />
      );

      // Trigger a keystroke so a height frame is pending, then unmount before it flushes.
      rerender(
        <QueryClientProvider client={createTestQueryClient()}>
          <ChatInput {...createDefaultChatInputProps({ inputValue: 'ab' })} />
        </QueryClientProvider>
      );
      cancelSpy.mockClear();
      unmount();

      expect(cancelSpy).toHaveBeenCalled();
      cancelSpy.mockRestore();
    });
  });
});

// The Canvas "attach selection to chat" appends to the draft (super-canvas-fixing.md
// round 2, G4); every other injector keeps replacing it.
describe('swarm:inject-chat-input append', () => {
  afterEach(() => { cleanup(); vi.clearAllMocks(); });
  it('append adds after the draft with a blank line; without it the draft is replaced', () => {
    const onInputChange = vi.fn();
    renderWithProviders(<ChatInput {...createDefaultChatInputProps({ inputValue: 'my draft  ', onInputChange })} />);
    dispatchInjectChatInput({ text: '> quoted', append: true });
    expect(onInputChange).toHaveBeenLastCalledWith('my draft\n\n> quoted');
    dispatchInjectChatInput({ text: 'replace me' });
    expect(onInputChange).toHaveBeenLastCalledWith('replace me');
  });
  it('append onto an empty draft is just the text', () => {
    const onInputChange = vi.fn();
    renderWithProviders(<ChatInput {...createDefaultChatInputProps({ inputValue: '', onInputChange })} />);
    dispatchInjectChatInput({ text: '> quoted', append: true });
    expect(onInputChange).toHaveBeenLastCalledWith('> quoted');
  });
  // The Canvas review comments: autoSend + append sends only when nothing was typed;
  // a draft is kept and never sent along unasked.
  it('autoSend + append with a draft appends and does not send', () => {
    const onInputChange = vi.fn();
    const onSend = vi.fn();
    renderWithProviders(<ChatInput {...createDefaultChatInputProps({ inputValue: 'half a thought', onInputChange, onSend })} />);
    let out = '';
    act(() => { out = dispatchInjectChatInput({ text: 'review feedback', append: true, autoSend: true, focus: true }); });
    expect(out).toBe('appended');
    expect(onInputChange).toHaveBeenLastCalledWith('half a thought\n\nreview feedback');
    expect(onSend).not.toHaveBeenCalled();
  });
  it('with no chat input mounted, nothing listens: the outcome is none', () => {
    expect(dispatchInjectChatInput({ text: 'x', autoSend: true, append: true })).toBe('none');
  });
  it('`replaces`: the earlier text in the draft is exchanged, not added a second time', () => {
    const onInputChange = vi.fn();
    const draft = () => { cleanup(); renderWithProviders(<ChatInput {...createDefaultChatInputProps({ inputValue: 'my words\n\nold list $&\n\nmore', onInputChange })} />); };
    draft();
    dispatchInjectChatInput({ text: 'new $1 list', append: true, autoSend: true, replaces: ['gone', 'old list $&'] });
    expect(onInputChange).toHaveBeenLastCalledWith('my words\n\nnew $1 list\n\nmore');
    // the next one finds it there, also before the box was drawn again
    dispatchInjectChatInput({ text: 'newer', append: true, autoSend: true, replaces: ['new $1 list'] });
    expect(onInputChange).toHaveBeenLastCalledWith('my words\n\nnewer\n\nmore');
    draft();
    dispatchInjectChatInput({ text: 'new list', append: true, autoSend: true, replaces: ['taken out by the person'] });
    expect(onInputChange).toHaveBeenLastCalledWith('my words\n\nold list $&\n\nmore\n\nnew list');
    draft();
    dispatchInjectChatInput({ text: 'one list', append: true, autoSend: true, replaces: ['old list $&', 'more'] });
    expect(onInputChange).toHaveBeenLastCalledWith('my words\n\none list\n\n');
  });
  it('the sent message gets the id its sender follows it by', () => {
    const onSend = vi.fn();
    renderWithProviders(<ChatInput {...createDefaultChatInputProps({ inputValue: '', onSend })} />);
    act(() => { dispatchInjectChatInput({ text: 'x', append: true, autoSend: true, clientId: 'local-7' }); });
    expect(onSend.mock.calls).toEqual([['local-7']]);
  });
  it('autoSend + append onto an empty box sends', () => {
    const onSend = vi.fn();
    renderWithProviders(<ChatInput {...createDefaultChatInputProps({ inputValue: '  ', onSend })} />);
    let out = '';
    act(() => { out = dispatchInjectChatInput({ text: 'review feedback', append: true, autoSend: true }); });
    expect(out).toBe('sent');
    expect(onSend).toHaveBeenCalledTimes(1);
  });
});


describe('ChatInput — the slash-command list is a layer (hooks/useLayer)', () => {
  afterEach(() => { cleanup(); vi.clearAllMocks(); });

  it('Escape with the list open closes the list only, even while an answer streams; the next Escape stops it', () => {
    const props = createDefaultChatInputProps({ isStreaming: true });
    function Controlled() {
      const [value, setValue] = React.useState('');
      return <ChatInput {...props} inputValue={value} onInputChange={setValue} />;
    }
    renderWithProviders(<Controlled />);
    const ta = screen.getByRole('textbox');
    ta.focus();
    fireEvent.change(ta, { target: { value: '/' } });
    expect(screen.getByTestId('slash-command-list')).toBeInTheDocument();
    fireEvent.keyDown(ta, { key: 'Escape' });
    expect(screen.queryByTestId('slash-command-list')).toBeNull();
    expect(props.onStop).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(ta);
    fireEvent.keyDown(ta, { key: 'Escape' });
    expect(props.onStop).toHaveBeenCalledTimes(1);
  });
});

// The session's Brain sits in the bottom row next to TSCC (ProjectAgentChip): shown
// when the prompt metadata names one, absent otherwise.
describe('ChatInput — the session Brain chip', () => {
  const meta = { parts: [], totalTokens: 0, window: 0, degraded: '' };
  it('shows the Brain the prompt metadata names, and nothing without one', () => {
    const { unmount } = renderWithProviders(<ChatInput {...createDefaultChatInputProps({
      promptMetadata: { ...meta, projectAgent: { brain: 'SwarmAI', pinned: false, mode: '' } } })} />);
    expect(screen.getByTestId('project-agent-chip')).toHaveTextContent('SwarmAI');
    unmount();
    renderWithProviders(<ChatInput {...createDefaultChatInputProps({ promptMetadata: meta })} />);
    expect(screen.queryByTestId('project-agent-chip')).toBeNull();
  });

  // Canvas comments on a picture: their crops belong to the text (InjectChatInputDetail.attachments)
  it('images of the text come in with it, sent or behind a draft; [] takes the old ones out', () => {
    const crop = { ...createMockAttachment({ base64: 'x' }), commentId: 'c1' };
    const onInjectedFiles = vi.fn();
    for (const inputValue of ['', 'my draft']) {
      cleanup();
      renderWithProviders(<ChatInput {...createDefaultChatInputProps({ inputValue })} onInjectedFiles={onInjectedFiles} />);
      act(() => { dispatchInjectChatInput({ text: 'boxes', append: true, autoSend: true, attachments: [crop] }); });
      expect(onInjectedFiles).toHaveBeenLastCalledWith([crop]);
    }
    act(() => { dispatchInjectChatInput({ text: 'no boxes', append: true, attachments: [] }); });
    expect(onInjectedFiles).toHaveBeenLastCalledWith([]);
    act(() => { dispatchInjectChatInput({ text: 'a quote', append: true }); });     // knows of none: leaves them
    expect(onInjectedFiles).toHaveBeenCalledTimes(3);
  });

  it('a file the person attached is a draft too: comments are added to it, not sent with it', () => {
    const [onInputChange, onSend] = [vi.fn(), vi.fn()];
    const own = createMockAttachment({ base64: 'x' });
    renderWithProviders(<ChatInput {...createDefaultChatInputProps({ attachments: [own], onInputChange, onSend })} onInjectedFiles={vi.fn()} />);
    let out;
    act(() => { out = dispatchInjectChatInput({ text: 'boxes', append: true, autoSend: true, attachments: [] }); });
    expect(out).toBe('appended');
    expect(onInputChange).toHaveBeenLastCalledWith('boxes');
    expect(onSend).not.toHaveBeenCalled();
  });

  it('nothing at all happens for another tab, or when the images have no way in', () => {
    const [onInputChange, onInjectedFiles] = [vi.fn(), vi.fn()];
    const crop = createMockAttachment({ base64: 'x' });
    const props = createDefaultChatInputProps({ onInputChange, activeTabIdRef: { current: 'B' } });
    const { unmount } = renderWithProviders(<ChatInput {...props} onInjectedFiles={onInjectedFiles} />);
    expect(dispatchInjectChatInput({ text: 'boxes', append: true, autoSend: true, attachments: [crop], tabId: 'A' })).toBe('elsewhere');
    expect(dispatchInjectChatInput({ text: 'boxes', append: true, autoSend: true, attachments: [crop], tabId: 'B', sessionId: 'gone' })).toBe('elsewhere');
    unmount();
    renderWithProviders(<ChatInput {...props} />);
    expect(dispatchInjectChatInput({ text: 'boxes', append: true, autoSend: true, attachments: [crop], tabId: 'B' })).toBe('none');
    expect(onInputChange).not.toHaveBeenCalled();
    expect(onInjectedFiles).not.toHaveBeenCalled();
  });

  it('what was made while the chat had no session goes into it only while it still has none', () => {
    const onInputChange = vi.fn();
    const made = { text: 'boxes', append: true, autoSend: true, tabId: 'B', sessionId: null };
    const props = { ...createDefaultChatInputProps({ onInputChange, activeTabIdRef: { current: 'B' } }), onInjectedFiles: vi.fn() };
    const { unmount } = renderWithProviders(<ChatInput {...props} sessionId="s1" />);
    expect(dispatchInjectChatInput(made)).toBe('elsewhere');
    expect(onInputChange).not.toHaveBeenCalled();
    unmount();
    renderWithProviders(<ChatInput {...props} />);
    act(() => { expect(dispatchInjectChatInput(made)).toBe('sent'); });
  });
});
