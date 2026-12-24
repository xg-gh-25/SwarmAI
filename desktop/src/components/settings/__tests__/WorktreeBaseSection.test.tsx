/**
 * WorktreeBaseSection — the worktree folder (backend core/worktree_base): it shows the
 * folder in effect, and until a new one is, why not (the backend's reason, or the
 * worktrees still in the old folder); a save sends the trimmed value and shows the
 * backend's refusal as it is.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import WorktreeBaseSection from '../WorktreeBaseSection';

const mockStatus = vi.fn();
const mockSave = vi.fn();
vi.mock('../../../services/worktreeBase', () => ({
  worktreeBaseService: {
    status: (...a: unknown[]) => mockStatus(...a),
    save: (...a: unknown[]) => mockSave(...a),
  },
}));

const base = {
  configured: '~/SwarmAI', effective: '/home/u/.swarm-ai', runRoot: '/home/u/.swarm-ai/worktrees',
  sessionRoot: '/home/u/.swarm-ai/session-worktrees', active: false, problem: null, pending: [] as string[],
};

describe('WorktreeBaseSection', () => {
  beforeEach(() => { mockStatus.mockReset(); mockSave.mockReset(); });

  it('lists the worktrees that keep the old folder in use', async () => {
    mockStatus.mockResolvedValue({ ...base, pending: ['/home/u/.swarm-ai/worktrees/run_a'] });
    render(<WorktreeBaseSection />);
    expect(await screen.findByText('In use now: /home/u/.swarm-ai')).toBeTruthy();
    expect(screen.getByText('/home/u/.swarm-ai/worktrees/run_a')).toBeTruthy();
    expect((screen.getByLabelText('Folder for working copies') as HTMLInputElement).value).toBe('~/SwarmAI');
  });

  it('says why a folder is not used, and shows a refusal on save', async () => {
    mockStatus.mockResolvedValue({ ...base, configured: '/data/x', problem: '/data/x does not exist' });
    mockSave.mockRejectedValue({ response: { data: { detail: 'worktree_base: hidden folder' } } });
    render(<WorktreeBaseSection />);
    expect(await screen.findByText('The folder you set is not used: /data/x does not exist')).toBeTruthy();
    const input = screen.getByLabelText('Folder for working copies');
    fireEvent.change(input, { target: { value: '  ~/.hidden ' } });
    fireEvent.click(screen.getByText('Save'));
    await waitFor(() => expect(mockSave).toHaveBeenCalledWith('~/.hidden'));
    expect(await screen.findByText('worktree_base: hidden folder')).toBeTruthy();
  });

  it('cannot save before the folder in use is read', async () => {
    mockStatus.mockRejectedValueOnce(new Error('offline'));
    render(<WorktreeBaseSection />);
    const button = screen.getByText('Save') as HTMLButtonElement;
    await waitFor(() => expect(mockStatus).toHaveBeenCalled());
    expect(button.disabled).toBe(true);
    fireEvent.click(button);
    expect(mockSave).not.toHaveBeenCalled();
  });

  it('a save that succeeds says so even when reading the status again fails', async () => {
    mockStatus.mockResolvedValueOnce({ ...base }).mockRejectedValueOnce(new Error('offline'));
    mockSave.mockResolvedValue(undefined);
    render(<WorktreeBaseSection />);
    await screen.findByText('In use now: /home/u/.swarm-ai');
    fireEvent.click(screen.getByText('Save'));
    expect(await screen.findByText('Saved. It takes effect at the next start of SwarmAI.')).toBeTruthy();
  });
});
