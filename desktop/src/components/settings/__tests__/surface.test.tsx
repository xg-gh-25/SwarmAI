/**
 * What Capabilities, Quality and Usage share: a table's cell keeps its column's name (that is
 * what a narrow card shows beside it), and the panel at the right asks to close on Escape, its
 * button and a press beside it, never on a press in it.
 */
import { describe, expect, it, vi, afterEach } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { SurfaceFrame } from '../SurfaceFrame';
import { SurfacePanel } from '../SurfacePanel';
import { SurfaceTable } from '../SurfaceTable';

afterEach(cleanup);

describe('SurfaceTable', () => {
  it('names each cell by its column, also after a cell that spans several', () => {
    render(<SurfaceTable label="Runs" head={['When', 'Red line', 'Gate', 'Reason', '']} rows={[
      { id: 'a', cells: ['1st', '0', 'all', 'fine', <button key="b">Report</button>] },
      { id: 'b', cells: ['2nd', { node: 'did not finish', span: 2 }, 'crashed', ''] }]} />);
    const labels = screen.getAllByRole('row').slice(1).map((r) => within(r).getAllByRole('cell').map((c) => c.getAttribute('data-label')));
    expect(labels).toEqual([[null, 'Red line', 'Gate', 'Reason', null], [null, null, 'Reason', null]]);
    expect(screen.getByRole('table', { name: 'Runs' })).toBeInTheDocument();
    expect(screen.getAllByRole('columnheader')).toHaveLength(5);
  });
});

describe('SurfacePanel', () => {
  it('is drawn over the page, outside what scrolls, and asks to close from its three ways', () => {
    const onClose = vi.fn();
    render(
      <SurfaceFrame page="usage" testid="page" views={{ label: 'Views', value: 'a', onChange: () => {}, items: [{ key: 'a', label: 'A', testid: 'view-a' }] }}>
        <SurfacePanel open onClose={onClose} label="A thing" testid="panel"><input aria-label="field" /></SurfacePanel>
      </SurfaceFrame>,
    );
    const panel = screen.getByRole('dialog', { name: 'A thing' });
    expect(screen.getByTestId('page').contains(panel)).toBe(false);
    expect(screen.getByTestId('settings-surface-usage').contains(panel)).toBe(true);
    fireEvent.click(screen.getByLabelText('field'));
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(within(panel).getByRole('button', { name: 'Close' }));
    fireEvent.click(panel.parentElement!);
    fireEvent.keyDown(panel, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(3);
  });
});
