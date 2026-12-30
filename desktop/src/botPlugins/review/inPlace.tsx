/**
 * inPlace — what the review of code changes puts into the pages every Bot has: one more decision in
 * its settings (what it reviews, whether it publishes its comments, its bar), what a draft would
 * review, and under a wake the changes it reviewed.
 *
 * @exports ReviewsRow, DraftScope, RunRows, RunsBar
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { SettingRow } from '../../components/bots/SettingRow';
import { EveryChange, ReviewBarLine, ReviewRows, ReviewScope, isReviewDraft, packagesCount } from '../../components/layout/BotsReview';
import { fmtTs } from '../../components/layout/overlayShell';
import { Switch } from '../../components/look';
import { botsService, type BotDetail, type DraftView, type ReviewRow, type WorkRow } from '../../services/bots';

export function ReviewsRow({ bot, busy, run }: { bot: BotDetail; busy: boolean; run: (fn: () => Promise<unknown>) => Promise<void> }) {
  const { t } = useTranslation();
  const [showScope, setShowScope] = useState(false);
  const scope = bot.review_scope ?? [];
  const every = bot.review?.every_change_from ?? [];
  const everySince = (source: string) => {
    const at = bot.every_change?.[source];
    return at ? t('ui.BotsReview.everyChangeSince', { time: fmtTs(at) })
      : t(bot.status === 'changed' ? 'ui.BotsReview.everyChangeOnConfirm' : 'ui.BotsReview.everyChangeOnAccept');
  };
  return (
    <SettingRow label={t('ui.BotSettings.reviews')} testid="bot-settings-review">
      <EveryChange sources={every} when={everySince} t={t} />
      {packagesCount(every, scope) && <span className="flex items-center gap-2 text-body" data-testid="bot-scope-count">
        {!scope.length ? t('ui.BotsReview.scopeNone') : t(every.length ? 'ui.BotSettings.scopeCountRest' : 'ui.BotSettings.scopeCount', { count: scope.length })}
        {scope.length > 0 && (
          <button type="button" className="btn-sm btn-ghost" aria-expanded={showScope} data-testid="bot-scope-toggle"
            onClick={() => setShowScope((v) => !v)}>{showScope ? t('ui.BotSettings.fold') : t('ui.BotSettings.unfold')}</button>
        )}
      </span>}
      {showScope && packagesCount(every, scope) && (
        <ul className="columns-2 gap-6 font-mono text-small @max-[640px]:columns-1" data-testid="bot-scope-list">
          {scope.map((p) => <li key={p}>{p}</li>)}
        </ul>
      )}
      {bot.publish !== undefined && (
        <span className="flex items-center gap-2 text-body">
          <Switch on={bot.publish} disabled={busy} aria-label={t('ui.BotSettings.publishOn')} data-testid="bot-publish-toggle"
            onClick={() => { void run(() => botsService.setPublish(bot.id, !bot.publish)); }} />
          <span data-testid="bot-publish-state">{t(bot.publish ? 'ui.BotSettings.publishOn' : 'ui.BotSettings.publishOff')}</span>
        </span>
      )}
      {bot.review && <ReviewBarLine bar={bot.review} t={t} />}
    </SettingRow>
  );
}

export function DraftScope({ view }: { view: DraftView }) {
  const { t } = useTranslation();
  return isReviewDraft(view) ? <ReviewScope view={view} t={t} /> : null;
}

export function RunRows({ wake, rows }: { wake: string; rows: WorkRow[] }) {
  const { t } = useTranslation();
  return <ReviewRows wake={wake} rows={rows as ReviewRow[]} t={t} />;
}

export function RunsBar({ bot }: { bot: BotDetail }) {
  const { t } = useTranslation();
  return bot.review ? <ReviewBarLine bar={bot.review} t={t} /> : null;
}
