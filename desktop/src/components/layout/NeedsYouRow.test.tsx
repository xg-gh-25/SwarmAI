/**
 * A Swarm Out item in Need You opens the Swarm Out tab, never a chat prompt (design
 * docs/design/2026-10-31-swarm-out-run-review.md §3.7); every other item still fills
 * or sends its prompt.
 */
import { describe, it, expect, vi, afterEach } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { NeedsYouRow } from './NeedsYouRow';
import { setOverlayCtxBridge } from './overlayRegistry';
import type { AttentionEntry } from '../../services/attention';

const item = (over: Partial<AttentionEntry> = {}): AttentionEntry => ({
  id: 'swarm_out:decide', source: 'swarm_out', tier: 'review', brain: null,
  title: '2 Swarm Out runs to accept or decide', summary: '2 in Swarm Out', detail: '',
  dispatch: { message: 'Open Swarm Out: 2 swarm out runs to accept or decide.', context: { kind: 'swarm_out', focus: 'decide' } },
  ...over,
});

afterEach(() => { cleanup(); setOverlayCtxBridge({}); });

describe('NeedsYouRow', () => {
  it('a Swarm Out item is one button that opens the Swarm Out tab and fills nothing', () => {
    const show = vi.fn();
    setOverlayCtxBridge({ showSwarmOut: show });
    const onFill = vi.fn(); const onSend = vi.fn(); const onOpened = vi.fn();
    render(<NeedsYouRow item={item()} onFill={onFill} onSend={onSend} onOpened={onOpened} />);
    expect(screen.queryByTestId('needs-you-row-send')).toBeNull();
    fireEvent.click(screen.getByTestId('needs-you-row-fill'));
    expect(show).toHaveBeenCalledTimes(1);
    expect(onOpened).toHaveBeenCalledTimes(1);
    expect(onFill).not.toHaveBeenCalled();
  });

  it('where the Swarm Out tab cannot be reached, it is an ordinary prompt', () => {
    const onFill = vi.fn();
    render(<NeedsYouRow item={item()} onFill={onFill} onSend={vi.fn()} />);
    fireEvent.click(screen.getByTestId('needs-you-row-fill'));
    expect(onFill).toHaveBeenCalledWith('Open Swarm Out: 2 swarm out runs to accept or decide.');
  });

  it('a Hive item opens the Swarm Out tab on its settings view (where Hives are set up), never the App\'s Settings', () => {
    const show = vi.fn();
    setOverlayCtxBridge({ showSwarmOut: show });
    const opened: string[] = [];
    const on = (e: Event) => opened.push(e.type);
    window.addEventListener('swarm:open-swarm-out-settings', on);
    window.addEventListener('swarm:open-settings', on);
    try {
      const onFill = vi.fn();
      render(<NeedsYouRow onFill={onFill} onSend={vi.fn()} item={item({ id: 'aws_account:hive', source: 'aws_account',
        dispatch: { message: 'Open Swarm Out → Settings: 2 hives short.', context: { kind: 'swarm_out', view: 'settings' } } })} />);
      fireEvent.click(screen.getByTestId('needs-you-row-fill'));
      expect(opened).toEqual(['swarm:open-swarm-out-settings']);
      expect(show).not.toHaveBeenCalled();
      expect(onFill).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('swarm:open-swarm-out-settings', on);
      window.removeEventListener('swarm:open-settings', on);
    }
  });

  it('a Hive item where the Swarm Out tab cannot be reached is an ordinary prompt', () => {
    const onFill = vi.fn();
    render(<NeedsYouRow onFill={onFill} onSend={vi.fn()} item={item({ id: 'aws_account:hive', source: 'aws_account',
      dispatch: { message: 'Open Swarm Out → Settings: 2 hives short.', context: { kind: 'swarm_out', view: 'settings' } } })} />);
    fireEvent.click(screen.getByTestId('needs-you-row-fill'));
    expect(onFill).toHaveBeenCalledWith('Open Swarm Out → Settings: 2 hives short.');
  });

  it('a SwarmAI account item opens its settings page and fills nothing', () => {
    const opened: unknown[] = [];
    const listen = (e: Event) => opened.push((e as CustomEvent).detail);
    window.addEventListener('swarm:open-settings', listen);
    try {
      const onFill = vi.fn(); const onOpened = vi.fn();
      render(<NeedsYouRow item={item({ id: 'aws_account:needs_login', source: 'aws_account',
        dispatch: { message: 'Open Settings', context: { kind: 'aws_account', settings_tab: 'aws-account' } } })}
        onFill={onFill} onSend={vi.fn()} onOpened={onOpened} />);
      expect(screen.queryByTestId('needs-you-row-send')).toBeNull();
      fireEvent.click(screen.getByTestId('needs-you-row-fill'));
      expect(opened).toEqual([{ tab: 'aws-account' }]);
      // Settings is itself the overlay and takes this one's place: closing after it would
      // close Settings in the same tick
      expect(onOpened).not.toHaveBeenCalled();
      expect(onFill).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('swarm:open-settings', listen);
    }
  });

  it('a Bot item opens that Bot in Bots on its Work tab and fills nothing (design 2026-12-01-bots-entry §5)', () => {
    const opened: unknown[] = [];
    const listen = (e: Event) => opened.push((e as CustomEvent).detail);
    window.addEventListener('swarm:open-bot', listen);
    try {
      for (const kind of ['bot_review', 'bot_failing']) {
        const onFill = vi.fn(); const onOpened = vi.fn();
        render(<NeedsYouRow item={item({ id: `bot:inbox:${kind}`, source: 'bot',
          dispatch: { message: 'Open its page in Bots', context: { kind, bot: 'inbox' } } })}
          onFill={onFill} onSend={vi.fn()} onOpened={onOpened} />);
        expect(screen.queryByTestId('needs-you-row-send')).toBeNull();
        fireEvent.click(screen.getByTestId('needs-you-row-fill'));
        // Bots is itself the overlay and takes this one's place, like Settings
        expect(onOpened).not.toHaveBeenCalled();
        expect(onFill).not.toHaveBeenCalled();
        cleanup();
      }
      expect(opened).toEqual([{ bot: 'inbox', tab: 'work' }, { bot: 'inbox', tab: 'work' }]);
      // records changed outside the Bots page: where they are looked at and confirmed
      opened.length = 0;
      render(<NeedsYouRow item={item({ id: 'bot:inbox:changed', source: 'bot',
        dispatch: { message: 'Open it', context: { kind: 'bot_changed', bot: 'inbox' } } })}
        onFill={vi.fn()} onSend={vi.fn()} />);
      fireEvent.click(screen.getByTestId('needs-you-row-fill'));
      expect(opened).toEqual([{ bot: 'inbox', tab: 'settings' }]);
      cleanup();
      // a Bot item without a Bot id is an ordinary prompt
      const onFill = vi.fn();
      render(<NeedsYouRow item={item({ id: 'bot:x', source: 'bot',
        dispatch: { message: 'Look at it', context: { kind: 'bot_review' } } })} onFill={onFill} onSend={vi.fn()} />);
      fireEvent.click(screen.getByTestId('needs-you-row-fill'));
      expect(onFill).toHaveBeenCalledWith('Look at it');
    } finally {
      window.removeEventListener('swarm:open-bot', listen);
    }
  });

  it('any other item fills or sends its prompt', () => {
    const show = vi.fn();
    setOverlayCtxBridge({ showSwarmOut: show });
    const onFill = vi.fn(); const onSend = vi.fn();
    const other = item({ source: 'job', dispatch: { message: 'Look at the job', context: { kind: 'job' } } });
    render(<NeedsYouRow item={other} onFill={onFill} onSend={onSend} />);
    fireEvent.click(screen.getByTestId('needs-you-row-fill'));
    fireEvent.click(screen.getByTestId('needs-you-row-send'));
    expect(onFill).toHaveBeenCalledWith('Look at the job');
    expect(onSend).toHaveBeenCalledWith('Look at the job');
    expect(show).not.toHaveBeenCalled();
  });
});

describe('NeedsYouRow labels follow the interface language', () => {
  it('the source label and the send button read in Chinese when the interface is Chinese', async () => {
    const i18n = (await import('../../i18n')).default;
    await i18n.changeLanguage('zh');
    try {
      render(<NeedsYouRow item={item({ id: 'governance:GC1', source: 'governance', dispatch: { message: 'm' } })}
        onFill={vi.fn()} onSend={vi.fn()} />);
      expect(screen.getByText('规则提议')).toBeTruthy();
      expect(screen.getByTestId('needs-you-row-send').getAttribute('title')).toBe('直接发送');
    } finally {
      await i18n.changeLanguage('en');
    }
  });

  it('every backend source has a label in both languages', async () => {
    const en = (await import('../../i18n/locales/en.json')).default as { needYou: { source: Record<string, string> } };
    const zh = (await import('../../i18n/locales/zh.json')).default as { needYou: { source: Record<string, string> } };
    const sources: AttentionEntry['source'][] = ['escalation', 'paused_run', 'governance', 'job', 'job_digest',
      'db_recovery', 'ingestion', 'local_root', 'swarm_out', 'todo', 'aws_account', 'template_drift', 'inbox', 'bot',
      'ship', 'brain_skill'];
    for (const s of sources) {
      expect(en.needYou.source[s]).toBeTruthy();
      expect(zh.needYou.source[s]).toBeTruthy();
    }
  });
});
