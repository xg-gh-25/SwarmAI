/** Reviewing code changes, as the Bots page takes it in (components/bots/botPlugin): for every Bot
 *  that reads them, whoever made it. Its page and its sources load when they are opened. */
import { createElement, lazy } from 'react';
import type { BotPlugin } from '../../components/bots/botPlugin';
import { REVIEW_INPUT, isReviewBot, isReviewRow } from './BotsReview';
import type { BotDetail } from '../../services/bots';
import { reviewService, type ReviewReport } from './api';
import { DraftScope, MethodText, methodShown, ReviewsRow, RunRows, RunsBar } from './inPlace';
import { APPROVE } from './kinds';
import { Waiting } from './Waiting';

const Sources = lazy(() => import('./BotReviewSources').then((m) => ({ default: m.ReviewSourcesGroup })));

export const review: BotPlugin = {
  ids: [],
  icon: 'rate_review',
  Page: lazy(() => import('./ReviewPage').then(({ ReviewPage }) => ({ default: ({ bot }: { bot?: BotDetail }) => bot && createElement(ReviewPage, { bot }) }))),
  needsBot: true,
  waits: [APPROVE],
  Waiting,
  adds: { to: isReviewBot, Row: ReviewsRow, Group: Sources },
  refresh: { of: (_id, bot) => !!bot && (bot.accepted.inputs ?? bot.definition.inputs).includes(REVIEW_INPUT), run: (id) => reviewService.refreshReviews(id), reads: 'bots' },
  accepts: { shown: methodShown, Text: MethodText },
  Draft: DraftScope,
  runs: { mine: isReviewRow, words: (count, t) => t('ui.BotsReview.reviewed', { count }), Rows: RunRows, Head: RunsBar },
  week: ({ reviews: r }: ReviewReport, t) => (r ? [r.reviewed > 0 && t('ui.BotReport.reviewed', { count: r.reviewed }), r.published > 0 && t('ui.BotReport.published', { count: r.published }),
    r.kept > 0 && t('ui.BotReport.kept', { count: r.kept })].filter((x) => x !== false) : []),
  AddSource: Sources,
};
