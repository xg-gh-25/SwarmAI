/**
 * The overlay state machine (design 2026-12-18-computer-use §3.5): listening → recognised text →
 * "operating <app>" (lease active) → result; lease ended; Stop.
 */
import { describe, expect, it } from 'vitest';
import {
  describe as view,
  INITIAL_OVERLAY_STATE,
  overlayVisible,
  reduceOverlay,
  type VoiceOverlayEvent,
  type VoiceOverlayState,
} from '../overlayState';

const run = (events: VoiceOverlayEvent[], from: VoiceOverlayState = INITIAL_OVERLAY_STATE) =>
  events.reduce(reduceOverlay, from);

describe('voice overlay state', () => {
  it('walks a voice task through listening, recognised text, operating, result', () => {
    let s = run([{ type: 'ptt_pressed' }]);
    expect(s.phase).toBe('listening');
    expect(view(s).statusKey).toBe('voice.overlay.listening');
    expect(overlayVisible(s)).toBe(true);

    s = run([{ type: 'ptt_released' }], s);
    expect(view(s).statusKey).toBe('voice.overlay.transcribing');

    s = run([{ type: 'transcript', text: '在 Notes 里新建一条' }], s);
    expect(s.phase).toBe('working');
    expect(view(s)).toMatchObject({ statusKey: 'voice.overlay.heard', detail: '在 Notes 里新建一条', showStop: false });

    s = run([{ type: 'lease_active', app: 'Notes', sessionId: 'voice' }], s);
    expect(view(s)).toMatchObject({ statusKey: 'voice.overlay.operating', statusValues: { app: 'Notes' }, showStop: true });

    s = run([{ type: 'lease_ended', sessionId: 'voice' }], s);
    expect(s.lease).toBeNull();
    expect(view(s).showStop).toBe(false);
    expect(view(s).statusKey).toBe('voice.overlay.heard');          // the task is still running

    s = run([{ type: 'result', text: 'Created the note.' }], s);
    expect(view(s)).toMatchObject({ statusKey: 'voice.overlay.done', detail: 'Created the note.' });

    s = run([{ type: 'dismiss' }], s);
    expect(overlayVisible(s)).toBe(false);
  });

  it('Stop is offered only while a lease is active, and shows stopping until it ends', () => {
    let s = run([{ type: 'stop_requested' }]);
    expect(s.stopping).toBe(false);                                 // nothing to stop
    s = run([{ type: 'lease_active', app: 'TextEdit', sessionId: 't1' }, { type: 'stop_requested' }]);
    expect(view(s)).toMatchObject({ statusKey: 'voice.overlay.stopping', showStop: true, stopping: true });
    s = run([{ type: 'lease_ended', sessionId: 't1' }], s);
    expect(s.stopping).toBe(false);
    expect(view(s).showStop).toBe(false);
    expect(overlayVisible(s)).toBe(false);
  });

  it('a lease from a typed tab shows without a voice task, and dismiss keeps it', () => {
    let s = run([{ type: 'lease_active', app: 'Slack', sessionId: 'tab-1' }]);
    expect(overlayVisible(s)).toBe(true);
    s = run([{ type: 'dismiss' }], s);
    expect(s.lease).not.toBeNull();
    expect(view(s).showStop).toBe(true);
  });

  it('an ended event of another session leaves the shown lease', () => {
    const s = run([{ type: 'lease_active', app: 'Notes', sessionId: 'a' }, { type: 'lease_ended', sessionId: 'b' }]);
    expect(s.lease?.app).toBe('Notes');
    expect(run([{ type: 'lease_ended', sessionId: null }], s).lease).toBeNull();
  });

  it('pressing the key again starts a new task without losing an operation in progress', () => {
    const s = run([
      { type: 'ptt_pressed' }, { type: 'ptt_released' }, { type: 'transcript', text: 'one' },
      { type: 'lease_active', app: 'Notes', sessionId: 'v' }, { type: 'ptt_pressed' },
    ]);
    expect(s.phase).toBe('listening');
    expect(s.transcript).toBeNull();
    expect(s.lease?.app).toBe('Notes');
  });

  it('failures and late events', () => {
    let s = run([{ type: 'ptt_pressed' }, { type: 'ptt_released' }, { type: 'failed', message: 'Recording too short' }]);
    expect(view(s)).toMatchObject({ statusKey: 'voice.overlay.failed', detail: 'Recording too short' });
    // a result with no task running changes nothing
    expect(run([{ type: 'result', text: 'x' }])).toBe(INITIAL_OVERLAY_STATE);
    // a failure after the task finished does not overwrite its result
    s = run([{ type: 'ptt_pressed' }, { type: 'ptt_released' }, { type: 'transcript', text: 't' }, { type: 'result', text: 'ok' }, { type: 'failed', message: 'late' }]);
    expect(s.phase).toBe('done');
  });
});
