/**
 * BotKeptComments — the comments a review Bot kept for the person (backend
 * core/bots/review.kept_comments, GET /api/bots/{id}/kept-comments): when its policy keeps
 * drafting the person's, the checked comments are not written on the change, and this is
 * where the person reads them to post the ones they agree with. Nothing when there are none.
 * A Bot that reads the code-review input has the ones of its week's changes in its Work
 * page's 只给你看 group (BotReviewTable), with this whole list collapsed below it.
 * Grouped by change and revision; each comment says where it goes (a file and its lines,
 * or the whole change), whether it blocks, and its text, plain (never a link or HTML).
 *
 * @exports BotKeptComments
 */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { overlayQuery } from './overlayQueries';
import { SectionLabel, Hint } from '../overlay';
import type { KeptComment } from '../../services/bots';

const muted = 'text-[var(--color-text-muted)]';

function where(c: KeptComment, whole: string): string {
  if (!c.file) return whole;
  return c.end_line && c.end_line !== c.line ? `${c.file}:${c.line}-${c.end_line}` : `${c.file}:${c.line}`;
}

export function BotKeptComments({ botId }: { botId: string }) {
  const { t } = useTranslation();
  const q = useQuery(overlayQuery.botKeptComments(botId));
  const comments = q.data ?? [];
  if (comments.length === 0) return null;
  const groups: Array<{ key: string; change: string; revision: number; items: KeptComment[] }> = [];
  for (const c of comments) {
    const key = `${c.change}@${c.revision}`;
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.items.push(c);
    else groups.push({ key, change: c.change, revision: c.revision, items: [c] });
  }
  return (
    <section className="flex flex-col gap-3" data-testid="bot-kept-comments">
      <SectionLabel>{t('ui.BotsOverlay.keptTitle')}</SectionLabel>
      <Hint>{t('ui.BotsOverlay.keptHint')}</Hint>
      {groups.map((g) => (
        <div key={g.key} className="flex flex-col gap-2" data-testid={`bot-kept-${g.key}`}>
          <span className="text-body font-medium">{t('ui.BotsOverlay.keptChange', { change: g.change, revision: g.revision })}</span>
          {g.items.map((c, i) => (
            <div key={i} className="flex flex-col gap-1 pl-3">
              <span className={`font-mono text-small ${muted}`}>
                {where(c, t('ui.BotsOverlay.keptWhole'))}{c.blocking ? ` · ${t('ui.BotsOverlay.keptBlocking')}` : ''}
              </span>
              <div className="text-small whitespace-pre-wrap" data-testid="bot-kept-body">{c.body}</div>
            </div>
          ))}
        </div>
      ))}
    </section>
  );
}
