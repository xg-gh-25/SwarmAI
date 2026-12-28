/**
 * The Workspace tab strip shows the tabs that fit and lists the rest under "N more"
 * (`fitTabs`): with twenty repositories the tabs were squeezed to three letters each.
 */
import { describe, it, expect } from 'vitest';
import { fitTabs } from './WorkspaceOverlay';

describe('fitTabs', () => {
  it('shows every tab when they all fit, and before the strip is measured', () => {
    expect(fitTabs([100, 100, 100], 300, 0)).toEqual([0, 1, 2]);
    expect(fitTabs([100, 100, 100], 0, 2)).toEqual([0, 1, 2]);
  });

  it('shows the leading tabs that fit beside the "more" button', () => {
    // 420 px, 116 kept for the menu: 304 holds three 100 px tabs
    expect(fitTabs([100, 100, 100, 100, 100], 420, 0)).toEqual([0, 1, 2]);
  });

  it('always shows the current tab, in place of the last one that fit', () => {
    expect(fitTabs([100, 100, 100, 100, 100], 420, 4)).toEqual([0, 1, 4]);
  });

  it('drops as many leading tabs as a wide current tab needs', () => {
    expect(fitTabs([100, 100, 100, 100, 240], 420, 4)).toEqual([4]);
  });

  it('keeps the current tab even when nothing else fits', () => {
    expect(fitTabs([100, 500], 300, 1)).toEqual([1]);
  });
});
