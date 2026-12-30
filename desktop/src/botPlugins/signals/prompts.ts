/** prompts: what External Signals hands to a chat, a pick as data (components/inbox/chatPrompt). */
import { asMessage } from '../../components/inbox/chatPrompt';
import type { TrendPoint } from '../../services/inbox';

/** A pick as data: what it says, then the link of each entry it cites. */
function pickText(p: TrendPoint): string {
  const links = p.sources.length > 1 ? p.sources.map((s) => [s.title, s.url].filter(Boolean).join(': ')) : [p.url];
  return [p.title, p.why, ...links].filter(Boolean).join('\n');
}

/** The prompt for "learn into the Brain": the learn-content skill reads the link, the
 *  summary line travels as data. */
export function learnPrompt(point: TrendPoint): string {
  const each = point.sources.length > 1 ? ' It has several links: save each as a reference of its own.' : '';
  return `Learn this into the Brain with s_learn-content, as external content.${each}\n${asMessage(pickText(point))}`;
}

/** The prompt for asking about one of the day's picks. */
export function askPrompt(point: TrendPoint): string {
  return `An entry External Signals picked today.\n${asMessage(pickText(point))}\n\n`;
}
