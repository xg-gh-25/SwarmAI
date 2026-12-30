/**
 * feedLabel: a trend item is named by its feed; an item stored from a feed type the app no
 * longer has shows readable words, never the raw type code.
 */
import { describe, expect, it } from 'vitest';
import { feedLabel } from '../words';

describe('feedLabel', () => {
  it.each([
    ['feed:hacker-news', 'Hacker News'],
    ['feed:weibo-trending', 'Weibo'],
    ['feed:github-rising', 'GitHub Rising'],
    ['feed:hugging-face', 'Hugging Face'],
    ['feed:eastmoney-market', 'Eastmoney Market'],
    ['feed:web-search', 'Web Search'],
  ])('%s is shown as %s', (kind, label) => {
    expect(feedLabel(kind, 'Feeds')).toBe(label);
  });

  it('an item of another channel keeps its channel label', () => {
    expect(feedLabel('github', 'GitHub')).toBe('GitHub');
  });
});
