/**
 * FeatureChecks — one repo's Feature Map checks, as the person judges them: a pipeline
 * run's card (PipelineRunCard, which re-exports it) and the Canvas Changes tab of a
 * native session (CanvasChanges) render this same block (design
 * 2026-12-03-feature-map-evidence-retention-and-native-review §5.3). Its own module so
 * the Canvas, loaded at startup, does not pull in the run card, which loads when
 * one is opened.
 *
 * @exports FeatureChecks, FC_MARK, FC_TONE
 */
import { useTranslation } from 'react-i18next';
import type { FeatureCheckRepo } from '../../services/pipelines';
import { FileItemRow, ItemBox, ItemRow } from '../../pages/chat/components/ItemRows';
import { PageLooks } from '../common/PageLooks';
import { TONE_VAR } from '../swarm-out/tone';

const muted = 'text-[var(--color-text-muted)]';

/** A walk result's mark and its tone (no tone: shown in the text colour). */
export const FC_MARK: Record<string, string> = { pass: '✓', fail: '✗', flaky: '~', not_run: '–' };
export const FC_TONE: Record<string, string> = { pass: TONE_VAR.ok, fail: TONE_VAR.error, flaky: TONE_VAR.attention };

/** The Feature Map checks of one repo: each reached walk with its result and its
 *  screenshots (rows that open in the Canvas), the features not replayed on the final
 *  tree, and the expectations this run changed — what the person judges at the end
 *  (design 2026-11-18-feature-map §8). A row whose screenshots were swept says so
 *  (design 2026-12-03-feature-map-evidence-retention §3.3); a native session's row also
 *  says the commit it was replayed on and whether the tree had uncommitted changes
 *  (§5.2). `native`: a session's checks (Canvas Changes), which no gate reads, so no
 *  "blocking is off" line, and a missing feature is one its commits reached and it did
 *  not replay since (a session has no final tree). */
export function FeatureChecks({ fc, native = false }: { fc: FeatureCheckRepo; native?: boolean }) {
  const { t } = useTranslation();
  const title = [t('ui.PipelineOverlay.featureChecks'), fc.repo].filter(Boolean).join(' · ');
  return (
    <ItemBox title={title} testId="pipeline-card-feature-checks">
      {!fc.blocking && !native && <div className={`text-small ${muted}`}>{t('ui.PipelineOverlay.featureChecksListedOnly')}</div>}
      {fc.error && <div className="text-small" style={{ color: TONE_VAR.error }}>{fc.error}</div>}
      {!!fc.look?.length && <PageLooks look={{ pages: fc.look }} />}
      {fc.rows.map((r, i) => (
        <div key={`${r.feature}${r.walk}${r.project}${i}`} data-testid="pipeline-card-feature-row">
          <ItemRow testId="pipeline-card-feature-result" badge={<span style={{ color: FC_TONE[r.result] }}>{FC_MARK[r.result] ?? '?'}</span>}
            name={`${r.feature} · ${r.walk}`}
            folder={[r.project, r.preExisting ? t('ui.PipelineOverlay.featurePreExisting') : '',
              r.commit ?? '', r.dirty ? t('ui.PipelineOverlay.featureUncommitted') : ''].filter(Boolean).join(' · ')} />
          {r.files.map((f) => (
            <FileItemRow key={f} file={{ path: f.split('/').slice(-1)[0], absolutePath: f }} testId="pipeline-card-feature-shot" />
          ))}
          {r.cleared && (
            <div className={`text-small ${muted}`} data-testid="pipeline-card-feature-cleared">
              {t('ui.PipelineOverlay.featureScreenshotsCleared')}
            </div>
          )}
        </div>
      ))}
      {fc.missing.map((m) => (
        <ItemRow key={`m${m}`} testId="pipeline-card-feature-missing" badge={<span className={muted}>–</span>}
          name={m} folder={t(native ? 'ui.PipelineOverlay.featureNotReplayedSince' : 'ui.PipelineOverlay.featureNotReplayed')} />
      ))}
      {fc.changedExpectations.length > 0 && (
        <div className="mt-1" data-testid="pipeline-card-feature-expectations">
          <div className={`text-small ${muted}`}>{t('ui.PipelineOverlay.featureExpectationsChanged')}</div>
          {fc.changedExpectations.map((c, i) => (
            <div key={i} className="text-meta font-mono whitespace-pre-wrap break-all">{`${c.change} ${c.file}: ${c.line}`}</div>
          ))}
        </div>
      )}
    </ItemBox>
  );
}
