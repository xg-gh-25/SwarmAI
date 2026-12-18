/**
 * Computer use (backend routers/computer.py, design 2026-12-18-computer-use §3.6).
 *
 * - computerUseService.install — the person's install from Capabilities: the backend
 *   downloads and checks the pinned peekaboo, then opens the Screen Recording and
 *   Accessibility panes of System Settings. macOS only (the backend answers 409 elsewhere).
 */
import api from './api';

export interface ComputerUseInstall {
  installed: boolean;
  version: string;
  /** the System Settings panes the backend opened (screen_recording, accessibility) */
  opened: string[];
}

export const computerUseService = {
  async install(): Promise<ComputerUseInstall> {
    // the download of the pinned binary can take a while on a slow link
    const response = await api.post<ComputerUseInstall>('/computer/install', undefined, { timeout: 10 * 60_000 });
    return response.data;
  },
};
