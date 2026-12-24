/**
 * A turn that could not reach the model and the reply that went on after it, in one
 * message (deriveTurnView, turnZones; backend core/model_wait).
 *
 * Questions: is the last blocked turn the card, with the raw error and its time? Once the
 * reply went on, is there one line where it stopped, not an error, not part of what Copy
 * copies, and the answer after it? Refused twice before it went on: still one line?
 * Refused again: only the card? Does a line stand on its own next to tool work?
 */
import { describe, expect, it } from 'vitest';
import type { ContentBlock } from '../../types';
import { deriveTurnView } from './turnView';
import { turnZones } from './turnZones';

const blocked = (at: string) => ({ type: 'turn_outcome', ended: 'error', code: 'MODEL_REGION_BLOCKED', at,
  message: 'The model refuses requests from this network.', detail: 'API Error: 400 …' } as unknown as ContentBlock);
const done = { type: 'turn_outcome', ended: 'completed' } as unknown as ContentBlock;
const text = (s: string) => ({ type: 'text', text: s } as ContentBlock);
const shape = (content: ContentBlock[]) => deriveTurnView(content, false).units
  .map((u) => (u.kind === 'note' && u.resumed ? 'resumed' : 'text' in u ? u.text : u.kind));

describe('a turn that could not reach the model', () => {
  it('is the card while it is the last one', () => {
    const view = deriveTurnView([text('Working on it.'), blocked('t1')], false);
    expect(view.failure).toEqual({ code: 'MODEL_REGION_BLOCKED', message: 'The model refuses requests from this network.',
      detail: 'API Error: 400 …', at: 't1' });
    expect(shape([text('Working on it.'), blocked('t1')])).toEqual(['Working on it.']);
  });

  it('leaves one quiet line once the reply went on', () => {
    const content = [text('Working on it.'), blocked('t1'), text('The answer.'), done];
    expect(shape(content)).toEqual(['Working on it.', 'resumed', 'The answer.']);
    const view = deriveTurnView(content, false);
    expect(view.failure).toBeUndefined();
    expect(view.copyText).toBe('Working on it.\n\nThe answer.');
    const line = turnZones(view, false).find((z) => z.kind === 'text' && z.resumed);
    expect(line).toMatchObject({ role: 'note', text: '' });
  });

  it('refused twice, then answered: one line', () => {
    expect(shape([blocked('t1'), blocked('t2'), text('The answer.'), done])).toEqual(['resumed', 'The answer.']);
  });

  it('refused again: only the card, for the latest turn', () => {
    const view = deriveTurnView([blocked('t1'), blocked('t2')], false);
    expect(view.failure?.at).toBe('t2');
    expect(view.units).toEqual([]);
  });

  it('stands between the tool work before it and after it', () => {
    const call = (id: string) => ({ type: 'tool_use', id, name: 'Bash', input: {} } as unknown as ContentBlock);
    const result = (id: string) => ({ type: 'tool_result', toolUseId: id, content: 'ok' } as unknown as ContentBlock);
    const zones = turnZones(deriveTurnView([call('a'), result('a'), blocked('t1'), call('b'), result('b'), text('Done.'), done], false), false);
    expect(zones.map((z) => (z.kind === 'text' && z.resumed ? 'resumed' : z.kind))).toEqual(['phase', 'resumed', 'phase', 'text']);
  });
});
