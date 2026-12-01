/**
 * MarkdownRenderer — the Bot draft card (design docs/design/2026-12-01-bots-entry.md §4A.2).
 *
 * Drives the REAL MarkdownRenderer with an answer's markdown.
 *
 * Invariants:
 * - `[<name>](#swarm-bot=<id>)` renders the card with the name; its button opens Bots on
 *   that Bot (OPEN_BOT_EVENT `{bot}`) only when clicked: rendering opens nothing;
 * - an href that is not a Bot id (`#swarm-bot=../x`, upper case) is not a card;
 * - in a Hive session's content the link is its text only (the Bot is not on this machine).
 */
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, fireEvent, cleanup } from '@testing-library/react';

vi.mock('../../../services/tauri', () => ({ getApiBaseUrl: () => 'http://localhost:18321' }));
vi.mock('mermaid', () => ({ default: { initialize: vi.fn(), render: vi.fn() } }));
vi.mock('highlight.js', () => ({ default: { highlightElement: vi.fn(), configure: vi.fn() } }));
vi.mock('../../../contexts/ThemeContext', () => ({ useTheme: () => ({ resolvedTheme: 'light' }) }));
vi.mock('../../../utils/clipboard', () => ({ copyToClipboard: vi.fn() }));
vi.mock('../../../utils/openExternal', () => ({ openExternal: vi.fn() }));

import MarkdownRenderer from '../MarkdownRenderer';
import { OPEN_BOT_EVENT } from '../settingsEvents';
import { botDraftTarget } from '../BotDraftLink';
import { RemoteContentContext } from '../../../pages/chat/remoteContentContext';

afterEach(cleanup);

function opened(): { details: unknown[]; stop: () => void } {
  const details: unknown[] = [];
  const on = (e: Event) => details.push((e as CustomEvent).detail);
  window.addEventListener(OPEN_BOT_EVENT, on);
  return { details, stop: () => window.removeEventListener(OPEN_BOT_EVENT, on) };
}

describe('the Bot draft card', () => {
  it('renders the card and opens the Bot only when clicked', () => {
    const seen = opened();
    const { getByTestId } = render(<MarkdownRenderer content={'Done.\n\n[Meeting prep](#swarm-bot=meeting-prep)'} />);
    const card = getByTestId('bot-draft-link-meeting-prep');
    expect(card.textContent).toContain('Bot draft');
    expect(card.textContent).toContain('Meeting prep');
    expect(seen.details).toEqual([]);
    fireEvent.click(card.querySelector('button') as HTMLButtonElement);
    expect(seen.details).toEqual([{ bot: 'meeting-prep' }]);
    seen.stop();
  });

  it('only a Bot id makes a card', () => {
    expect(botDraftTarget('#swarm-bot=meeting-prep')).toBe('meeting-prep');
    for (const href of ['#swarm-bot=../x', '#swarm-bot=Meeting', '#swarm-bot=', 'swarm-bot=x', undefined]) {
      expect(botDraftTarget(href)).toBeNull();
    }
    const { queryByTestId } = render(<MarkdownRenderer content={'[x](#swarm-bot=../x)'} />);
    expect(queryByTestId('bot-draft-link-../x')).toBeNull();
  });

  it('is its text only in a Hive session', () => {
    const { queryByTestId, getByTestId } = render(
      <RemoteContentContext.Provider value={true}>
        <MarkdownRenderer content={'[Meeting prep](#swarm-bot=meeting-prep)'} />
      </RemoteContentContext.Provider>,
    );
    expect(queryByTestId('bot-draft-link-meeting-prep')).toBeNull();
    expect(getByTestId('remote-path-text').textContent).toBe('Meeting prep');
  });
});
