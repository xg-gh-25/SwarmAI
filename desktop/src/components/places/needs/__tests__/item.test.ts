/** What an item is about (../item): one heading, and nothing said twice. */
import { describe, expect, it } from 'vitest';
import type { AttentionEntry } from '../../../../services/attention';
import { faceOf, keyOf, kindOf, promptOf } from '../item';
import { item, waiting } from './backend';

const it_ = (kind: string, over: Record<string, unknown> = {}) => item('x', 'job', { kind }, over) as unknown as AttentionEntry;

describe('faceOf', () => {
  it('Swarm’s work and a question are named by their summary, the title adds to it', () => {
    expect(faceOf(it_('job', { title: 'A job keeps failing', summary: 'Evening scan', detail: 'timeout' }))).toEqual({ head: 'Evening scan', more: 'A job keeps failing', why: 'timeout' });
  });
  it('a summary that only repeats the detail gives way to the title, and is said once', () => {
    expect(faceOf(it_('stalled', { title: 'It stopped moving', summary: 'waits 16 h', detail: 'waits 16 h' }))).toEqual({ head: 'It stopped moving', more: '', why: 'waits 16 h' });
  });
  it('a ToDo is named by its own name, not by the question or the reason', () => {
    expect(faceOf(waiting('t1') as unknown as AttentionEntry)).toEqual({ head: 'todo t1', more: '', why: 'Swarm says this is done.' });
  });
  it('a rule is named by its title, not by how often it was seen', () => {
    expect(faceOf(it_('governance', { title: 'Read first', summary: 'Seen 3 times' })).head).toBe('Read first');
  });
  it('a held push asks its own question; a long one stays the reason under the title', () => {
    expect(faceOf(it_('ship_hold', { title: 'T', summary: 'app', detail: 'Push it?' }))).toEqual({ head: 'Push it?', more: 'app', why: '' });
    expect(faceOf(it_('ship_hold', { title: 'T', summary: 'app', detail: 'x'.repeat(161) }))).toEqual({ head: 'T', more: 'app', why: 'x'.repeat(161) });
  });
});

it('one without data or a prompt is still an item', () => {
  const bare = { ...it_('job'), dispatch: undefined } as unknown as AttentionEntry;
  expect([kindOf(bare), promptOf(bare), keyOf(bare)]).toEqual(['', 'title of x', 'x']);
});
