/** row: GitHub Community where it is one Bot among others. All of it is words: it adds nothing to a
 *  number on the page or the left nav. */
import { useTranslation } from 'react-i18next';
import type { HomeLine } from '../../components/bots/botPlugin';
import { waitWords, type WaitKind } from '../../components/bots/waits';
import type { RosterRow } from '../../services/bots';

const POST: WaitKind = { kind: 'post', text: waitWords('post') };
const ANSWER: WaitKind = { kind: 'answer', text: waitWords('answer') };
export const WAITS = [POST, ANSWER];

export function useHome({ waits }: RosterRow): HomeLine {
  const { t } = useTranslation();
  const [post, answer] = WAITS.map((k) => (waits[k.kind] ? k.text('long', waits[k.kind], t) : ''));
  return { text: post || answer, sub: post && answer };
}
