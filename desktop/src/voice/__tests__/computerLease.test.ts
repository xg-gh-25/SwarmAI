/**
 * The computer_lease event shape (design 2026-12-18-computer-use §3.1) as the voice entry reads it
 * off the session events hub: both carriers the design names, and nothing else.
 */
import { describe, expect, it } from 'vitest';
import { parseComputerLease } from '../computerLease';

describe('parseComputerLease', () => {
  it('reads the event R1 emits: {state, app, session_id}', () => {
    expect(parseComputerLease({ type: 'computer_lease', state: 'active', app: 'Notes', session_id: 's1' }))
      .toEqual({ state: 'active', app: 'Notes', sessionId: 's1' });
    expect(parseComputerLease({ type: 'computer_lease', state: 'ended' }))
      .toEqual({ state: 'ended', app: null, sessionId: null });
  });

  it('falls back to the session whose stream carried it', () => {
    expect(parseComputerLease({ type: 'computer_lease', state: 'ended', sessionId: 'hub-s' }))
      .toEqual({ state: 'ended', app: null, sessionId: 'hub-s' });
  });

  it('reads the ui_command carrier, fields at the top or under target', () => {
    expect(parseComputerLease({ type: 'ui_command', cmd: 'computer_lease', state: 'active', app: 'Slack', session_id: 's2' }))
      .toEqual({ state: 'active', app: 'Slack', sessionId: 's2' });
    expect(parseComputerLease({ type: 'ui_command', cmd: 'computer_lease', target: { state: 'ended', session_id: 's2' } }))
      .toEqual({ state: 'ended', app: null, sessionId: 's2' });
  });

  it('is null for everything else', () => {
    expect(parseComputerLease({ type: 'ui_command', cmd: 'open_canvas', state: 'active' })).toBeNull();
    expect(parseComputerLease({ type: 'computer_lease', state: 'paused' })).toBeNull();
    expect(parseComputerLease({ type: 'assistant', content: [] })).toBeNull();
    expect(parseComputerLease(null)).toBeNull();
    expect(parseComputerLease('computer_lease')).toBeNull();
  });
});
