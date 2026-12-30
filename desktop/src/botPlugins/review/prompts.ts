/** prompts: what a review Bot's page hands to a chat, a review comment as data (components/inbox/chatPrompt). */
import { asMessage } from '../../components/inbox/chatPrompt';

/** The prompt for having a review comment followed up: the Bot's comment and where it is
 *  travel as data. */
export function reviewFollowPrompt(c: { change: string; url: string; author: string; title: string; where: string; body: string }): string {
  const meta = [`Change: ${c.change}`, c.url && `Link: ${c.url}`, c.author && `Author: ${c.author}`,
    c.where && `Where: ${c.where}`, `Comment: ${c.title}`].filter(Boolean);
  return 'A review Bot of mine found this problem, and the change was merged with it unfixed. Check on the current code '
    + `whether it is still there, then tell me what you propose; change nothing before I agree.\n${asMessage([...meta, '', c.body].join('\n'), 'review-comment')}`;
}
