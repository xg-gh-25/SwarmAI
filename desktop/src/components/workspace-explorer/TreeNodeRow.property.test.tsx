/**
 * Property-based tests for TreeNodeRow visual properties.
 *
 * Tests the depth-based visual rendering of the TreeNodeRow component using
 * fast-check for property-based testing with vitest and @testing-library/react.
 *
 * Key properties verified:
 * - **Property 12: Depth-Based Visual Properties** — for any tree node at
 *   depth d, the rendered row has left padding = d × 16 + 8 px (base padding);
 *   the depth changes nothing else of its type.
 *
 * Testing methodology: Property-based testing with fast-check.
 * Each property runs with `{ numRuns: 100 }`.
 */

import { describe, it, expect, vi } from 'vitest';
import * as fc from 'fast-check';
import { render, cleanup, fireEvent } from '@testing-library/react';
import React from 'react';
import TreeNodeRow from './TreeNodeRow';
import type { TreeNode } from '../../types';

// ── Helpers ──────────────────────────────────────────────────────────────

/** Minimal TreeNode fixture for rendering. */
function makeNode(overrides?: Partial<TreeNode>): TreeNode {
  return {
    name: 'test-node',
    path: 'test/path',
    type: 'directory',
    ...overrides,
  };
}

/** No-op handler for event props. */
const noop = () => {};
const noopMouse = (_e: React.MouseEvent) => {};

// ── Property 12: Depth-Based Visual Properties ──────────────────────────
// Feature: swarmws-explorer-ux, Property 12: Depth-Based Visual Properties

describe('Property 12: Depth-Based Visual Properties', () => {
  /**
   * Validates: Requirements 14.1, 14.2
   *
   * For any tree node at depth d (0–5), the rendered row shall have:
   * - paddingLeft = d * 16 + 8 (base padding)
   */
  it('paddingLeft = depth * 16 + 8, and the weight is that of the page', () => {
    fc.assert(
      fc.property(
        fc.integer({ min: 0, max: 5 }),
        (depth) => {
          cleanup();
          const node = makeNode();

          const { getByTestId } = render(
            <TreeNodeRow
              node={node}
              depth={depth}
              isExpanded={false}
              isSelected={false}
              isMatched={false}
              onToggle={noop}
              onSelect={noop}
              onContextMenu={noopMouse}
              onDoubleClick={noop}
              style={{ position: 'absolute' as const, top: 0, height: 32, width: '100%' }}
            />,
          );

          const row = getByTestId('tree-row');
          const style = row.style;

          // Verify paddingLeft = depth * 16 + 8
          const expectedPadding = depth * 16 + 8;
          expect(style.paddingLeft).toBe(`${expectedPadding}px`);

          expect(style.fontWeight).toBe('');

          cleanup();
        },
      ),
      { numRuns: 100 },
    );
  });
});

describe('what git says, and the menu of a row', () => {
  const show = (over: Partial<TreeNode>, menu?: (e: React.MouseEvent) => void) => render(<TreeNodeRow node={makeNode(over)} depth={0} isExpanded={false} isSelected={false} isMatched={false}
    onToggle={noop} onSelect={noop} onContextMenu={menu ?? noopMouse} hasMenu={!!menu} style={{}} />);

  it('a folder that holds changes says so in words, a file by its letter; an ignored folder says nothing', () => {
    const { getByTestId, queryByTestId } = show({ gitStatus: 'modified' });
    expect(getByTestId('tree-changed')).toHaveTextContent('Changed');
    expect(queryByTestId('git-status-badge')).toBeNull();
    cleanup();
    const file = show({ type: 'file', name: 'a.md', gitStatus: 'modified' });
    expect(file.getByTestId('git-status-badge')).toHaveTextContent('M');
    expect(file.queryByTestId('tree-changed')).toBeNull();
    cleanup();
    expect(show({ gitStatus: 'ignored' }).queryByTestId('tree-changed')).toBeNull();
  });

  it('its button opens the menu and does not act on the row; without a menu there is none', () => {
    const menu = vi.fn();
    const { getByTestId } = show({}, menu);
    fireEvent.click(getByTestId('tree-more'));
    expect(menu).toHaveBeenCalledTimes(1);
    cleanup();
    expect(show({}).queryByTestId('tree-more')).toBeNull();
  });
});
