/**
 * GeneralTab — in-place editing (worktree_inplace_markers): the markers whose
 * repositories a pipeline run edits in place instead of in its own worktree. The list is
 * read from GET /settings, edited row by row and saved whole through PUT /settings; a
 * refusal shows the backend's reason and keeps the edited rows.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import GeneralTab from '../GeneralTab';
import { ApiError } from '../../../services/api';

const mockGet = vi.fn();
const mockUpdate = vi.fn();
vi.mock('../../../services/settings', () => ({
  settingsService: {
    getAPIConfiguration: (...a: unknown[]) => mockGet(...a),
    updateAPIConfiguration: (...a: unknown[]) => mockUpdate(...a),
  },
}));
vi.mock('../../../contexts/ThemeContext', () => ({
  useTheme: () => ({ theme: 'dark', setTheme: vi.fn(), accentColor: 'blue', setAccentColor: vi.fn() }),
  ACCENT_PRESETS: [],
}));

const section = async () => {
  const heading = await screen.findByText('In-place editing');
  return within(heading.closest('section') as HTMLElement);
};
const value = (el: HTMLElement) => (el as HTMLInputElement).value;

describe('GeneralTab in-place editing', () => {
  beforeEach(() => {
    mockGet.mockReset();
    mockUpdate.mockReset();
  });

  it('renders the current list from settings', async () => {
    mockGet.mockResolvedValue({
      worktreeInplaceMarkers: [{ marker: '../../packageInfo', parent: 'src' }, { marker: 'WORKSPACE' }],
    });
    render(<GeneralTab />);
    const s = await section();
    await waitFor(() => expect(value(s.getByLabelText('Marker path, row 1'))).toBe('../../packageInfo'));
    expect(value(s.getByLabelText('Parent folder, row 1'))).toBe('src');
    expect(value(s.getByLabelText('Marker path, row 2'))).toBe('WORKSPACE');
    expect(value(s.getByLabelText('Parent folder, row 2'))).toBe('');
  });

  it('add, edit and remove a row, then save sends the full list and shows the saved one', async () => {
    mockGet.mockResolvedValue({ worktreeInplaceMarkers: [{ marker: 'a' }, { marker: 'b', parent: 'p' }] });
    mockUpdate.mockResolvedValue({ worktreeInplaceMarkers: [{ marker: 'b2', parent: 'p' }, { marker: '../c', parent: 'src' }] });
    render(<GeneralTab />);
    const s = await section();
    await waitFor(() => expect(value(s.getByLabelText('Marker path, row 2'))).toBe('b'));
    fireEvent.click(s.getByLabelText('Remove row 1'));
    fireEvent.change(s.getByLabelText('Marker path, row 1'), { target: { value: ' b2 ' } });
    fireEvent.click(s.getByText('Add'));
    fireEvent.change(s.getByLabelText('Parent folder, row 2'), { target: { value: 'src' } });
    fireEvent.change(s.getByLabelText('Marker path, row 2'), { target: { value: '../c' } });
    fireEvent.click(s.getByText('Save'));
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledWith({
      worktreeInplaceMarkers: [{ parent: 'p', marker: 'b2' }, { parent: 'src', marker: '../c' }],
    }));
    expect(await s.findByText('Saved')).toBeTruthy();
    expect(value(s.getByLabelText('Marker path, row 1'))).toBe('b2');
    expect(value(s.getByLabelText('Parent folder, row 2'))).toBe('src');
    expect(s.queryByLabelText('Marker path, row 3')).toBeNull();
  });

  it('a 422 shows its detail on the rows it names, keeps the edited rows, and stays while editing', async () => {
    mockGet.mockResolvedValue({ worktreeInplaceMarkers: [] });
    const detail = 'worktree_inplace_markers[0]: "marker" must be a relative path with / separators; '
      + 'worktree_inplace_markers[1]: "parent" must be one directory name';
    mockUpdate.mockRejectedValue(new ApiError({ code: 'VALIDATION_FAILED', message: detail }, 422));
    render(<GeneralTab />);
    const s = await section();
    fireEvent.click(await s.findByText('Add'));
    fireEvent.click(s.getByText('Add'));
    fireEvent.change(s.getByLabelText('Marker path, row 1'), { target: { value: '/abs' } });
    fireEvent.change(s.getByLabelText('Parent folder, row 2'), { target: { value: 'a/b' } });
    fireEvent.change(s.getByLabelText('Marker path, row 2'), { target: { value: 'm' } });
    fireEvent.click(s.getByText('Save'));
    expect(await s.findByText('Row 1: "marker" must be a relative path with / separators')).toBeTruthy();
    expect(s.getByText('Row 2: "parent" must be one directory name')).toBeTruthy();
    expect(value(s.getByLabelText('Marker path, row 1'))).toBe('/abs');
    expect(value(s.getByLabelText('Parent folder, row 2'))).toBe('a/b');
    fireEvent.change(s.getByLabelText('Marker path, row 1'), { target: { value: 'ok' } });
    expect(s.getByText('Row 2: "parent" must be one directory name')).toBeTruthy();
    // removing row 1 drops its problem, and the other one follows its row up
    fireEvent.click(s.getByLabelText('Remove row 1'));
    expect(s.queryByText(/must be a relative path/)).toBeNull();
    expect(s.getByText('Row 1: "parent" must be one directory name')).toBeTruthy();
  });

  it('a save reply without the list keeps the rows and does not say Saved', async () => {
    mockGet.mockResolvedValue({ worktreeInplaceMarkers: [{ marker: 'a' }] });
    mockUpdate.mockResolvedValue({ reposDir: '~/SwarmAI-Repos' });
    render(<GeneralTab />);
    const s = await section();
    await waitFor(() => expect(value(s.getByLabelText('Marker path, row 1'))).toBe('a'));
    fireEvent.click(s.getByText('Save'));
    expect(await s.findByText('Could not save the markers')).toBeTruthy();
    expect(value(s.getByLabelText('Marker path, row 1'))).toBe('a');
    expect(s.queryByText('Saved')).toBeNull();
  });

  it('a refusal in another form is shown as the backend wrote it', async () => {
    mockGet.mockResolvedValue({ worktreeInplaceMarkers: [] });
    const detail = 'worktree_inplace_markers holds at most 32 markers';
    mockUpdate.mockRejectedValue(new ApiError({ code: 'VALIDATION_FAILED', message: detail }, 422));
    render(<GeneralTab />);
    const s = await section();
    fireEvent.click(await s.findByText('Save'));
    expect(await s.findByText(detail)).toBeTruthy();
  });

  it('an empty list saves []', async () => {
    mockGet.mockResolvedValue({ worktreeInplaceMarkers: [{ marker: 'a' }] });
    mockUpdate.mockResolvedValue({ worktreeInplaceMarkers: [] });
    render(<GeneralTab />);
    const s = await section();
    fireEvent.click(await s.findByLabelText('Remove row 1'));
    // not saved yet: the stored marker still applies
    expect(s.queryByText('No markers: every pipeline run works in its own worktree.')).toBeNull();
    fireEvent.click(s.getByText('Save'));
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledWith({ worktreeInplaceMarkers: [] }));
    expect(await s.findByText('Saved')).toBeTruthy();
    expect(s.getByText('No markers: every pipeline run works in its own worktree.')).toBeTruthy();
  });

  it('when the list could not be read, Save stays off so the stored markers are not replaced', async () => {
    mockGet.mockRejectedValue(new Error('down'));
    render(<GeneralTab />);
    const s = await section();
    expect(await s.findByText('Could not read the current markers')).toBeTruthy();
    expect((s.getByText('Save') as HTMLButtonElement).disabled).toBe(true);
    expect((s.getByText('Add') as HTMLButtonElement).disabled).toBe(true);
  });

  it('a backend that does not return the field leaves the section read-only', async () => {
    mockGet.mockResolvedValue({ reposDir: '~/SwarmAI-Repos' });
    render(<GeneralTab />);
    const s = await section();
    expect(await s.findByText('Could not read the current markers')).toBeTruthy();
    expect((s.getByText('Save') as HTMLButtonElement).disabled).toBe(true);
  });

  it('rows are locked while a save runs, and Add stops at the backend limit', async () => {
    mockGet.mockResolvedValue({ worktreeInplaceMarkers: Array.from({ length: 31 }, (_, i) => ({ marker: `m${i}` })) });
    let finish: (v: unknown) => void = () => {};
    mockUpdate.mockReturnValue(new Promise((r) => { finish = r; }));
    render(<GeneralTab />);
    const s = await section();
    await waitFor(() => expect(value(s.getByLabelText('Marker path, row 31'))).toBe('m30'));
    fireEvent.click(s.getByText('Add'));
    expect((s.getByText('Add') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(s.getByLabelText('Marker path, row 32'), { target: { value: 'last' } });
    fireEvent.click(s.getByText('Save'));
    await waitFor(() => expect((s.getByLabelText('Marker path, row 1') as HTMLInputElement).disabled).toBe(true));
    expect((s.getByText('Save') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(s.getByText('Save'));
    expect(mockUpdate).toHaveBeenCalledTimes(1);
    finish({ worktreeInplaceMarkers: [{ marker: 'only' }] });
    expect(await s.findByText('Saved')).toBeTruthy();
    expect(value(s.getByLabelText('Marker path, row 1'))).toBe('only');
    expect((s.getByLabelText('Marker path, row 1') as HTMLInputElement).disabled).toBe(false);
  });
});
