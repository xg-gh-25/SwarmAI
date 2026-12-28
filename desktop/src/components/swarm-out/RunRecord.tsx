/**
 * The records behind a run, one at a time in its main column: its decisions (who
 * stepped in, or a pipeline run's five verdicts, then every decision), what it did, what it
 * cost, its lessons, how it was sent. Only the ones that hold something can be opened.
 *
 * @exports RunRecord, recordsOf, RecordKey
 */
/* eslint-disable react-refresh/only-export-components */
import { useTranslation } from 'react-i18next';
import type { SwarmOutDecision, SwarmOutHostAnswer, SwarmOutResult, SwarmOutOpenRun } from '../../services/swarmOut';
import { Act } from '../look';
import { Tabs } from '../overlay';
import { DecisionsList } from './funnel';
import { Stats } from './LiveDispatches';
import { checksLine, executionLine, gateLine, lessonsLine, runJudge, runStats, tokenStats, workLines } from './live';
import { muted, PopSection } from './popParts';
import { autonomyWord } from './runReview';
import { agoText, durText, stepText } from './runText';
import { DIMENSIONS, DIMENSION_ROLE } from './shapes';
import { TONE_VAR } from './tone';

export type RecordKey = 'autonomy' | 'process' | 'cost' | 'lessons' | 'timings';
type T = (key: string, o?: Record<string, unknown>) => string;

/** The records that hold something, in their order, each with its one figure: decisions when
 *  there are some or a result says who stepped in; the process when steps were counted; the
 *  cost when a result was read; lessons when some came back; how it was sent when the
 *  dispatch's steps were recorded. */
export function recordsOf(t: T, r: SwarmOutOpenRun, res: SwarmOutResult | null, decisions: number | null): { key: RecordKey; figure: string }[] {
  const out: { key: RecordKey; figure: string }[] = [];
  if ((decisions ?? 0) > 0 || res) out.push({ key: 'autonomy', figure: decisions ? String(decisions) : '' });
  const steps = res?.work.steps.total ?? 0;
  if (steps > 0) out.push({ key: 'process', figure: t('swarmOut.pop.record.steps', { count: steps }) });
  if (res) out.push({ key: 'cost', figure: res.cost_usd == null ? '' : `${res.cost_partial ? '≥ ' : ''}$${res.cost_usd.toFixed(1)}` });
  const lessons = res?.lessons?.returned ?? 0;
  if (lessons > 0) out.push({ key: 'lessons', figure: String(lessons) });
  const timings = r.timings ?? [];
  if (timings.length > 0) {
    const s = timings.reduce((n, x) => n + (typeof x.seconds === 'number' ? x.seconds : 0), 0);
    out.push({ key: 'timings', figure: s >= 1 ? durText(t, s) : '' });
  }
  return out;
}

export function RunRecord({ r, res, keys, value, onChange, onBack, answers, decisions, now }: {
  r: SwarmOutOpenRun; res: SwarmOutResult | null; keys: RecordKey[]; value: RecordKey;
  onChange: (k: RecordKey) => void; onBack: () => void;
  answers: SwarmOutHostAnswer[]; decisions: SwarmOutDecision[] | null; now: number;
}) {
  const { t } = useTranslation();
  const line = 'text-body text-[var(--color-text-secondary)] break-words';
  return (
    <PopSection icon="inventory_2" hue={5} title={t('swarmOut.pop.record.title')} testId="swarm-out-review-record"
      action={<Act small icon="arrow_back" onClick={onBack} data-testid="swarm-out-review-record-back">{t('swarmOut.pop.back')}</Act>}>
      <div className="mb-4">
        <Tabs label={t('swarmOut.pop.record.title')} value={value} onChange={onChange} controls="swarm-out-record-panel"
          items={keys.map((k) => ({ key: k, label: t(`swarmOut.pop.record.${k}`), testid: `swarm-out-record-tab-${k}`, id: `swarm-out-record-tab-${k}` }))} />
      </div>
      <div role="tabpanel" id="swarm-out-record-panel" aria-labelledby={`swarm-out-record-tab-${value}`} className="lk-card rp-pad">
        {value === 'autonomy' && (
          <>
            <Autonomy res={res} hostListed={answers.length > 0 || !!decisions} personDecisions={r.person_decisions} />
            <div className="mt-6">{decisions ? <DecisionsList decisions={decisions} now={now} /> : <HostAnswers answers={answers} now={now} />}</div>
          </>
        )}
        {value === 'process' && res && (
          <div className="flex flex-col gap-1" data-testid="swarm-out-review-process">
            {[...workLines(res), executionLine(res), checksLine(res), gateLine(res)].filter(Boolean).map((l) => <div key={l!} className={line}>{l}</div>)}
            {Object.keys(res.work.steps.by_tool).length > 0 && (
              <div className={`break-words text-body ${muted}`}>{t('swarmOut.detail.toolCalls', { count: res.work.steps.total, list: Object.entries(res.work.steps.by_tool).map(([n, c]) => `${n} ${c}`).join(' · ') })}</div>
            )}
          </div>
        )}
        {value === 'cost' && res && <><Stats stats={runStats(res)} /><Stats stats={tokenStats(res)} testId="swarm-out-run-tokens" min={72} /></>}
        {value === 'lessons' && res && <div className={line}>{lessonsLine(res) || <span className={muted}>{t('swarmOut.review.noLessons')}</span>}</div>}
        {value === 'timings' && (
          <div className="grid max-w-[62em] grid-cols-[minmax(0,1fr)_auto] gap-x-6 gap-y-1 text-body" data-testid="swarm-out-review-timings">
            {(r.timings ?? []).map((x, i) => (
              <div key={i} className="contents">
                <span className="min-w-0 break-words text-[var(--color-text-secondary)]">{stepText(t, x.step)}</span>
                <span className={`tabular-nums ${muted}`}>{typeof x.seconds === 'number' ? `${x.seconds.toFixed(1)} s` : ''}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </PopSection>
  );
}

/** What the session that answers for the run answered for the person, oldest first (a
 *  backend without the decision record). Everything but the reason was written by the Hive. */
function HostAnswers({ answers, now }: { answers: SwarmOutHostAnswer[]; now: number }) {
  const { t } = useTranslation();
  if (answers.length === 0) return null;
  return (
    <div className="flex flex-col gap-3" data-testid="swarm-out-review-host-answers">
      <div className={`text-small font-semibold ${muted}`}>{t('swarmOut.review.hostAnswers.title', { count: answers.length })}</div>
      {answers.map((a, i) => (
        <div key={`${a.request_id ?? ''}-${i}`} className="flex flex-col gap-0.5 text-body" data-testid="swarm-out-review-host-answer">
          <div className="line-clamp-3 whitespace-pre-wrap text-[var(--color-text-secondary)]">{a.asked || t('swarmOut.review.hostAnswers.noText')}</div>
          <div>
            <span className="font-semibold">→ {a.pick || '—'}</span>
            {a.why && <span className={muted}> · {t('swarmOut.review.hostAnswers.why', { why: a.why })}</span>}
          </div>
          <div className={`text-small ${muted}`}>
            {t(`swarmOut.review.hostAnswers.class.${a.class ?? 'unknown'}`, { defaultValue: a.class ?? '' })}
            {a.at ? ` · ${agoText(t, a.at, now)}` : ''}
          </div>
        </div>
      ))}
    </div>
  );
}

function Autonomy({ res, hostListed, personDecisions }: { res: SwarmOutResult | null; hostListed: boolean; personDecisions?: number | null }) {
  const { t } = useTranslation();
  if (!res) return <div className={`text-body ${muted}`}>{t('swarmOut.review.noResult')}</div>;
  const judge = runJudge(res);
  const word = autonomyWord(res, personDecisions);
  if (judge) {
    const cell = 'border-b border-[var(--color-border)] py-1.5 pr-2 align-top';
    return (
      <div data-testid="swarm-out-review-autonomy" data-kind="judge">
        <div className="text-body">{t('swarmOut.review.autonomy.judgeHead', { state: word?.state ?? '' })}</div>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full border-collapse text-body">
            <thead><tr className={muted}>
              {(['dim', 'role', 'verdict', 'number'] as const).map((k) => <th key={k} className={`text-left font-semibold ${cell}`}>{t(`swarmOut.review.autonomy.${k}`)}</th>)}
            </tr></thead>
            <tbody>
              {DIMENSIONS.map((d, i) => (
                <tr key={d} data-testid="swarm-out-review-dim">
                  <td className={cell}>{d}</td>
                  <td className={`${cell} ${muted}`}>{t(`swarmOut.judge.role.${DIMENSION_ROLE[i]}`)}</td>
                  <td className={`${cell} font-semibold`}
                    style={{ color: judge.verdicts[i] === 'PASS' ? TONE_VAR.ok : judge.verdicts[i] === 'BLOCK' ? TONE_VAR.error : judge.verdicts[i] === 'WARN' ? TONE_VAR.attention : undefined }}>
                    {judge.verdicts[i] === 'NA' ? t('ui.RunOverlay.notApplicable') : judge.verdicts[i]}</td>
                  <td className={`${cell} break-words ${muted}`}>{judge.numbers[i]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );
  }
  const h = res.work.human;
  const cells: [string, number][] = [
    ['approved', h.approved], ['denied', h.denied], ['answered', h.answered_questions],
    ['said', h.said ?? 0], ['unanswered', h.unanswered],
    // what the dispatching session answered itself: never counted as the person's; a count
    // only when its answers are not listed below (an older record)
    ...(!hostListed && (res.work.host_handled ?? 0) > 0 ? [['host', res.work.host_handled ?? 0] as [string, number]] : []),
  ];
  const some = cells.filter(([, n]) => n > 0);
  return (
    <div data-testid="swarm-out-review-autonomy" data-kind="human">
      <div className="text-body text-[var(--color-text)]">{word?.text}</div>
      {some.length > 0 && (
        <div className={`mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-small ${muted}`}>
          {some.map(([k, n]) => <span key={k} data-testid={`swarm-out-review-human-${k}`}>{t(`swarmOut.review.human.${k}`)} <b className="font-semibold tabular-nums text-[var(--color-text-secondary)]">{n}</b></span>)}
        </div>
      )}
      <div className={`mt-1 text-small ${muted}`}>{t('swarmOut.review.human.steps', { failed: res.work.steps.failed, total: res.work.steps.total })}</div>
    </div>
  );
}
