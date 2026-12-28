/**
 * useFileViewerTabs — dirty-guard close contract (run_f49d3ff3 Gate-2 HIGH).
 *
 * closeTab NO-OPS on a dirty tab ("caller must confirm first"). The unified-close
 * discard path (FileEditorCore.handleDiscardChanges) relies on the caller first
 * clearing the flag via markDirty(id,false) — this test pins that contract so a
 * future change can't silently re-break the "discard actually removes the tab" fix:
 * a dirty tab does NOT close; after markDirty(false) it DOES.
 */
import { describe, it, expect } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useFileViewerTabs } from '../useFileViewerTabs';

describe('useFileViewerTabs — dirty-guard close contract', () => {
  it('closeTab NO-OPS on a dirty tab, and REMOVES it once marked clean', () => {
    const { result } = renderHook(() => useFileViewerTabs());

    act(() => { result.current.showOnly('/ws/b.ts', 'b.ts'); });
    const bId = result.current.activeTab!.id;
    // Mark b dirty.
    act(() => { result.current.markDirty(bId, true); });
    expect(result.current.activeTab!.isDirty).toBe(true);

    // closeTab on a DIRTY tab → no-op (the guard the discard path must satisfy).
    act(() => { result.current.closeTab(bId); });
    expect(result.current.activeTab?.filePath).toBe('/ws/b.ts'); // still there

    // Confirmed discard clears the flag (what handleDiscardChanges now does via
    // onContentChange→markDirty(false)) → closeTab removes it.
    act(() => { result.current.markDirty(bId, false); });
    act(() => { result.current.closeTab(bId); });
    expect(result.current.activeTab).toBeNull();
  });
});
