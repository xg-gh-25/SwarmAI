/** What a file of the library is called, who it is from, and the day it belongs to. */
import { describe, expect, it } from 'vitest';
import { groupByDay, readableName, sourceCounts, type RecentItem } from './libraryRecent';

const noon = (daysAgo: number) => { const d = new Date(); d.setHours(12, 0, 0, 0); d.setDate(d.getDate() - daysAgo); return d; };
const item = (daysAgo: number): RecentItem => ({ path: `Knowledge/a${daysAgo}.md`, category: 'x', mtime: noon(daysAgo).getTime() / 1000, size: 1, source: 'chat' });

describe('libraryRecent', () => {
  it('strips the extension, a leading date and a unit suffix; dashes become spaces', () => {
    expect(readableName('Knowledge/Mockups/2026-11-24-cm-library-redesign.html')).toBe('cm library redesign');
    expect(readableName('Knowledge/Notes/publish-py-drops-cand-0b5436b57671a481-unit.md')).toBe('publish py drops');
    expect(readableName('Knowledge/DailyActivity/2026-11-24.md')).toBe('2026-11-24');
    expect(readableName('Knowledge/Library/Links/aws.amazon.com.md')).toBe('aws.amazon.com');
  });

  it('counts by source from the feed, or from the items of an older feed (session / you are chat)', () => {
    expect(sourceCounts({ items: [], by_source: { cdf: 2, chat: 2, job: 2 } })).toEqual({ cdf: 2, chat: 2, job: 2 });
    expect(sourceCounts({ items: [{ source: 'session' }, { source: 'you' }, { source: 'job' }, { source: 'cdf' }] })).toEqual({ cdf: 1, chat: 2, job: 1 });
    expect(sourceCounts(undefined)).toEqual({ cdf: 0, chat: 0, job: 0 });
  });

  it('groups by local day, newest first: today, yesterday, then MM-DD', () => {
    const groups = groupByDay([item(2), item(0), item(1), item(0)], { today: 'T', yesterday: 'Y' });
    const d = noon(2);
    expect(groups.map((g) => [g.label, g.items.length])).toEqual([['T', 2], ['Y', 1],
      [`${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`, 1]]);
  });
});
