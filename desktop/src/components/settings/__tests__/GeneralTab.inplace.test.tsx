/**
 * GeneralTab — the in-place markers (app config `worktree_inplace_markers`), whose one
 * editor is this section (InplaceMarkersEditor): Human settings lists only the person's
 * decisions, so it does not list them.
 *
 * Questions these tests answer (the settings service is mocked at its boundary; the tab and
 * the markers editor are the real ones):
 *  - the rows come from the settings read; add, edit and remove, then Save sends the whole
 *    list through PUT /settings;
 *  - a 422 shows each problem on the row it names and keeps the edited rows;
 *  - a read that fails says so instead of showing an empty list.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { ApiError } from '../../../services/api';
import GeneralTab from '../GeneralTab';

const mockGet = vi.fn();
const mockUpdate = vi.fn();
vi.mock('../../../services/settings', () => ({
  settingsService: {
    getAPIConfiguration: (...a: unknown[]) => mockGet(...a),
    updateAPIConfiguration: (...a: unknown[]) => mockUpdate(...a),
  },
}));
vi.mock('../../../services/worktreeBase', () => ({
  worktreeBaseService: { status: () => new Promise(() => {}), save: vi.fn() },
}));
vi.mock('../../../contexts/ThemeContext', () => ({
  useTheme: () => ({ theme: 'dark', setTheme: vi.fn(), accentColor: 'blue', setAccentColor: vi.fn() }),
  ACCENT_PRESETS: [],
}));

const markers = () => within(screen.getByTestId('inplace-markers'));
const input = (label: string) => markers().getByLabelText(label) as HTMLInputElement;

describe('GeneralTab — in-place markers', () => {
  beforeEach(() => {
    mockGet.mockReset();
    mockUpdate.mockReset();
    mockGet.mockResolvedValue({ reposDir: '', worktreeInplaceMarkers: [{ parent: 'src', marker: '../ws.cfg' }] });
  });

  it('rows from the read; add, edit and remove, then Save sends the whole list', async () => {
    mockUpdate.mockResolvedValue({ worktreeInplaceMarkers: [{ marker: 'b2', parent: 'p' }, { marker: '../c', parent: 'src' }] });
    render(<GeneralTab />);
    await screen.findByTestId('inplace-markers');
    expect(within(screen.getByTestId('general-inplace')).getByText('In-place editing')).toBeTruthy();
    expect(input('Marker path, row 1').value).toBe('../ws.cfg');
    expect(input('Parent folder, row 1').value).toBe('src');
    fireEvent.change(input('Marker path, row 1'), { target: { value: ' b2 ' } });
    fireEvent.change(input('Parent folder, row 1'), { target: { value: 'p' } });
    fireEvent.click(markers().getByText('Add'));
    fireEvent.change(input('Parent folder, row 2'), { target: { value: 'src' } });
    fireEvent.change(input('Marker path, row 2'), { target: { value: '../c' } });
    fireEvent.click(markers().getByText('Save'));
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledWith({
      worktreeInplaceMarkers: [{ parent: 'p', marker: 'b2' }, { parent: 'src', marker: '../c' }],
    }));
    expect(await markers().findByText('Saved')).toBeTruthy();
    fireEvent.click(markers().getByLabelText('Remove row 2'));
    expect(markers().queryByLabelText('Marker path, row 2')).toBeNull();
  });

  it('a 422 shows each problem on the row it names and keeps the edited rows', async () => {
    const detail = 'worktree_inplace_markers[0]: "marker" must be a relative path with / separators; '
      + 'worktree_inplace_markers[1]: "parent" must be one directory name';
    mockUpdate.mockRejectedValue(new ApiError({ code: 'VALIDATION_FAILED', message: detail }, 422));
    render(<GeneralTab />);
    await screen.findByTestId('inplace-markers');
    fireEvent.change(input('Marker path, row 1'), { target: { value: '/abs' } });
    fireEvent.click(markers().getByText('Add'));
    fireEvent.change(input('Parent folder, row 2'), { target: { value: 'a/b' } });
    fireEvent.change(input('Marker path, row 2'), { target: { value: 'x' } });
    fireEvent.click(markers().getByText('Save'));
    const alerts = await markers().findAllByRole('alert');
    expect(alerts.map((a) => a.textContent)).toEqual([
      'Row 1: "marker" must be a relative path with / separators',
      'Row 2: "parent" must be one directory name',
    ]);
    expect(input('Marker path, row 1').value).toBe('/abs');
    expect(input('Parent folder, row 2').value).toBe('a/b');
  });

  it('a read that fails says so instead of showing an empty list', async () => {
    mockGet.mockRejectedValue(new Error('down'));
    render(<GeneralTab />);
    expect((await within(await screen.findByTestId('general-inplace')).findByRole('alert')).textContent)
      .toBe('Could not read the current markers');
    expect(screen.queryByTestId('inplace-markers')).toBeNull();
  });
});
