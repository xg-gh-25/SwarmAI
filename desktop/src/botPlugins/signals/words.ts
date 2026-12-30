/** words: what a feed is called. */
const FEED_NAMES: Record<string, string> = {
  rss: 'RSS', 'hacker-news': 'Hacker News', 'github-releases': 'GitHub Releases',
  'github-trending': 'GitHub Trending', 'github-rising': 'GitHub Rising', 'hugging-face': 'Hugging Face',
  'github-community': 'GitHub Community',
  'github-people': 'GitHub People', 'weibo-trending': 'Weibo', trending: 'Trending',
};

/** The feed name of a trend item: `feed:hacker-news` → "Hacker News"; a type the app
 *  does not know is its words capitalised; a trend item from another channel keeps its
 *  channel label. */
export function feedLabel(sourceKind: string, channelLabel: string): string {
  const k = (sourceKind || '').toLowerCase();
  if (!k.startsWith('feed:')) return channelLabel || sourceKind;
  const type = k.slice(5);
  return FEED_NAMES[type] ?? type.split(/[-_]/).filter(Boolean).map((w) => w[0].toUpperCase() + w.slice(1)).join(' ');
}
