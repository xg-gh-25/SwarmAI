/** Waiting — a review Bot on the overview of Bots: the changes that wait for the person's review
 *  and approval, each with the way to it. */
import { useTranslation } from 'react-i18next';
import { HomePart, NoRows, ROWS } from '../../components/bots/homeParts';
import { useBots } from '../../components/bots/kit';
import type { BotRow } from '../../components/bots/botPlugin';
import { adviceText, changeId, readText, siteOf, titleOf, waitingOf } from '../../components/bots/reviewText';
import { useReviews } from '../../components/bots/useReviews';
import { webUrl } from '../../components/inbox/parts';
import { Act, Face } from '../../components/look';
import { openExternal } from '../../utils/openExternal';
import { APPROVE } from './kinds';

export function Waiting({ row: r }: { row: BotRow }) {
  const { t } = useTranslation();
  const { notify } = useBots();
  const q = useReviews(r.key, r.row?.last_wake_at);
  const waiting = waitingOf(q.data?.rows ?? []);
  const open = (url: string) => {
    const to = webUrl(url);
    const failed = () => notify(t('ui.BotsReview.openFailed', { url }));
    if (to) openExternal(to).catch(failed); else failed();
  };
  return (
    <HomePart r={r} of={APPROVE} more={waiting.length - ROWS}>
      {!waiting.length && <NoRows q={q} />}
      {waiting.slice(0, ROWS).map((x) => (
        <div key={changeId(x)} className="lk-row" data-testid="bots-approve">
          <Face name={x.author || x.change} small />
          <span className="lk-say"><b className="lk-cut font-semibold">{titleOf(x)}</b><small className="lk-cut">{[adviceText(x, t), x.author, x.change, readText(x, t)].filter(Boolean).join(' · ')}</small></span>
          <Act small out onClick={() => open(x.url)}>{t(x.advice === 'approve' ? 'ui.BotReviewTable.goApprove' : 'ui.BotReviewTable.goLook', { site: siteOf(x) })}</Act>
        </div>
      ))}
    </HomePart>
  );
}
