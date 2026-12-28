/**
 * BotReportPanel — a Bot's 周报 page (redesign 2026-12-14, mock
 * Knowledge/Designs/2026-12-14-bots-settings-report-mock.html): is it getting there?
 * 1. The goal, in one line, and the week: this week (live) or one of the reports the Bot sent (``report.history``),
 *    picked top right; a sent week is shown as it was sent.
 * 2. Its first two measures (the definition's come first in ``report.rows``) as big
 *    numbers, each with its change in words and colour (better green, worse red) and the
 *    line of its readings; the other measures below in a table (this week, last week,
 *    baseline, change). Every measure is named in words; any other measure's own name is
 *    shown as it is.
 * 3. What it did this week, in one sentence (report.wakes / reviews / drafts / messages),
 *    and, when nothing can be compared yet, that this is its first week.
 * The page computes nothing about the measures: the rows are core/bots/report.rows'. It is read
 * when the page is opened (GET /bots/{id}/report), not with the Bot.
 *
 * @exports BotReportPanel, fmtMeasure
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { BotDetail, BotReport, WeeklyReport, WeeklyRow } from '../../services/bots';
import { overlayQuery } from './overlayQueries';
import { OverlayError, OverlayLoading } from './OverlayState';
import { fmtTs } from './overlayShell';
import { Hint, tableHeadClass } from '../overlay';
import { botsLoadError, type T } from './botsText';

const muted = 'text-[var(--color-text-muted)]';
/** How many measures are big numbers at the top. */
const KPIS = 2;

/** A small line of a measure's values, oldest to newest (no axes: the number beside it is
 *  the reading, the line only its direction). */
function Sparkline({ values, testid }: { values: number[]; testid?: string }) {
  if (values.length < 2) return <span className="w-24" data-testid={testid} />;
  const min = Math.min(...values);
  const span = Math.max(...values) - min || 1;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * 96},${22 - ((v - min) / span) * 20}`).join(' ');
  return (
    <svg width="96" height="24" viewBox="0 0 96 24" aria-hidden="true" data-testid={testid}>
      <polyline points={pts} fill="none" stroke="var(--color-primary)" strokeWidth="1.5" />
    </svg>
  );
}

/** The change's colour: better green, worse red, within the grey band muted, unknown plain. */
const TREND_CLASS: Record<NonNullable<WeeklyRow['trend']> | 'none', string> = {
  better: 'text-[var(--color-status-success)]', worse: 'text-[var(--color-status-error)]',
  same: muted, none: '',
};

/** A duration in words: seconds, minutes and seconds, or hours and minutes. */
function fmtDuration(s: number, t: T): string {
  const v = Math.round(Math.abs(s));
  if (v < 60) return t('ui.BotReport.dur_s', { s: v });
  if (v < 3600) return v % 60 ? t('ui.BotReport.dur_ms', { m: Math.floor(v / 60), s: v % 60 }) : t('ui.BotReport.dur_m', { m: v / 60 });
  return t('ui.BotReport.dur_hm', { h: Math.floor(v / 3600), m: Math.round((v % 3600) / 60) });
}

/** A measure's value in its unit (the row's ``unit``, core/bots/report.UNITS); a measure
 *  script's value has no known unit and is shown as it is. */
export function fmtMeasure(unit: WeeklyRow['unit'], v: number | null, t: T, delta = false): string {
  if (v === null) return '—';
  const sign = delta ? (v > 0 ? '+' : v < 0 ? '-' : '') : '';
  switch (unit) {
    case 'share': return `${sign}${Math.round(Math.abs(v) * 100)}%`;
    case 'seconds': return `${sign}${fmtDuration(v, t)}`;
    default: return `${sign}${Number.isInteger(v) ? Math.abs(v) : Math.abs(v).toFixed(2)}`;
  }
}

/** A measure's name in words; a measure the product does not name (a script's) as it is. */
function measureName(m: string, t: T): { text: string; named: boolean } {
  const text = t(`ui.BotsOverlay.measure_${m}`, { defaultValue: '' });
  return text ? { text, named: true } : { text: m, named: false };
}

/** The change in words: against last week or the baseline, or that there is nothing to compare. */
function changeWords(r: WeeklyRow, t: T): string {
  if (r.delta === null || r.compare === null) return t('ui.BotReport.noCompare');
  const d = fmtMeasure(r.unit, r.delta, t, true);
  return r.compare === 'last_week' ? t('ui.BotsOverlay.vsLastWeek', { delta: d }) : t('ui.BotReport.vsBaseline', { delta: d });
}

/** What the Bot did this week, in one sentence. */
function weekSentence(report: WeeklyReport, t: T): string {
  const w = report.wakes;
  const total = w.quiet + w.done + w.failed;
  const parts = [w.failed > 0 ? t('ui.BotReport.wakesFailed', { count: total, failed: w.failed })
    : t('ui.BotReport.wakes', { count: total })];
  const r = report.reviews;
  if (r && r.reviewed > 0) parts.push(t('ui.BotReport.reviewed', { count: r.reviewed }));
  if (r && r.published > 0) parts.push(t('ui.BotReport.published', { count: r.published }));
  if (r && r.kept > 0) parts.push(t('ui.BotReport.kept', { count: r.kept }));
  if (report.drafts > 0) parts.push(t('ui.BotReport.drafts', { count: report.drafts }));
  if (report.messages > 0) {
    parts.push(report.digests > 0 ? t('ui.BotReport.messagesDigests', { count: report.messages, digests: report.digests })
      : t('ui.BotReport.messages', { count: report.messages }));
  }
  return t('ui.BotReport.week', { parts: parts.join(t('ui.BotReport.sep')) });
}

export function BotReportPanel({ bot, onWriteGoal, t }: { bot: BotDetail; onWriteGoal: () => void; t: T }) {
  const q = useQuery(overlayQuery.botReport(bot.id));
  if (q.isPending) return <OverlayLoading />;
  if (!q.data) return <OverlayError testid="bot-report-error" message={botsLoadError(q.error, 'bot', t)} onRetry={() => { void q.refetch(); }} />;
  return <Report bot={bot} data={q.data} onWriteGoal={onWriteGoal} t={t} />;
}

function Report({ bot, data, onWriteGoal, t }: { bot: BotDetail; data: BotReport; onWriteGoal: () => void; t: T }) {
  const { report } = data;
  // the week shown: null for this week (live), else a sent report's week (report.history)
  const [week, setWeek] = useState<string | null>(null);
  const history = report?.history ?? [];
  const sent = week ? history.find((h) => h.week === week) ?? null : null;
  const rows = sent ? sent.rows : report?.rows ?? [];
  const kpis = rows.slice(0, KPIS);
  const rest = rows.slice(KPIS);
  const line = (m: string) => data.lines[m] ?? [];
  // nothing to compare in any measure: its first week
  const firstWeek = rows.length > 0 && rows.every((r) => r.last_week === null && r.baseline === null);

  return (
    <div className="flex max-w-4xl flex-col gap-6" data-testid="bot-report-page">
      <div className="flex items-start gap-4">
        {!bot.goal ? (
          // no goal of the person's: it works to its default, its definition's keeps line
          <span className="flex flex-1 items-center gap-2 text-small" data-testid="bot-goal">
            <span className={muted}>{t('ui.BotReport.goalDefault', { goal: bot.goal_default ?? bot.keeps })}</span>
            <button type="button" className="btn-sm btn-ghost" data-testid="bot-goal-edit" onClick={onWriteGoal}>
              {t('ui.BotsOverlay.goWriteOwnGoal')}</button>
          </span>
        ) : (
          // what the measures are for, in the person's words (written and changed in 设置)
          <p className={`flex-1 text-small ${muted}`} data-testid="bot-goal">{t('ui.BotReport.goal', { goal: bot.goal.said })}</p>
        )}
        {history.length > 0 && (
          <select className="rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] px-2 py-0.5 text-small"
            aria-label={t('ui.BotsOverlay.reportWeekPicker')} data-testid="bot-report-week"
            value={week ?? ''} onChange={(e) => setWeek(e.target.value || null)}>
            <option value="">{t('ui.BotsOverlay.reportThisWeek')}</option>
            {history.map((h) => (
              <option key={h.week} value={h.week}>{t('ui.BotsOverlay.reportPastWeek', { week: h.week, time: fmtTs(h.until) })}</option>
            ))}
          </select>
        )}
      </div>
      {sent && (
        <p className={`-mt-4 text-small ${muted}`} data-testid="bot-report-sent">
          {t('ui.BotsOverlay.reportSentAt', { time: fmtTs(sent.until), since: fmtTs(sent.since), until: fmtTs(sent.until) })}</p>
      )}

      {rows.length === 0 ? <Hint>{t('ui.BotsOverlay.noMeasures')}</Hint> : (
        <div className="flex flex-wrap gap-x-14 gap-y-5" data-testid="bot-kpis">
          {kpis.map((r) => {
            const name = measureName(r.measure, t);
            return (
              <div key={r.measure} className="flex flex-col gap-1" data-testid={`bot-measure-${r.measure}`}>
                <span className={`text-small ${muted} ${name.named ? '' : 'font-mono'}`} title={r.measure}>{name.text}</span>
                <span className="text-[28px] font-semibold leading-9 tabular-nums" data-testid={`bot-measure-value-${r.measure}`}>
                  {fmtMeasure(r.unit, r.this_week, t)}</span>
                <span className="flex items-center gap-3">
                  <span className={`text-small tabular-nums ${r.delta === null ? muted : TREND_CLASS[r.trend ?? 'none']}`}
                    data-testid={`bot-measure-change-${r.measure}`}>{changeWords(r, t)}</span>
                  {!sent && <Sparkline values={line(r.measure)} testid={`bot-measure-line-${r.measure}`} />}
                </span>
              </div>
            );
          })}
        </div>
      )}

      {rest.length > 0 && (
        <table className="w-full max-w-3xl text-body" data-testid="bot-weekly-table">
          <thead>
            <tr>
              {(['measure', 'thisWeek', 'lastWeek', 'baseline', 'change'] as const).map((h) => (
                <th key={h} className={`${tableHeadClass} py-1.5 pr-4 ${h === 'measure' ? '' : 'text-right'}`}>{t(`ui.BotsOverlay.col_${h}`)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rest.map((r) => {
              const name = measureName(r.measure, t);
              return (
                <tr key={r.measure} className="border-t border-[var(--color-border)]" data-testid={`bot-measure-${r.measure}`}>
                  <td className="py-2 pr-4">
                    <span className="flex items-center gap-3">
                      <span className={`min-w-0 truncate ${name.named ? '' : 'font-mono text-small'}`} title={r.measure}>{name.text}</span>
                      {!sent && <Sparkline values={line(r.measure)} testid={`bot-measure-line-${r.measure}`} />}
                    </span>
                  </td>
                  <td className="py-2 pr-4 text-right font-semibold tabular-nums">{fmtMeasure(r.unit, r.this_week, t)}</td>
                  <td className={`py-2 pr-4 text-right tabular-nums ${r.last_week === null ? muted : ''}`}>{fmtMeasure(r.unit, r.last_week, t)}</td>
                  <td className={`whitespace-nowrap py-2 pr-4 text-right tabular-nums ${r.baseline === null ? muted : ''}`}>
                    {r.baseline === null ? t('ui.BotsOverlay.noBaseline') : fmtMeasure(r.unit, r.baseline, t)}</td>
                  <td className={`py-2 text-right tabular-nums ${TREND_CLASS[r.trend ?? 'none']}`} data-testid={`bot-measure-change-${r.measure}`}>
                    {r.delta === null ? '—' : changeWords(r, t)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      {report && !sent && (
        <p className={`text-small ${muted}`} data-testid="bot-report">
          {weekSentence(report, t)}{firstWeek && ` ${t('ui.BotReport.firstWeek')}`}
        </p>
      )}
    </div>
  );
}
