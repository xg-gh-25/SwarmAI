/**
 * BotsReview — what a review Bot adds to the Bots page (design
 * docs/design/2026-12-08-bots-review.md §3.9, against the API shapes of §8; mock
 * docs/design/2026-12-08-bots-review-mockup.html). A reply Bot renders none of it.
 *
 * - `ReviewScope`: in a review draft's enable form, what it reviews (the packages or repos,
 *   recorded when it is enabled) and the method file it runs by: its name and hash, the text
 *   one click away (a copy of it is kept when the Bot is enabled, §3.6).
 * - `ReviewBarLine`: the Bot's review bar (bot.yaml `review`): the lowest confidence that is
 *   a comment, the severities that may be, whether a clean change gets a summary or nothing,
 *   and how long a new revision waits. In the enable form and on the Bot's page; never
 *   marked looser (it only makes the Bot quieter or earlier).
 * - `ResolveAutoNote`: under the policy, what `resolve_review: auto` means: it resolves its own
 *   non-blocking comments in the person's name when a later revision or a reply answers them
 *   (a reply is the change author's words, so one can talk it into resolving); a blocking one
 *   it never resolves, it tells the person.
 * - `PublishAutoNote`: under the policy, what `publish_review: auto` means: its comments are
 *   published in the person's name as soon as they are written (§3.5). Said from the policy
 *   being edited, the one that Enable sends.
 * - `ReviewRows`: under a wake, one row per change it reviewed: the change's link, the Bot's
 *   view (the model's, said as the Bot's), the findings count, and published or only drafted
 *   with the reason.
 * - `PublishedComments`: in 设置 beside Pause, every comment it published in the person's
 *   name in the last 30 days, newest first (GET /bots/{id}/published-comments); shown when it
 *   publishes itself or has published.
 *
 * @exports ReviewScope, ReviewBarLine, ResolveAutoNote, resolvesItself, PublishAutoNote, ReviewRows, PublishedComments, isReviewDraft,
 *   isReviewBot, publishesItself
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from './overlayQueries';
import { OverlayError } from './OverlayState';
import { fmtTs } from './overlayShell';
import { SectionLabel, Hint } from '../overlay';
import { openExternal } from '../../utils/openExternal';
import { isReviewRow, type BotDetail, type DraftView, type ReviewBar, type ReviewRow } from '../../services/bots';
import { REVIEW_INPUT, reviewViewWords, type T } from './botsText';

const muted = 'text-[var(--color-text-muted)]';
const pre = 'font-mono text-small whitespace-pre-wrap rounded-md border border-[var(--color-border)] p-2 max-h-64 overflow-y-auto';
/** How much of a hash is shown (the whole one is its tooltip). */
const SHA_SHOWN = 12;

/** A draft that reviews changes: it reads the code-review input, or names a method or a scope. */
export const isReviewDraft = (v: DraftView): boolean =>
  v.inputs.includes(REVIEW_INPUT) || !!v.method || (v.review_scope?.length ?? 0) > 0;

/** A Bot that reviews changes: it reads (or its bot.yaml names) the code-review input, its
 *  policy says whether it publishes its reviews, or a wake of it reviewed. Any one is enough:
 *  what it published stays listed after the input is taken away or the policy is unreadable. */
export const isReviewBot = (b: BotDetail): boolean =>
  (b.accepted.inputs ?? []).includes(REVIEW_INPUT) || b.definition.inputs.includes(REVIEW_INPUT)
  || 'publish_review' in (b.policy?.act ?? {})
  || b.summary.last_wakes.some((w) => (w.actions ?? []).some(isReviewRow));

/** Whether a policy (the stored one, or the one being edited) publishes reviews itself. */
export const publishesItself = (act: Record<string, string> | undefined | null): boolean => act?.publish_review === 'auto';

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

export function ReviewScope({ view, t }: { view: DraftView; t: T }) {
  const scope = view.review_scope ?? [];
  const method = view.method ?? null;
  return (
    <section className="flex flex-col gap-2" data-testid="bot-draft-review">
      <SectionLabel>{t('ui.BotsReview.scope')}</SectionLabel>
      <Hint>{t('ui.BotsReview.scopeHint')}</Hint>
      {scope.length > 0 ? (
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

/** What resolving its own comments itself means: a later revision or a reply under one
 *  (which the change's author writes) can lead it to resolve a non-blocking comment in your
 *  name; a blocking one stays yours. */
export function ResolveAutoNote({ t }: { t: T }) {
  return <span className="text-small" data-testid="bot-draft-resolve-auto">{t('ui.BotsReview.resolveAutoMeans')}</span>;
}

/** Whether a policy (the one being edited) resolves the Bot's own comments itself. */
export const resolvesItself = (act: Record<string, string> | undefined | null): boolean => act?.resolve_review === 'auto';

/** What publishing itself means, beside the policy's looser-than-strictest lines. */
export function PublishAutoNote({ t }: { t: T }) {
  return <span className="text-small" data-testid="bot-draft-publish-auto">{t('ui.BotsReview.publishAutoMeans')}</span>;
}

export function ReviewRows({ wake, rows, t }: { wake: string; rows: ReviewRow[]; t: T }) {
  return (
    // under the wake's summary: past its time column (w-32) and the gap after it
    <ul className="flex flex-col gap-0.5 pl-[8.75rem] text-small" data-testid={`bot-wake-reviews-${wake}`}>
      {rows.map((r, i) => {
        const id = `${r.change}@${r.revision}`;
        const state = r.published ? t('ui.BotsReview.published')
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
  const auto = publishesItself(bot.policy?.act);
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
  // nothing to show for a Bot that leaves publishing to the person and never published
  if (!comments || (!auto && comments.length === 0)) return null;
  return (
    <section className="flex flex-col gap-2" data-testid="bot-published">
      <SectionLabel>{t('ui.BotsReview.publishedTitle')}</SectionLabel>
      <Hint>{t('ui.BotsReview.publishedHint')}</Hint>
      {comments.length === 0 ? <Hint testid="bot-published-none">{t('ui.BotsReview.publishedNone')}</Hint> : (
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
      )}
    </section>
  );
}
