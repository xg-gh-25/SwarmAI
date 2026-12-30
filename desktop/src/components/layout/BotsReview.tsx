/**
 * BotsReview — what a review Bot adds to the Bots page (design
 * docs/design/2026-12-08-bots-review.md §3.9, against the API shapes of §8; mock
 * docs/design/2026-12-08-bots-review-mockup.html). A reply Bot renders none of it.
 *
 * - `EveryChange`: the sources of which it reviews every change the person is asked to review
 *   (bot.yaml `review.every_change_from`), each with the moment it counts from. In the enable
 *   form and in the settings, before the packages, which then say what the other sources give.
 * - `ReviewScope`: in a review draft's enable form, what it reviews (the packages or repos,
 *   recorded when it is enabled) and the method file it runs by: its name and hash, the text
 *   one click away (a copy of it is kept when the Bot is enabled, §3.6).
 * - `ReviewBarLine`: the Bot's review bar (bot.yaml `review`): the lowest confidence that is
 *   a comment, the severities that may be, whether a clean change gets a summary or nothing,
 *   and how long a new revision waits. In the enable form and on the Bot's page; never
 *   marked looser (it only makes the Bot quieter or earlier).
 * - `ReviewRows`: under a wake, one row per change it reviewed: the change's link, the Bot's
 *   view (the model's, said as the Bot's), the findings count, and published, only drafted
 *   with the reason, or a publish nobody can say the outcome of.
 * - `PublishedComments`: in 设置 beside Pause, every comment it published in the person's
 *   name in the last 30 days, newest first (GET /bots/{id}/published-comments); shown only
 *   when it has published.
 *
 * @exports EveryChange, packagesCount, ReviewScope, ReviewBarLine, ReviewRows, PublishedComments, isReviewDraft, isReviewBot
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from './overlayQueries';
import { OverlayError } from './OverlayState';
import { fmtTs } from './overlayShell';
import { SectionLabel, Hint } from '../overlay';
import { openExternal } from '../../utils/openExternal';
import type { BotDetail, DraftView, ReviewBar, ReviewRow } from '../../services/bots';
import { REVIEW_INPUT, reviewViewWords, type T } from './botsText';

const muted = 'text-[var(--color-text-muted)]';
const pre = 'font-mono text-small whitespace-pre-wrap rounded-md border border-[var(--color-border)] p-2 max-h-64 overflow-y-auto';
/** How much of a hash is shown (the whole one is its tooltip). */
const SHA_SHOWN = 12;

/** A draft that reviews changes: it reads the code-review input, or names a method or a scope. */
export const isReviewDraft = (v: DraftView): boolean =>
  v.inputs.includes(REVIEW_INPUT) || !!v.method || (v.review_scope?.length ?? 0) > 0;

/** A Bot that reviews changes: it reads (or its bot.yaml names) the code-review input, or a
 *  wake of it reviewed. Either is enough: what it published stays listed after the input is
 *  taken away. */
export const isReviewBot = (b: BotDetail): boolean =>
  (b.accepted.inputs ?? []).includes(REVIEW_INPUT) || b.definition.inputs.includes(REVIEW_INPUT)
  || b.reviewed === true;

/** A change as a link (opened in the browser), or as plain text when it has no URL; a link
 *  that cannot be opened says so, with the address to copy. */
function ChangeLink({ change, revision, url, t, testid }: { change: string; revision: number; url: string; t: T; testid: string }) {
  const [failed, setFailed] = useState(false);
  const label = t('ui.BotsReview.change', { change, revision });
  if (!url) return <span className="w-48 shrink-0 truncate" title={label} data-testid={testid}>{label}</span>;
  return (
    <>
      <button type="button" className="w-48 shrink-0 truncate text-left text-[var(--color-primary)] hover:underline focus-visible:underline"
        title={t('ui.BotsReview.openChange', { url })} data-testid={testid}
        onClick={() => { setFailed(false); openExternal(url).catch(() => setFailed(true)); }}>{label}</button>
      {failed && (
        <span className="basis-full select-all text-[var(--color-status-warning)]" role="alert" data-testid={`${testid}-failed`}>
          {t('ui.BotsReview.openFailed', { url })}</span>
      )}
    </>
  );
}

/** The review bar in one short list: each value the Bot enforces, said as what it does. */
export function ReviewBarLine({ bar, t }: { bar: ReviewBar; t: T }) {
  return (
    <div className="flex flex-col gap-0.5 text-small" data-testid="bot-review-bar">
      <span className={muted}>{t('ui.BotsReview.barTitle')}</span>
      <ul className="flex flex-col gap-0.5">
        <li data-testid="bot-review-bar-confidence">{t('ui.BotsReview.barConfidence', { n: bar.min_confidence })}</li>
        <li data-testid="bot-review-bar-severities">
          {t('ui.BotsReview.barSeverities', { list: bar.severities.join(', ') })}</li>
        <li data-testid="bot-review-bar-clean">
          {bar.when_clean === 'silent' ? t('ui.BotsReview.barSilent') : t('ui.BotsReview.barSummary')}</li>
        <li data-testid="bot-review-bar-stable">{t('ui.BotsReview.barStable', { s: bar.stable_after_s })}</li>
      </ul>
    </div>
  );
}

/** Each review source and the key of its name, written whole so the check for unused texts sees it. */
const SOURCE_NAME: Record<string, string> = { crux: 'ui.BotReviewSources.cruxName', github: 'ui.BotReviewSources.githubName' };
const SOURCES = Object.keys(SOURCE_NAME);
/** Whether the packages are worth a line: not once every source is taken whole, and with one
 *  taken whole not when there is no package. */
export const packagesCount = (every: string[], scope: string[]): boolean =>
  !every.length || (scope.length > 0 && SOURCES.some((s) => !every.includes(s)));

/** One line per source reviewed whole; *when* says from which moment (or what is missing). */
export function EveryChange({ sources, when, t }: { sources: string[]; when: (source: string) => string; t: T }) {
  if (!sources.length) return null;
  return (
    <ul className="flex flex-col gap-1" data-testid="bot-every-change">
      {sources.map((s) => (
        <li key={s} className="flex flex-col" data-testid={`bot-every-change-${s}`}>
          <span className="text-body">{t('ui.BotsReview.everyChange', { source: SOURCE_NAME[s] ? t(SOURCE_NAME[s]) : s })}</span>
          <span className={`text-small ${muted}`}>{when(s)}</span>
        </li>
      ))}
    </ul>
  );
}

export function ReviewScope({ view, t }: { view: DraftView; t: T }) {
  const scope = view.review_scope ?? [];
  const every = view.review?.every_change_from ?? [];
  const method = view.method ?? null;
  return (
    <section className="flex flex-col gap-2" data-testid="bot-draft-review">
      <SectionLabel>{t('ui.BotsReview.scope')}</SectionLabel>
      <EveryChange sources={every} when={() => t('ui.BotsReview.everyChangeOnEnable')} t={t} />
      {packagesCount(every, scope) && (
        <Hint>{t(every.length ? 'ui.BotsReview.scopeHintRest' : 'ui.BotsReview.scopeHint')}</Hint>
      )}
      {!packagesCount(every, scope) ? null : scope.length > 0 ? (
        <ul className="flex flex-col gap-0.5 font-mono text-small" data-testid="bot-draft-review-scope">
          {scope.map((s) => <li key={s}>{s}</li>)}
        </ul>
      ) : (
        <span className="text-small text-[var(--color-status-warning)]" data-testid="bot-draft-review-scope-none">{t('ui.BotsReview.scopeNone')}</span>
      )}
      {method ? (
        <div className="flex flex-col gap-1 pt-1" data-testid="bot-draft-method">
          <span className="text-small">
            {t('ui.BotsReview.method')} <span className="font-mono">{method.name}</span>
            {method.sha && (
              <>{' '}<span className={`font-mono ${muted}`} title={method.sha} data-testid="bot-draft-method-sha">· sha {method.sha.slice(0, SHA_SHOWN)}</span></>
            )}
          </span>
          {/* collapsed: the name and the hash say which text it is; the text is one click away */}
          <details data-testid="bot-draft-method-details">
            <summary className={`cursor-pointer text-small ${muted}`}>{t('ui.BotsReview.methodShow')}</summary>
            <pre className={`${pre} mt-1`} data-testid="bot-draft-method-text">{method.text}</pre>
          </details>
          <span className={`text-small ${muted}`}>{t('ui.BotsReview.methodCopy')}</span>
        </div>
      ) : (
        <span className={`text-small ${muted}`} data-testid="bot-draft-method-none">{t('ui.BotsReview.methodNone')}</span>
      )}
      {view.review && <ReviewBarLine bar={view.review} t={t} />}
    </section>
  );
}

export function ReviewRows({ wake, rows, t }: { wake: string; rows: ReviewRow[]; t: T }) {
  return (
    // under the wake's summary: past its time column (w-32) and the gap after it
    <ul className="flex flex-col gap-0.5 pl-[8.75rem] text-small" data-testid={`bot-wake-reviews-${wake}`}>
      {rows.map((r, i) => {
        const id = `${r.change}@${r.revision}`;
        const state = r.published ? t('ui.BotsReview.published')
          : r.unclear ? t('ui.BotsReview.unclear', { reason: r.reason })
          : r.reason ? t('ui.BotsReview.drafted', { reason: r.reason }) : t('ui.BotsReview.draftedNoReason');
        return (
          // the key: a change name is unique per source, not across two sources; the order is the wake's
          <li key={`${i}:${id}`} className="flex flex-wrap items-baseline gap-x-3" data-testid={`bot-review-${id}`}
            data-published={r.published ? 'true' : 'false'}>
            <ChangeLink change={r.change} revision={r.revision} url={r.url} t={t} testid={`bot-review-link-${id}`} />
            <span className={`w-48 shrink-0 truncate ${muted}`} data-testid={`bot-review-view-${id}`}>
              {r.view ? t('ui.BotsReview.view', { view: reviewViewWords(r.view, t) }) : ''}</span>
            <span className={`w-20 shrink-0 tabular-nums ${muted}`} data-testid={`bot-review-findings-${id}`}>
              {r.findings > 0 ? t('ui.BotsReview.findings', { count: r.findings }) : t('ui.BotsReview.noFindings')}</span>
            {/* drafted: the person still has something to do in the review system; its reason
                wraps under the row when the pane is narrow, never cut */}
            <span className={`min-w-0 ${r.published ? muted : ''}`} data-testid={`bot-review-state-${id}`}>{state}</span>
          </li>
        );
      })}
    </ul>
  );
}

export function PublishedComments({ bot, t }: { bot: BotDetail; t: T }) {
  // read again when the Bot woke since (its page was read again): a wake may have published
  const q = useQuery(overlayQuery.botPublishedComments(bot.id, bot.last_wake_at));
  if (q.isError && !q.data) {
    return (
      <section className="flex flex-col gap-2" data-testid="bot-published">
        <SectionLabel>{t('ui.BotsReview.publishedTitle')}</SectionLabel>
        <OverlayError compact testid="bot-published-error" message={t('ui.BotsReview.publishedUnreadable')}
          onRetry={() => { void q.refetch(); }} />
      </section>
    );
  }
  const comments = q.data;
  // nothing to show for a Bot that never published
  if (!comments || comments.length === 0) return null;
  return (
    <section className="flex flex-col gap-2" data-testid="bot-published">
      <SectionLabel>{t('ui.BotsReview.publishedTitle')}</SectionLabel>
      <Hint>{t('ui.BotsReview.publishedHint')}</Hint>
      <ul className="flex flex-col gap-1 text-small">
        {comments.map((c) => {
          // a ref names a comment within its change and revision only (crux: r<rev>p<post>)
          const id = `${c.change}@${c.revision}/${c.ref}`;
          return (
            <li key={id} className="flex flex-wrap items-baseline gap-x-3" data-testid={`bot-published-${id}`}>
              <span className={`w-32 shrink-0 tabular-nums ${muted}`}>{fmtTs(c.at)}</span>
              <ChangeLink change={c.change} revision={c.revision} url={c.url} t={t} testid={`bot-published-link-${id}`} />
              <span className={`min-w-0 truncate font-mono ${muted}`}>{c.ref}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
