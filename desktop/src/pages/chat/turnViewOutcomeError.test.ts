/**
 * A turn that ended in an error shows the error once (deriveTurnView, the persisted
 * `turn_outcome` block and the stream handler's `_liveError` line).
 *
 * Questions: after a reload (no live line) is the last turn's error the error card
 * (view.failure) and not a line? Live (the line and the outcome both present) is it shown
 * once, by the outcome card once it arrives? An earlier failed turn: a line where it ended, no card? A turn persisted with the
 * CLI's own "API Error" line as text: once? A completed turn: nothing added? A turn the
 * person stopped whose old outcome says `error`: no card, no line? A turn a restart cut:
 * the restart card while it is the last, nothing once it went on or was stopped?
 */
import { describe, it, expect } from 'vitest';
import { deriveTurnView } from './turnView';
import type { ContentBlock } from '../../types';

const MSG = 'API Error: 400 The scripted model refused this request.';
const outcome = (ended: string, message: string | null = MSG) =>
  ({ type: 'turn_outcome', ended, message } as unknown as ContentBlock);
const shown = (content: ContentBlock[]) => deriveTurnView(content, false).units
  .filter((u) => 'text' in u && typeof u.text === 'string' && u.text.includes(MSG));

describe('a turn the person stopped', () => {
  const stop = { type: 'turn_stop', at: 'T', calls: [] } as unknown as ContentBlock;

  it('is stopped, not failed, also where its outcome was recorded as an error', () => {
    const view = deriveTurnView([{ type: 'text', text: 'Working.' } as ContentBlock, stop, outcome('error')], false);
    expect(view.failure).toBeUndefined();
    expect(view.units.map((u) => ('text' in u ? u.text : u.kind))).toEqual(['Working.']);
    expect(view.stoppedMarker).toBe(true);
  });

  it('a later turn in the same message that failed is still a failure', () => {
    expect(deriveTurnView([stop, outcome('none', null), outcome('error')], false).failure).toEqual({ message: MSG });
  });

  it('stopping background agents after the turn does not hide its error', () => {
    const agents = { type: 'turn_stop', turn: false, calls: [], agents: [] } as unknown as ContentBlock;
    expect(deriveTurnView([agents, outcome('error')], false).failure).toEqual({ message: MSG });
  });
});

describe('a turn a restart cut', () => {
  const cut = outcome('daemon_stopped', null);

  it('gives the restart card while nothing came after it', () => {
    expect(deriveTurnView([{ type: 'text', text: 'Working.' } as ContentBlock, cut], false).failure)
      .toEqual({ code: 'DAEMON_STOPPED', message: '' });
  });

  it('says nothing once a turn went on after it, or when the person had stopped it', () => {
    expect(deriveTurnView([cut, { type: 'text', text: 'Done.' } as ContentBlock, outcome('completed')], false).failure)
      .toBeUndefined();
    expect(deriveTurnView([{ type: 'turn_stop', calls: [] } as unknown as ContentBlock, cut], false).failure)
      .toBeUndefined();
  });
});

describe('a turn that ended in an error', () => {
  it('after a reload the last turn\'s persisted outcome becomes the error card, not a line', () => {
    const block = { ...(outcome('error') as object), code: 'MODEL_ERROR', suggested_action: 'Send it again.' } as ContentBlock;
    const view = deriveTurnView([block], false);
    expect(shown([block])).toHaveLength(0);
    expect(view.failure).toEqual({ code: 'MODEL_ERROR', message: MSG, suggestedAction: 'Send it again.' });
  });

  it('an outcome saved before the suggested action was kept still gives the card', () => {
    expect(deriveTurnView([outcome('error')], false).failure).toEqual({ message: MSG });
  });

  it('live, once the outcome arrives after the stream handler line, the outcome is the card', () => {
    // the live line may say it in other words than the outcome (a friendlier message)
    const live = { type: 'text', text: '⚠️ The model refused the request.', _liveError: true } as ContentBlock;
    const block = { ...(outcome('error') as object), suggested_action: 'Send it again.' } as ContentBlock;
    const view = deriveTurnView([live, block], false);
    expect(view.units.filter((u) => 'text' in u && String(u.text).startsWith('⚠️'))).toHaveLength(0);
    expect(view.failure).toEqual({ message: MSG, suggestedAction: 'Send it again.' });
  });

  it('live, before the outcome arrives, the stream handler line stays', () => {
    const live = { type: 'text', text: `⚠️ ${MSG}`, _liveError: true } as ContentBlock;
    expect(shown([live])).toHaveLength(1);
    // an outcome with no message cannot say it: the line stays
    expect(shown([live, outcome('error', null)])).toHaveLength(1);
  });

  it('an earlier turn\'s live line becomes its outcome\'s line, once', () => {
    const live = { type: 'text', text: `⚠️ ${MSG}`, _liveError: true } as ContentBlock;
    const view = deriveTurnView([live, outcome('error'), { type: 'text', text: 'Later answer.' } as ContentBlock,
      outcome('completed')], false);
    expect(view.units.map((u) => ('text' in u ? u.text : u.kind))).toEqual([`⚠️ ${MSG}`, 'Later answer.']);
    expect(view.failure).toBeUndefined();
  });

  it('a turn persisted with the CLI line as text shows it once', () => {
    expect(shown([{ type: 'text', text: MSG } as ContentBlock, outcome('error')])).toHaveLength(1);
  });

  it('a completed turn or an error without a message adds nothing', () => {
    expect(deriveTurnView([{ type: 'text', text: 'Done.' } as ContentBlock, outcome('completed')], false).units)
      .toHaveLength(1);
    expect(deriveTurnView([outcome('error', null)], false).units).toHaveLength(0);
    expect(deriveTurnView([outcome('error', null)], false).failure).toBeUndefined();
  });

  it('an earlier failed turn shows its error where it ended, before a later turn', () => {
    const units = deriveTurnView([
      outcome('error'),
      { type: 'text', text: 'Later answer.' } as ContentBlock,
      outcome('completed'),
    ], false).units.map((u) => ('text' in u ? u.text : u.kind));
    expect(units).toEqual([`⚠️ ${MSG}`, 'Later answer.']);
    expect(deriveTurnView([outcome('error'), { type: 'text', text: 'Later answer.' } as ContentBlock,
      outcome('completed')], false).failure).toBeUndefined();   // its card would act on a turn that is over
  });

  it('a later turn with no text of its own (stopped at once) still makes the error an earlier turn\'s', () => {
    const view = deriveTurnView([outcome('error'), { type: 'turn_stop', at: 'T' } as ContentBlock,
      outcome('none')], false);
    expect(view.failure).toBeUndefined();
    expect(view.units.map((u) => ('text' in u ? u.text : u.kind))).toEqual([`⚠️ ${MSG}`]);
  });

  it('a later turn that quotes the message does not hide the earlier error', () => {
    const units = shown([outcome('error'), { type: 'text', text: `It said: ${MSG}` } as ContentBlock, outcome('completed')]);
    expect(units).toHaveLength(2);
  });
});
