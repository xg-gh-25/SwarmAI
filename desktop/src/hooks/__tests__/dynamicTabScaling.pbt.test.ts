/**
 * Property-based tests for dynamic tab scaling.
 *
 * Testing methodology: property-based testing (fast-check) + vitest.
 *
 * What is being tested:
 *   The `useUnifiedTabState` hook's tab management behavior under dynamic
 *   resource limits fetched from the backend API.
 *
 * Key properties verified:
 *   - Property 5: Frontend addTab rejection at limit — for any (tab_count,
 *     max_tabs) pair, addTab returns undefined when count ≥ max and returns
 *     a valid OpenTab when count < max.
 *   - Property 6: Tabs never auto-closed by pressure or shrinkage — for any
 *     sequence of memory pressure transitions, the tab count never decreases
 *     without an explicit closeTab() call.
 *
 * **Validates: Requirements 4.3, 6.5, 7.2**
 */

import { describe, it, expect, beforeEach, vi } from 'vitest';
import * as fc from 'fast-check';
import { renderHook, act } from '@testing-library/react';
import {
  useUnifiedTabState,
  MAX_TABS_HARD_CEILING,
} from '../useUnifiedTabState';
import { normalChatMax, normalTabs } from '../../pages/chat/swarmOut';
import type { OpenTab } from '../../pages/chat/types';

// ---------------------------------------------------------------------------
// Mocks
// ---------------------------------------------------------------------------

// Mock the tabPersistence service (file-based persistence is async)
vi.mock('../../services/tabPersistence', () => ({
  tabPersistenceService: {
    load: vi.fn().mockResolvedValue(null),
    save: vi.fn().mockResolvedValue(undefined),
  },
}));

// Mock the api service so we can control /system/max-tabs responses
vi.mock('../../services/api', () => ({
  default: {
    get: vi.fn(),
  },
}));

import api from '../../services/api';
import { tabPersistenceService } from '../../services/tabPersistence';

const DEFAULT_AGENT = 'test-agent';

// ---------------------------------------------------------------------------
// Property-Based Tests — Dynamic Tab Scaling
// ---------------------------------------------------------------------------

describe('Dynamic Tab Scaling — Property-Based Tests', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  /**
   * Feature: dynamic-tab-scaling, Property 6: Tabs never auto-closed by pressure or shrinkage
   *
   * For any initial tab count in [1, 4] and any sequence of memory pressure
   * transitions (varying maxTabs and memoryPressure levels), the number of
   * open tabs should never decrease. Memory pressure indicators and budget
   * shrinkage are informational only — tabs are never auto-closed.
   *
   * The only way tabs decrease is via explicit `closeTab()` — which this
   * test never calls.
   *
   * **Validates: Requirements 6.5, 7.2**
   */
  it('Property 6: tabs are never auto-closed by pressure transitions or budget shrinkage', async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.integer({ min: 1, max: MAX_TABS_HARD_CEILING }),
        fc.array(
          fc.record({
            maxTabs: fc.integer({ min: 1, max: MAX_TABS_HARD_CEILING }),
            memoryPressure: fc.constantFrom('ok', 'warning', 'critical') as fc.Arbitrary<'ok' | 'warning' | 'critical'>,
          }),
          { minLength: 1, maxLength: 10 },
        ),
        async (initialTabCount, pressureTransitions) => {
          vi.clearAllMocks();

          const { result, unmount } = renderHook(() =>
            useUnifiedTabState(DEFAULT_AGENT),
          );

          // Step 1: Set high limit so we can freely add tabs during setup
          vi.mocked(api.get).mockResolvedValue({
            data: { max_tabs: MAX_TABS_HARD_CEILING + 2, chat_max: MAX_TABS_HARD_CEILING + 1, memory_pressure: 'ok' },
          });
          await act(async () => {
            await result.current.fetchMaxTabs();
          });

          // Step 2: Add tabs to reach initialTabCount (hook starts with 1)
          for (let i = 1; i < initialTabCount; i++) {
            act(() => {
              result.current.addTab(DEFAULT_AGENT);
            });
          }

          const tabCountBeforeTransitions = normalTabs(result.current.openTabs).length;
          expect(tabCountBeforeTransitions).toBe(initialTabCount);

          // Step 3: Apply each pressure transition via fetchMaxTabs()
          // After each transition, verify tab count has NOT decreased
          for (const transition of pressureTransitions) {
            vi.mocked(api.get).mockResolvedValue({
              data: {
                max_tabs: transition.maxTabs,
                chat_max: Math.max(1, transition.maxTabs - 1),
                memory_pressure: transition.memoryPressure,
              },
            });
            await act(async () => {
              await result.current.fetchMaxTabs();
            });

            // Key invariant: tab count must remain exactly the same
            // No tabs are auto-closed by pressure or shrinkage
            expect(normalTabs(result.current.openTabs).length).toBe(initialTabCount);
          }

          unmount();
        },
      ),
      { numRuns: 200 },
    );
  });

  /**
   * Feature: dynamic-tab-scaling, Property 5: Frontend addTab rejection at limit
   *
   * For any tab_count in [0, ceiling] and max_tabs in [1, ceiling]:
   * - chat_max = max(1, max_tabs - 1) — 1 slot reserved for channels
   * - If tab_count >= chat_max: addTab() returns undefined (rejected), tab count unchanged
   * - If tab_count < chat_max: addTab() returns a valid OpenTab (accepted), tab count = tab_count + 1
   *
   * **Validates: Requirements 4.3, 7.2**
   */
  it('Property 5: addTab rejects when tab count >= dynamic max, accepts when below', async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.integer({ min: 0, max: MAX_TABS_HARD_CEILING }),
        fc.integer({ min: 1, max: MAX_TABS_HARD_CEILING }),
        async (tabCount, maxTabs) => {
          vi.clearAllMocks();

          const { result, unmount } = renderHook(() =>
            useUnifiedTabState(DEFAULT_AGENT),
          );

          // Hook starts with 1 default tab. We need to:
          // 1. Set a high limit so we can freely add tabs during setup
          // 2. Add tabs to reach the desired tab_count
          // 3. Set the real max_tabs limit
          // 4. Try addTab and verify behavior

          // Step 1: Set high limit to allow unrestricted tab creation during setup
          vi.mocked(api.get).mockResolvedValue({
            data: { max_tabs: MAX_TABS_HARD_CEILING + 2, chat_max: MAX_TABS_HARD_CEILING + 1, memory_pressure: 'ok' },
          });
          await act(async () => {
            await result.current.fetchMaxTabs();
          });

          // Step 2: Add tabs to reach tab_count (we start with 1)
          for (let i = 1; i < tabCount; i++) {
            act(() => {
              result.current.addTab(DEFAULT_AGENT);
            });
          }

          // The hook enforces ≥1 tab invariant, so for tabCount=0 we still have 1 tab.
          const actualTabCount = normalTabs(result.current.openTabs).length;

          // Step 3: Set the real max_tabs limit
          // chat_max = max(1, maxTabs - 1) — 1 slot reserved for channels
          const chatMax = Math.max(1, maxTabs - 1);
          vi.mocked(api.get).mockResolvedValue({
            data: { max_tabs: maxTabs, chat_max: chatMax, memory_pressure: 'ok' },
          });
          await act(async () => {
            await result.current.fetchMaxTabs();
          });

          // Step 4: Try to add one more tab
          let addResult: OpenTab | undefined;
          act(() => {
            addResult = result.current.addTab(DEFAULT_AGENT);
          });

          const countAfterAdd = normalTabs(result.current.openTabs).length;

          // The Swarm Out tab holds one chat slot; the user's tabs get the rest.
          if (actualTabCount >= normalChatMax(chatMax)) {
            // Should be rejected: addTab returns undefined, count unchanged
            expect(addResult).toBeUndefined();
            expect(countAfterAdd).toBe(actualTabCount);
          } else {
            // Should be accepted: addTab returns a valid OpenTab, count incremented
            expect(addResult).toBeDefined();
            expect(addResult!.id).toBeTruthy();
            expect(addResult!.title).toBe('New Session');
            expect(addResult!.agentId).toBe(DEFAULT_AGENT);
            expect(addResult!.isNew).toBe(true);
            expect(countAfterAdd).toBe(actualTabCount + 1);
          }

          unmount();
        },
      ),
      { numRuns: 200 },
    );
  });

  /**
   * Feature: dynamic-tab-scaling, Property 7: Restore loads all saved tabs regardless of dynamic limit
   *
   * For any saved tab count S up to the hard ceiling and any dynamic max
   * tabs value M, `restoreFromFile()` should restore ALL S tabs to the UI.
   * The tab count after restore should equal S, not M. The `addTab()`
   * function should still reject new tabs when open count ≥ M.
   *
   * Key invariant: `restoreFromFile()` uses `MAX_TABS_HARD_CEILING` (not the
   * dynamic limit) as its restore cap. The dynamic limit only gates NEW tab
   * creation via `addTab()`. Generators sample up to the ceiling so the full
   * restore capacity (currently 6) is exercised, not just the old range.
   *
   * **Validates: Requirements 4a.1, 4a.2, 4a.5**
   */
  it('Property 7: restoreFromFile loads all saved tabs regardless of dynamic max, addTab respects dynamic limit', async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.integer({ min: 1, max: MAX_TABS_HARD_CEILING }),
        fc.integer({ min: 1, max: MAX_TABS_HARD_CEILING }),
        async (savedTabCount, maxTabs) => {
          vi.clearAllMocks();

          // Prepare saved tabs mock data
          const savedTabs = Array.from({ length: savedTabCount }, (_, i) => ({
            id: `saved-tab-${i}`,
            title: `Tab ${i}`,
            agentId: 'test-agent',
            isNew: false,
            sessionId: `session-${i}`,
          }));

          vi.mocked(tabPersistenceService.load).mockResolvedValue({
            tabs: savedTabs,
            activeTabId: 'saved-tab-0',
          });

          // Mock API to return the dynamic max tabs
          // chat_max = max(1, maxTabs - 1) — 1 slot reserved for channels
          const chatMax = Math.max(1, maxTabs - 1);
          vi.mocked(api.get).mockResolvedValue({
            data: { max_tabs: maxTabs, chat_max: chatMax, memory_pressure: 'ok' },
          });

          const { result, unmount } = renderHook(() =>
            useUnifiedTabState(DEFAULT_AGENT),
          );

          // Step 1: Restore tabs from file — should load ALL S tabs
          await act(async () => {
            await result.current.restoreFromFile();
          });

          // Verify all saved tabs were restored regardless of chatMax
          expect(normalTabs(result.current.openTabs).length).toBe(savedTabCount);

          // Step 2: Fetch the dynamic max tabs limit
          await act(async () => {
            await result.current.fetchMaxTabs();
          });

          // Tab count should still be S after fetching the limit
          expect(normalTabs(result.current.openTabs).length).toBe(savedTabCount);

          // Step 3: Try addTab — should be rejected when S >= chatMax, accepted when S < chatMax
          let addResult: OpenTab | undefined;
          act(() => {
            addResult = result.current.addTab(DEFAULT_AGENT);
          });

          // The Swarm Out tab holds one chat slot; the user's tabs get the rest.
          if (savedTabCount >= normalChatMax(chatMax)) {
            // Rejected: too many tabs open relative to dynamic limit
            expect(addResult).toBeUndefined();
            expect(normalTabs(result.current.openTabs).length).toBe(savedTabCount);
          } else {
            // Accepted: room for one more tab under the dynamic limit
            expect(addResult).toBeDefined();
            expect(addResult!.id).toBeTruthy();
            expect(normalTabs(result.current.openTabs).length).toBe(savedTabCount + 1);
          }

          unmount();
        },
      ),
      { numRuns: 200 },
    );
  });
});
