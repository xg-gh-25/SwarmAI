/**
 * Tests for LayoutContext — the LIVE surface after the A10 redesign
 * (run_1aab916c, Gate-2 E-3): the settings-tab deep-link.
 *
 * The former workspace-explorer collapse/width/resize/narrow-viewport machinery
 * was deleted (the explorer is overlay-only and fills its parent) — so the old
 * property suite that exercised it was retired with the behavior.
 */
import { describe, it, expect } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { ReactNode } from 'react';
import { LayoutProvider, useLayout } from './LayoutContext';

const wrapper = ({ children }: { children: ReactNode }) => (
  <LayoutProvider>{children}</LayoutProvider>
);

describe('LayoutContext — settings deep-link', () => {
  it('stores the settings-tab deep-link target', () => {
    const { result } = renderHook(() => useLayout(), { wrapper });
    expect(result.current.settingsTab).toBeUndefined();
    act(() => result.current.setSettingsTab('skills'));
    expect(result.current.settingsTab).toBe('skills');
  });
});
