/** A pick handed to chat stays data: everything a feed said is inside one fence nothing in it can
 *  close (components/inbox/chatPrompt). */
import { describe, expect, it } from 'vitest';
import { askPrompt, learnPrompt } from '../prompts';

/** The text between the first fence line and its closing fence. */
function fencedRegion(prompt: string): { fence: string; inside: string; outside: string } {
  const open = /^(`{3,})external-message$/m.exec(prompt)!;
  const fence = open[1];
  const start = open.index + open[0].length + 1;
  const close = prompt.indexOf(`\n${fence}`, start);
  return { fence, inside: prompt.slice(start, close), outside: prompt.slice(0, open.index) + prompt.slice(close + fence.length + 1) };
}

describe('a pick in a prompt', () => {
  it('the learn prompt fences the trend point the same way', () => {
    const p = learnPrompt({ title: 'T ````', why: 'because', source_label: 'RSS', item_id: null, url: 'https://x.test', sources: [] });
    const { fence, inside } = fencedRegion(p);
    expect(fence.length).toBe(5);
    expect(inside).toContain('https://x.test');
  });

  it('a pick that cites several entries carries the link of each, inside the fence', () => {
    const source = (n: number) => ({ title: `Entry ${n}`, source_label: 'rss', item_id: `i${n}`, url: `https://x.test/${n}` });
    const point = { title: 'T', why: 'because', source_label: 'rss', item_id: 'i1', url: 'https://x.test/1', sources: [source(1), source(2)] };
    for (const p of [learnPrompt(point), askPrompt(point)]) {
      const { inside, outside } = fencedRegion(p);
      expect(inside).toContain('Entry 1: https://x.test/1\nEntry 2: https://x.test/2');
      expect(outside).not.toContain('x.test');
    }
    expect(learnPrompt(point)).toContain('save each as a reference');
    expect(learnPrompt({ ...point, sources: [source(1)] })).not.toContain('save each');
  });
});
