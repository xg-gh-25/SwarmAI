import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import * as fc from 'fast-check';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { render, screen, act, cleanup } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { ThemeProvider } from '../../contexts/ThemeContext';
import { ToastProvider } from '../../contexts/ToastContext';
import ThreeColumnLayout from './ThreeColumnLayout';
import { LAYOUT_CONSTANTS } from '../../contexts/LayoutContext';

// ============== Test Setup ==============

// Mock global fetch to prevent jsdom/undici compatibility issues
const mockFetch = vi.fn().mockResolvedValue({
  ok: true,
  json: () => Promise.resolve({}),
  text: () => Promise.resolve(''),
});
vi.stubGlobal('fetch', mockFetch);

// Mock XMLHttpRequest to prevent jsdom/undici compatibility issues
vi.stubGlobal('XMLHttpRequest', vi.fn().mockImplementation(() => ({
  open: vi.fn(),
  send: vi.fn(),
  setRequestHeader: vi.fn(),
  addEventListener: vi.fn(),
  removeEventListener: vi.fn(),
  abort: vi.fn(),
  readyState: 4,
  status: 200,
  response: '{}',
  responseText: '{}',
})));

// The Hive nav card is desktop-only (isDesktop() gate). jsdom's isDesktop() is false,
// which would hide nav-hive and break the expectedNavOrder assertion — force desktop.
vi.mock('../../services/tauri', async () => {
  const actual = await vi.importActual<typeof import('../../services/tauri')>('../../services/tauri');
  return { ...actual, isDesktop: () => true };
});

// Settings + OS Eval migrated to the OverlayHost registry (M3-tail) — render via
// overlaySurfaces (SettingsPage / EvalOverlay). Mock the heavy page content.
vi.mock('../../pages/SettingsPage', () => ({
  default: () => <div data-testid="settings-page" />,
}));
vi.mock('../../pages/eval/EvalOverlay', () => ({
  default: () => <div data-testid="eval-dashboard" />,
}));

// swarmWorkspacesService removed — singleton workspace model (task 12.9)

// Mock services used by modal pages to avoid API calls
// the Bots nav badge reads the Bots list (navBadges): answered at once, so no read of the
// lazily loaded Bots service is left running when the file's environment closes
vi.mock('../../services/bots', () => ({ botsService: { list: async () => [], attentionCounts: async () => [] } }));
vi.mock('../../services/skills', () => ({
  skillsService: {
    list: vi.fn().mockResolvedValue([]),
    sync: vi.fn().mockResolvedValue({ added: 0, updated: 0, removed: 0 }),
  },
}));

vi.mock('../../services/mcpConfig', () => ({
  mcpConfigService: {
    listAll: vi.fn().mockResolvedValue([]),
  },
}));

vi.mock('../../services/agents', () => ({
  agentsService: {
    list: vi.fn().mockResolvedValue([]),
    getDefault: vi.fn().mockResolvedValue({ id: 'default', name: 'Default Agent' }),
  },
}));

vi.mock('../../services/settings', () => ({
  settingsService: {
    getAPIConfiguration: vi.fn().mockResolvedValue({ models: [] }),
    getSettings: vi.fn().mockResolvedValue({}),
  },
}));

// Mock localStorage for testing
class MockLocalStorage {
  private store: Map<string, string> = new Map();

  getItem(key: string): string | null {
    return this.store.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    this.store.set(key, value);
  }

  removeItem(key: string): void {
    this.store.delete(key);
  }

  clear(): void {
    this.store.clear();
  }

  get length(): number {
    return this.store.size;
  }

  key(index: number): string | null {
    const keys = Array.from(this.store.keys());
    return keys[index] ?? null;
  }
}

// Store original values
let originalLocalStorage: Storage;
let mockStorage: MockLocalStorage;
let originalInnerWidth: number;

// Mock Tauri window API
vi.mock('@tauri-apps/api/window', () => ({
  getCurrentWindow: () => ({
    startDragging: vi.fn().mockResolvedValue(undefined),
  }),
}));

// Mock window.matchMedia for ThemeProvider
Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: vi.fn().mockImplementation((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })),
});

// ============== Helper Functions ==============

/**
 * Simulates a window resize event
 */
function simulateWindowResize(width: number): void {
  Object.defineProperty(window, 'innerWidth', {
    value: width,
    writable: true,
    configurable: true,
  });
  
  // Dispatch resize event
  window.dispatchEvent(new Event('resize'));
}

/**
 * Verifies the layout structure is present and correctly ordered.
 *
 * A10 redesign (run_1aab916c): the WorkspaceExplorer is no longer an always-on
 * middle column — it opens on demand as the SwarmWS fullscreen overlay. So the
 * main flex row is now TWO columns: LeftSidebar (ASIDE) -> MainChatPanel (MAIN).
 * `explorerColumnPresent` verifies the OLD column is GONE from the main row
 * (should always be false now); the explorer lives in an overlay instead.
 */
function verifyLayoutStructure(): {
  hasLeftSidebar: boolean;
  explorerColumnPresent: boolean;
  hasMainChatPanel: boolean;
  isCorrectlyOrdered: boolean;
} {
  // Find the main layout container (flex row holding the columns)
  const layoutContainer = document.querySelector('[data-testid="left-sidebar"]')?.parentElement;

  if (!layoutContainer) {
    return {
      hasLeftSidebar: false,
      explorerColumnPresent: false,
      hasMainChatPanel: false,
      isCorrectlyOrdered: false,
    };
  }

  // the light strand (SwarmFlow) is drawn over the row, absolute: not a column
  const children = Array.from(layoutContainer.children).filter((c) => c.tagName !== 'svg');

  // Left Sidebar should be first child (aside element with fixed width)
  const leftSidebar = children[0] as HTMLElement;
  const hasLeftSidebar = leftSidebar?.tagName === 'ASIDE' &&
    leftSidebar.style.width === `${LAYOUT_CONSTANTS.LEFT_SIDEBAR_WIDTH}px`;

  // The old explorer column (a border-r DIV sibling) must NOT be in the main row.
  const explorerColumnPresent = children.some(
    (c) => c.tagName === 'DIV' && c.getAttribute('data-testid') === 'workspace-explorer',
  );

  // Main Chat Panel is the SECOND column's first part; the terminal is under it there, so
  // it never stands under the nav.
  const mainChatPanel = children[1]?.firstElementChild as HTMLElement | undefined;
  const hasMainChatPanel = mainChatPanel?.classList.contains('app-main') ?? false;

  // Correct ordering (2-col): LeftSidebar -> MainChatPanel, no explorer column.
  const isCorrectlyOrdered = hasLeftSidebar && hasMainChatPanel && !explorerColumnPresent;

  return {
    hasLeftSidebar,
    explorerColumnPresent,
    hasMainChatPanel,
    isCorrectlyOrdered,
  };
}

/**
 * Helper to render component with proper cleanup for property tests
 */
function renderWithCleanup(children: React.ReactNode) {
  cleanup(); // Ensure clean state before render
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        gcTime: 0,
      },
    },
  });
  return render(
    <ThemeProvider>
      <MemoryRouter>
        <QueryClientProvider client={queryClient}>
          <ToastProvider>
            <ThreeColumnLayout>
              {children}
            </ThreeColumnLayout>
          </ToastProvider>
        </QueryClientProvider>
      </MemoryRouter>
    </ThemeProvider>
  );
}

// ============== Property-Based Tests ==============

describe('ThreeColumnLayout - Property-Based Tests', () => {
  beforeEach(() => {
    // Save original localStorage and replace with mock
    originalLocalStorage = window.localStorage;
    mockStorage = new MockLocalStorage();
    Object.defineProperty(window, 'localStorage', {
      value: mockStorage,
      writable: true,
      configurable: true,
    });

    // Save original innerWidth
    originalInnerWidth = window.innerWidth;
    
    // Set initial window width to a wide value
    Object.defineProperty(window, 'innerWidth', {
      value: 1200,
      writable: true,
      configurable: true,
    });
  });

  afterEach(() => {
    // Restore original localStorage
    Object.defineProperty(window, 'localStorage', {
      value: originalLocalStorage,
      writable: true,
      configurable: true,
    });
    mockStorage.clear();

    // Restore original innerWidth
    Object.defineProperty(window, 'innerWidth', {
      value: originalInnerWidth,
      writable: true,
      configurable: true,
    });

    // Cleanup rendered components
    cleanup();
  });

  /**
   * Property 1: Layout Structure Maintained on Resize
   * **Feature: three-column-layout, Property 1: Layout Structure Maintained on Resize**
   * **Validates: Requirements 1.5**
   */
  describe('Feature: three-column-layout, Property 1: Layout Structure Maintained on Resize', () => {
    const validWindowWidthArb = fc.integer({ min: 320, max: 2000 });
    const wideWindowWidthArb = fc.integer({ min: 769, max: 2000 });
    const narrowWindowWidthArb = fc.integer({ min: 320, max: 767 }); // < 768 triggers collapse

    it('should maintain three-column structure for any valid window width', () => {
      fc.assert(
        fc.property(validWindowWidthArb, (windowWidth) => {
          mockStorage.clear();
          
          Object.defineProperty(window, 'innerWidth', {
            value: windowWidth,
            writable: true,
            configurable: true,
          });

          const { unmount } = renderWithCleanup(
            <div data-testid="chat-content">Chat Content</div>
          );

          const structure = verifyLayoutStructure();
          expect(structure.hasLeftSidebar).toBe(true);
          expect(structure.explorerColumnPresent).toBe(false);
          expect(structure.hasMainChatPanel).toBe(true);
          expect(structure.isCorrectlyOrdered).toBe(true);

          unmount();
        }),
        { numRuns: 30 }  // Heavy render — 100 runs exceeds timeout under parallel execution
      );
    });

    it('should maintain layout structure after resize from any width to any other valid width', () => {
      fc.assert(
        fc.property(validWindowWidthArb, validWindowWidthArb, (initialWidth, targetWidth) => {
          mockStorage.clear();

          Object.defineProperty(window, 'innerWidth', {
            value: initialWidth,
            writable: true,
            configurable: true,
          });

          const { unmount } = renderWithCleanup(
            <div data-testid="chat-content">Chat Content</div>
          );

          act(() => {
            simulateWindowResize(targetWidth);
          });

          const structure = verifyLayoutStructure();
          expect(structure.hasLeftSidebar).toBe(true);
          expect(structure.explorerColumnPresent).toBe(false);
          expect(structure.hasMainChatPanel).toBe(true);
          expect(structure.isCorrectlyOrdered).toBe(true);

          unmount();
        }),
        { numRuns: 30 }
      );
    });

    it('should auto-collapse workspace explorer when width falls below 768px', () => {
      fc.assert(
        fc.property(narrowWindowWidthArb, (narrowWidth) => {
          mockStorage.clear();

          Object.defineProperty(window, 'innerWidth', {
            value: 1200,
            writable: true,
            configurable: true,
          });

          const { unmount } = renderWithCleanup(
            <div data-testid="chat-content">Chat Content</div>
          );

          // A10 redesign: the explorer is no longer a column that collapses on
          // narrow width — it's an on-demand overlay. The invariant is now that
          // resizing to a narrow width keeps the stable 2-column layout with NO
          // explorer column at any width.
          let structure = verifyLayoutStructure();
          expect(structure.explorerColumnPresent).toBe(false);

          act(() => {
            simulateWindowResize(narrowWidth);
          });

          structure = verifyLayoutStructure();
          expect(structure.hasLeftSidebar).toBe(true);
          expect(structure.explorerColumnPresent).toBe(false);
          expect(structure.hasMainChatPanel).toBe(true);
          expect(structure.isCorrectlyOrdered).toBe(true);

          unmount();
        }),
        { numRuns: 30 }
      );
    });

    it('keeps the 2-column layout (no explorer column) at any wide width', () => {
      fc.assert(
        fc.property(wideWindowWidthArb, (wideWidth) => {
          mockStorage.clear();

          Object.defineProperty(window, 'innerWidth', {
            value: wideWidth,
            writable: true,
            configurable: true,
          });

          const { unmount } = renderWithCleanup(
            <div data-testid="chat-content">Chat Content</div>
          );

          // A10 redesign: explorer is overlay-only, never an always-on column.
          const structure = verifyLayoutStructure();
          expect(structure.hasLeftSidebar).toBe(true);
          expect(structure.explorerColumnPresent).toBe(false);
          expect(structure.hasMainChatPanel).toBe(true);
          expect(structure.isCorrectlyOrdered).toBe(true);

          unmount();
        }),
        { numRuns: 30 }
      );
    });

    it('should maintain structure through multiple consecutive resize events', () => {
      fc.assert(
        fc.property(
          fc.array(validWindowWidthArb, { minLength: 2, maxLength: 10 }),
          (resizeSequence) => {
            mockStorage.clear();

            Object.defineProperty(window, 'innerWidth', {
              value: resizeSequence[0],
              writable: true,
              configurable: true,
            });

            const { unmount } = renderWithCleanup(
              <div data-testid="chat-content">Chat Content</div>
            );

            for (const width of resizeSequence.slice(1)) {
              act(() => {
                simulateWindowResize(width);
              });
            }

            const structure = verifyLayoutStructure();
            expect(structure.hasLeftSidebar).toBe(true);
            expect(structure.explorerColumnPresent).toBe(false);
            expect(structure.hasMainChatPanel).toBe(true);
            expect(structure.isCorrectlyOrdered).toBe(true);

            // A10 redesign: no explorer column at any width, narrow or wide.

            unmount();
          }
        ),
        { numRuns: 30 }
      );
    });

    it('should preserve left sidebar fixed width regardless of window size', () => {
      fc.assert(
        fc.property(validWindowWidthArb, (windowWidth) => {
          mockStorage.clear();

          Object.defineProperty(window, 'innerWidth', {
            value: windowWidth,
            writable: true,
            configurable: true,
          });

          const { unmount } = renderWithCleanup(
            <div data-testid="chat-content">Chat Content</div>
          );

          const leftSidebar = document.querySelector('aside');
          expect(leftSidebar).not.toBeNull();
          expect(leftSidebar?.style.width).toBe(`${LAYOUT_CONSTANTS.LEFT_SIDEBAR_WIDTH}px`);

          unmount();
        }),
        { numRuns: 30 }
      );
    });

    it('should ensure main chat panel fills remaining space', () => {
      fc.assert(
        fc.property(wideWindowWidthArb, (windowWidth) => {
          mockStorage.clear();

          Object.defineProperty(window, 'innerWidth', {
            value: windowWidth,
            writable: true,
            configurable: true,
          });

          const { unmount } = renderWithCleanup(
            <div data-testid="chat-content">Chat Content</div>
          );

          const mainPanel = document.querySelector('main.app-main');
          expect(mainPanel).not.toBeNull();
          expect(readFileSync(join(__dirname, '../../index.css'), 'utf8')).toMatch(/\.app-main\s*\{[^}]*flex:\s*1 1 0%/);

          unmount();
        }),
        { numRuns: 30 }
      );
    });

    it('should render children content in main chat panel', () => {
      fc.assert(
        fc.property(validWindowWidthArb, (windowWidth) => {
          mockStorage.clear();

          Object.defineProperty(window, 'innerWidth', {
            value: windowWidth,
            writable: true,
            configurable: true,
          });

          const testContent = `test-content-${windowWidth}`;
          
          const { unmount } = renderWithCleanup(
            <div data-testid="chat-content">{testContent}</div>
          );

          const chatContent = screen.getByTestId('chat-content');
          expect(chatContent).not.toBeNull();
          expect(chatContent.textContent).toBe(testContent);

          const mainPanel = document.querySelector('main.app-main');
          expect(mainPanel?.contains(chatContent)).toBe(true);

          unmount();
        }),
        { numRuns: 30 }
      );
    });

    it('should handle rapid resize events without breaking layout', () => {
      fc.assert(
        fc.property(
          fc.array(validWindowWidthArb, { minLength: 5, maxLength: 20 }),
          (rapidResizes) => {
            mockStorage.clear();

            Object.defineProperty(window, 'innerWidth', {
              value: 1200,
              writable: true,
              configurable: true,
            });

            const { unmount } = renderWithCleanup(
              <div data-testid="chat-content">Chat Content</div>
            );

            act(() => {
              for (const width of rapidResizes) {
                simulateWindowResize(width);
              }
            });

            const structure = verifyLayoutStructure();
            expect(structure.hasLeftSidebar).toBe(true);
            expect(structure.explorerColumnPresent).toBe(false);
            expect(structure.hasMainChatPanel).toBe(true);
            expect(structure.isCorrectlyOrdered).toBe(true);

            unmount();
          }
        ),
        { numRuns: 30 }
      );
    });

    it('should maintain correct DOM order: sidebar -> main panel (explorer is overlay)', () => {
      fc.assert(
        fc.property(validWindowWidthArb, (windowWidth) => {
          mockStorage.clear();

          Object.defineProperty(window, 'innerWidth', {
            value: windowWidth,
            writable: true,
            configurable: true,
          });

          const { unmount } = renderWithCleanup(
            <div data-testid="chat-content">Chat Content</div>
          );

          const layoutContainer = document.querySelector('[data-testid="left-sidebar"]')?.parentElement;
          const children = Array.from(layoutContainer?.children || []).filter((c) => c.tagName !== 'svg');

          // A10 redesign: 2-column main row — LeftSidebar (ASIDE) -> MainChatPanel (MAIN).
          // The explorer column DIV that used to sit between them is gone (overlay now).
          expect(children[0].tagName).toBe('ASIDE');
          const lastChild = children[children.length - 1];
          expect(children).toHaveLength(2);
          expect(lastChild.firstElementChild?.tagName).toBe('MAIN');
          expect(lastChild.lastElementChild?.getAttribute('data-testid')).toBe('terminal-panel');
          // no explorer column in the main row
          const hasExplorerColumn = children.some(
            (c) => c.getAttribute('data-testid') === 'workspace-explorer',
          );
          expect(hasExplorerColumn).toBe(false);

          unmount();
        }),
        { numRuns: 30 }
      );
    });
  });
});
