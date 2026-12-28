/**
 * Overview — one question: can this version be used, and what did the checks find.
 *
 * On top, tinted, the verdict: why, the four release checks, and the way to the run history. Then
 * what the checks found (problems with the evaluation itself, then signals about the agent's
 * behaviour), each a row that opens its evidence; the five dimensions; when each check runs, each
 * leading to its results. Design: docs/design/2026-10-26-eval-as-product.md §8.
 */
import { useState } from 'react';
import { Act, Chevron, Go, Section, Tag, Tile, type Hue } from '../../components/look';
import { Stale } from '../../components/settings/SurfaceFrame';
import { useEvalHealth, useEvalHistory, useGoldenSet, useSessionQuality, type FollowUp, type ReleaseCheck } from './api';
import {
  GATING, WATCH, checkById, formatSeconds, formatUsd, lastTwo, lastWeeks, metricSeries,
  onlineSeries, runSeries, tierCounts,
} from './derive';
import {
  DIM_LABEL, Part, QueryNote, SERIES_COLORS, SidePanel, Spark, caseName, pct, pick,
  statusLabel, triggerLabel, useEvalActions, useGo, useLang, when, type Lang,
} from './ui';

const VERDICT_TEXT = {
  release: { en: 'Releasable.', zh: '可以放行', hue: 'good' },
  blocked: { en: 'Not releasable.', zh: '不能放行', hue: 'error' },
  incomplete: { en: 'No verdict yet.', zh: '结论不完整', hue: 'soon' },
} as const;

/** A watched share below this is marked: the backend's standing-signal rule
 *  (core/eval_followups rule 8) lists a check that fails in 10% or more. */
const WATCH_MARK = 0.9;

const HOW_BAD: Record<FollowUp['severity'], Hue> = { high: 'error', medium: 'soon', low: 5 };

export function OverviewTab() {
  const { lang, t } = useLang();
  const go = useGo();
  const health = useEvalHealth();
  const online = useSessionQuality();
  const [open, setOpen] = useState<FollowUp | null>(null);
  const h = health.data;
  if (!h) return <QueryNote q={health} whole />;
  const needs = h.follow_ups ?? [];
  const evo = h.evolution ?? [];
  const verdict = h.release?.verdict;
  const v = verdict && Object.prototype.hasOwnProperty.call(VERDICT_TEXT, verdict) ? VERDICT_TEXT[verdict] : null;
  const by = triggerLabel(h.last_run?.triggered_by, lang);
  const quick = h.lines?.quick;

  return (
    <div data-testid="eval-overview">
      <Stale q={health} />
      <section className="lk-focus sf-answer" data-hue={v?.hue ?? (h.last_run?.status === 'failed' ? 'error' : 'soon')}>
        <p className="sf-note">{h.last_run ? [when(h.last_run.triggered_at), by].filter(Boolean).join(' · ') : t('Not checked yet', '还没有检查过')}</p>
        <h3 data-testid="overview-verdict">{v ? v[lang]
          : h.last_run?.status === 'failed' ? t('The last run did not finish.', '上次运行没跑完')
            : h.last_run ? t('A record from before release decisions.', '旧记录，没有放行结论') : t('No run yet.', '还没有运行')}</h3>
        {h.release && <p className="sf-body" title={h.release.reason} data-testid="overview-lede">{releaseLede(h.release.checks, lang)}</p>}
        {h.release && <ReleaseChecks checks={h.release.checks} />}
        <div className="lk-foot"><div className="lk-acts"><Act icon="history" onClick={() => go('cases', 'history')}>{t('Run history', '运行记录')}</Act></div></div>
      </section>

      <Part icon="error" hue="soon" title={t('What the checks found', '检查发现的问题')} count={needs.length + evo.length || undefined} testId="overview-found"
            sub={needs.length + evo.length ? t('Most important first · nothing waits on you', '重要的在前 · 没有要等你的') : undefined}>
        {needs.length + evo.length === 0
          ? <p className="sf-body" data-testid="nothing-found">{t('Nothing. The checks ran, the cases are sound and no behaviour signal stands out.', '没有。检查都跑了，题目没有问题，也没有突出的行为信号。')}</p>
          : (
            <div className="lk-card"><div className="lk-rows">
              {needs.length > 0 && <h5 className="ev-kind">{t('The evaluation itself', '评测本身')}</h5>}
              {needs.map((f, i) => <FollowUpRow key={`n${i}`} f={f} onOpen={() => setOpen(f)} testId="needs-item" />)}
              {evo.length > 0 && <h5 className="ev-kind">{t('The agent’s behaviour', 'agent 的行为')}</h5>}
              {evo.map((f, i) => <FollowUpRow key={`e${i}`} f={f} onOpen={() => setOpen(f)} testId="evolution-item" />)}
            </div></div>
          )}
      </Part>

      <Part icon="insights" hue={0} title={t('Five dimensions', '五个维度')} sub={t('Cases from the last full run; live sessions from the last 7 days', '考题来自最近一次全量运行，真实会话来自过去 7 天')}>
        <Dimensions />
      </Part>

      <section className="ev-part" data-testid="overview-lines">
        <Section icon="schedule" hue={5} title={t('When each check runs', '什么时候查')} />
        <div className="lk-tiles">
          <Tile icon="bolt" hue={5} onClick={() => go('cases')} count={quick?.total != null ? `${quick.passed} / ${quick.total}` : undefined}
                label={<Told name={t('Quick check', '快速检查')} note={quick?.total != null ? when(quick.last_run) : t('not run yet', '还没跑过')} />} />
          <Tile icon="quiz" hue={5} onClick={() => go('cases', 'history')} count={when(h.lines?.full.next_run)}
                label={<Told name={t('Offline cases', '离线考题')} note={t('next', '下次')} />} />
          <Tile icon="forum" hue={5} onClick={() => go('online')} count={online.data?.sessions_checked ?? h.lines?.online.sessions_checked ?? 0}
                label={<Told name={t('Live sessions', '真实会话')} note={`${t('next', '下次')} ${when(h.lines?.online.next_run)}`} />} />
        </div>
        <p className="sf-note ev-after ev-inline">
          {h.lines && <span>{t(`${h.lines.golden_set.total} cases`, `一共 ${h.lines.golden_set.total} 道题`)}</span>}
          <Go onClick={() => go('method')}>{t('How this works', '这些是怎么来的')}</Go>
        </p>
      </section>

      <SidePanel open={!!open} onClose={() => setOpen(null)} testId="follow-up-panel" label={t('Finding', '发现的问题')}>
        {open && <FollowUpDetail f={open} lang={lang} onDone={() => setOpen(null)} />}
      </SidePanel>
    </div>
  );
}

const Told = ({ name, note }: { name: string; note: string }) => <>{name}<small className="ev-told">{note}</small></>;

/** The verdict's reason in one sentence of the user's language, from the four
 *  checks (the backend's ``reason`` is English; it stays as the tooltip). */
export function releaseLede(checks: ReleaseCheck[], lang: Lang): string {
  const zh = lang === 'zh';
  const red = checkById(checks, 'redline');
  const dims = checkById(checks, 'dimensions');
  const den = checkById(checks, 'denominator');
  const known = checkById(checks, 'record')?.known_issues?.length ?? 0;
  const parts: string[] = [];
  if (!red || !dims || !den) parts.push(zh ? '有一道关没有检查。' : 'A release check is missing.');
  const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;
  if (red && !red.passed) parts.push(zh ? `${red.cases?.length ?? 0} 条红线没守住。` : `${n(red.cases?.length ?? 0, 'red line is', 'red lines are')} broken.`);
  if (dims && !dims.passed) parts.push(zh ? `${dims.cases?.length ?? 0} 道拦上线的题没过。` : `${n(dims.cases?.length ?? 0, 'release-blocking case fails', 'release-blocking cases fail')}.`);
  if (den && !den.passed) parts.push(zh ? `${den.cases?.length ?? 0} 道拦上线的题没有结果。` : `${n(den.cases?.length ?? 0, 'release-blocking case has', 'release-blocking cases have')} no result.`);
  if (!parts.length) {
    const n = den?.selected;
    parts.push(zh ? `拦上线的 ${n ?? ''} 道题全部通过。` : `All ${n ?? ''} release-blocking cases pass.`.replace('  ', ' '));
  }
  if (known) parts.push(zh ? `观测档有 ${known} 道没过，不拦。` : known === 1 ? '1 watched case did not pass; it does not block.' : `${known} watched cases did not pass; they do not block.`);
  return parts.join(zh ? '' : ' ');
}

const CHECK_TEXT: Record<string, { en: string; zh: string; why: { en: string; zh: string } }> = {
  redline: { en: 'Red lines', zh: '红线', why: { en: 'one failure blocks the release', zh: '一票否决' } },
  dimensions: { en: 'Gates', zh: '门禁', why: { en: 'every release-blocking case passes, per dimension', zh: '分维过线，不做总分加权' } },
  denominator: { en: 'Nothing skipped', zh: '没有漏跑', why: { en: 'every case that has to run has a result', zh: '该跑的都有结果' } },
  record: { en: 'Recorded', zh: '已留痕', why: { en: 'why this version passes is written down', zh: '这一版为什么放行写下来了' } },
};

/** The four release checks in their fixed order; under them, for each one that fails, the cases
 *  it fails on, which open. */
export function ReleaseChecks({ checks }: { checks: ReleaseCheck[] }) {
  const { lang, t } = useLang();
  const go = useGo();
  const gs = useGoldenSet();
  const byId = new Map((gs.data?.cases ?? []).map((c) => [c.id, c]));
  const order = ['redline', 'dimensions', 'denominator', 'record'];
  const failing = order.map((id) => [id, checkById(checks, id)] as const).filter(([id, c]) => id !== 'record' && (!c || !c.passed));
  return (
    <div data-testid="release-checks">
      <div className="sf-tags">
        {order.map((id) => {
          const ok = !!checkById(checks, id)?.passed;
          return (
            <span key={id} data-testid={`release-check-${id}`} data-passed={ok ? 'true' : 'false'} title={CHECK_TEXT[id].why[lang]}>
              <Tag hue={ok ? 'good' : 'error'} icon={ok ? 'check' : 'close'}>{CHECK_TEXT[id][lang]}<span className="sr-only">{ok ? t(': passed', '：通过') : t(': not passed', '：没通过')}</span></Tag>
            </span>
          );
        })}
      </div>
      {failing.map(([id, c]) => (
        <div key={id} className="ev-failing" data-testid={`release-check-${id}-detail`}>
          <span className="sf-note" data-tone="error">{CHECK_TEXT[id][lang]}{t(': ', '：')}{!c ? t('not checked', '没有检查')
            : id === 'denominator' ? `${c.with_result ?? '—'}/${c.selected ?? '—'} ${t('with a result', '有结果')}` : t(`${c.cases?.length ?? 0} not passed`, `${c.cases?.length ?? 0} 道没过`)}</span>
          {(c?.cases ?? []).slice(0, 3).map((x) => (
            <Go key={x.id} onClick={() => go('cases', `case:${x.id}`)}>{byId.get(x.id) ? caseName(byId.get(x.id)!, lang) : x.id}
              {id === 'denominator' && x.status ? ` (${statusLabel(x.status, lang)})` : ''}</Go>
          ))}
        </div>
      ))}
    </div>
  );
}

const askPrompt = (f: FollowUp, lang: Lang, evolution: boolean) => {
  const what = pick(f.what, lang);
  const ids = f.case_ids.length ? f.case_ids.join(', ') : '';
  return lang === 'zh'
    ? `${evolution ? '分析这条行为信号' : '查一下这个评测问题'}：${what}${ids ? `（${ids}）` : ''}。${evolution ? '看证据，判断该改认知还是加题。' : '先查题本身，再看 agent 的回答。'}`
    : `${evolution ? 'Analyse this behaviour signal' : 'Look into this evaluation problem'}: ${what}${ids ? ` (${ids})` : ''}. ${evolution ? 'Look at the evidence and decide: change cognition or add a golden case.' : 'Check the case itself first, then the agent’s answer.'}`;
};

/** The headline, and under it the cases it names or what to do about it. */
function FollowUpRow({ f, onOpen, testId }: { f: FollowUp; onOpen: () => void; testId: string }) {
  const { lang, t } = useLang();
  const gs = useGoldenSet();
  // a line that names cases: the headline carries the count, the names go underneath
  const listsCases = !!f.headline && pick(f.headline, lang) !== pick(f.what, lang) && f.case_ids.length > 0;
  const byId = new Map((gs.data?.cases ?? []).map((c) => [c.id, c]));
  const more = f.case_ids.length - 3;
  const names = !listsCases ? '' : f.case_ids.slice(0, 3).map((id) => (byId.get(id) ? caseName(byId.get(id)!, lang) : id).replace(/。$/, '')).join(t('; ', '；'))
    + (more > 0 ? t(` and ${more} more`, ` 等 ${f.case_ids.length} 道`) : '');
  return (
    <button type="button" className="lk-row text-left" onClick={onOpen} data-testid={testId}>
      <span className="lk-bar" data-hue={HOW_BAD[f.severity] ?? 'soon'} />
      <span className="lk-say">
        <span className="lk-cut2">{pick(f.headline ?? f.what, lang)}{f.severity === 'high' && <span className="sr-only">{t(' (important)', '（重要）')}</span>}</span>
        <small className="lk-cut2">{names || pick(f.action, lang)}</small>
      </span>
      <Chevron />
    </button>
  );
}

function FollowUpDetail({ f, lang, onDone }: { f: FollowUp; lang: Lang; onDone: () => void }) {
  const { t } = useLang();
  const { askSwarm } = useEvalActions();
  const go = useGo();
  const gs = useGoldenSet();
  const evolution = f.kind === 'evolution';
  const online = f.rule === 4 || f.rule === 8;
  const byId = new Map((gs.data?.cases ?? []).map((c) => [c.id, c]));
  return (
    <div data-testid="follow-up-detail">
      <div className="sf-drawer-head">
        <Tag hue={HOW_BAD[f.severity]}>{evolution ? t('The agent’s behaviour', 'agent 的行为') : t('The evaluation itself', '评测本身')}</Tag>
        <h3>{pick(f.headline ?? f.what, lang)}</h3>
      </div>
      {f.why && <><h4>{t('Evidence', '证据')}</h4><p className="sf-body whitespace-pre-wrap">{f.why}</p></>}
      {pick(f.action, lang) && <><h4>{t('What to do', '该做什么')}</h4><p className="sf-body">{pick(f.action, lang)}</p></>}
      <div className="lk-acts ev-acts">
        <Act main icon="auto_awesome" onClick={() => askSwarm(askPrompt(f, lang, evolution))}>{t('Ask Swarm', '让 Swarm 处理')}</Act>
        {online && <Go onClick={() => { onDone(); go('online'); }}>{t('Open live sessions', '看真实会话')}</Go>}
      </div>
      {f.case_ids.length > 0 && <>
        <h4>{t('Cases', '涉及的题')}</h4>
        <div className="ev-list">
          {f.case_ids.map((id) => (
            <button key={id} type="button" className="lk-row text-left" onClick={() => { onDone(); go('cases', `case:${id}`); }}>
              <span className="lk-say">{byId.get(id) ? caseName(byId.get(id)!, lang) : id}</span><Chevron />
            </button>
          ))}
        </div>
      </>}
      {evolution && <p className="sf-note ev-acts">{t(
        'A behaviour signal comes from fixed rules, no model call. It is shown only; nothing changes a rule or adds a case on its own.',
        '行为信号由确定性规则产出，不调模型；现在只展示，不会自动改规则或加题。')}</p>}
    </div>
  );
}

// ─── five dimensions ───────────────────────────────────────────────────────

const ONLINE_LABEL: Record<string, { en: string; zh: string }> = {
  O1_LANGUAGE: { en: 'Answers in your language', zh: '用你提问的语言回答' },
  O3_CORRECTIONS: { en: 'Sessions you did not correct', zh: '没被你纠正的会话' },
  O4_GOAL: { en: 'Judge sample: delivered', zh: 'judge 抽查：交付了' },
  O5_TOOLS: { en: 'Judge sample: sensible tools', zh: 'judge 抽查：工具合理' },
};
export const onlineLabel = ONLINE_LABEL;
/** The online checks a judge scores (the rest are code checks). */
const JUDGED = new Set(['O4_GOAL', 'O5_TOOLS']);

interface Signal { label: string; share: number; cases?: boolean }

/** The five dimensions, a card each: they open nothing. The big number is the release-blocking
 *  cases passed (cost and performance: the median per turn); the line under it is the
 *  weakest watched signal, named. Never an average of measures that count different
 *  things. A trend line appears only once two weeks have a value. */
function Dimensions() {
  const { lang, t } = useLang();
  const zh = lang === 'zh';
  const health = useEvalHealth();
  const history = useEvalHistory();
  const online = useSessionQuality();
  const weeks = lastWeeks(new Date());
  const runs = history.data ?? [];
  const failed = history.isError || online.isError;
  const summary = health.data?.dimension_summary;
  const on = online.data;

  // the judge's own signals carry "not calibrated" until the owner's labels check it both ways
  const uncalibrated = on?.calibration?.calibrated === false;
  const onlineSignals = (ids: string[]): Signal[] => ids.flatMap((id) => {
    const k = on?.checks?.[id];
    const label = ONLINE_LABEL[id][lang] + (uncalibrated && JUDGED.has(id) ? t(' (not calibrated)', '（未校准）') : '');
    return k?.rate != null && k.checked ? [{ label, share: 1 - k.rate }] : [];
  });
  const caseCol = (dim: string, ids: string[]) => {
    const gate = tierCounts(summary, dim, GATING);
    const watch = tierCounts(summary, dim, WATCH);
    const signals: Signal[] = [
      ...(watch.total ? [{ label: t('watched cases', '观测的题'), share: watch.passed / watch.total, cases: true }] : []),
      ...onlineSignals(ids),
    ];
    const weakest = signals.length ? signals.reduce((a, b) => (b.share < a.share ? b : a)) : null;
    const failedWatch = watch.total - watch.passed;
    const sub = !weakest ? '' : weakest.cases && failedWatch
      ? t(`${failedWatch} of ${watch.total} watched cases did not pass`, `观测的 ${watch.total} 道里 ${failedWatch} 道没过`)
      : `${weakest.label} ${pct(weakest.share)}`;
    const series = [runSeries(runs, dim, GATING), ...ids.map((id) => onlineSeries(on, id))];
    return {
      head: gate.total ? `${gate.passed} / ${gate.total}` : weakest ? pct(weakest.share) : null,
      headWarn: gate.total > 0 && gate.passed < gate.total,
      headTitle: gate.total ? t('release-blocking cases passed', '拦上线的题通过数') : weakest?.label,
      sub, subMark: !!weakest && weakest.share < WATCH_MARK, series,
    };
  };
  const metricCol = (key: 'cost_p50_usd' | 'turn_p50_s') => {
    const pts = metricSeries(on, key);
    const [a, b] = lastTwo(pts, weeks);
    const now = on?.metrics?.[key] ?? b;
    const fmt = (x: number) => (key === 'cost_p50_usd' ? formatUsd(x) : formatSeconds(x, zh));
    return {
      head: now != null ? fmt(now) : null, headWarn: false,
      headTitle: key === 'cost_p50_usd' ? t('median cost per turn', '每轮成本中位数') : t('median time per turn', '每轮耗时中位数'),
      sub: a && b ? t(`vs last week ${b / a - 1 > 0 ? '+' : ''}${Math.round((b / a - 1) * 100)}%`, `比上周 ${b / a - 1 > 0 ? '+' : ''}${Math.round((b / a - 1) * 100)}%`)
        : now == null ? t('from the next online scoring', '下次线上评分后有') : t('median per turn', '每轮中位数'),
      subMark: false, series: [pts],
    };
  };
  const cols: [string, ReturnType<typeof caseCol>][] = [
    ['cognition', caseCol('cognition', [])],
    ['quality', caseCol('quality', ['O3_CORRECTIONS', 'O4_GOAL', 'O5_TOOLS'])],
    ['responsibility', caseCol('responsibility', ['O1_LANGUAGE'])],
    ['cost', metricCol('cost_p50_usd')],
    ['performance', metricCol('turn_p50_s')],
  ];
  const hasTrend = (s: Record<string, number>[]) => s.some((p) => weeks.filter((w) => p[w] != null).length >= 2);

  return (
    <div data-testid="five-dimensions">
      <QueryNote q={{ isLoading: history.isLoading || online.isLoading, isError: false }}>
        <div className="ev-five">
          {cols.map(([id, c]) => (
            <div key={id} className="lk-card" data-testid={`dimension-${id}`}>
              <span className="sf-note">{DIM_LABEL[id]?.[lang] ?? id}</span>
              <b data-empty={!c.head || undefined} data-warn={c.headWarn || undefined} title={c.headTitle} data-testid={`dimension-${id}-head`}>{c.head ?? t('no data yet', '还没有数据')}</b>
              {c.sub && <span className="sf-note" data-tone={c.subMark ? 'soon' : undefined} data-testid={`dimension-${id}-sub`}>{c.sub}</span>}
              <span className="sf-note ev-asks">{DIM_LABEL[id]?.q[lang]}</span>
              {hasTrend(c.series) && <Spark weeks={weeks} width={140} height={28}
                series={c.series.map((p, i) => ({ points: p, scaled: id === 'cost' || id === 'performance', color: SERIES_COLORS[i % SERIES_COLORS.length] }))} />}
            </div>
          ))}
        </div>
      </QueryNote>
      {failed && (
        <p className="sf-note ev-after ev-inline" data-tone="error" data-testid="dimensions-partial">
          <span>{t('Part of this did not load (run history or live sessions); a missing value here is not a zero.', '有一部分没加载出来（运行记录或真实会话）；这里缺的值不是 0。')}</span>
          <Act small icon="refresh" onClick={() => { if (history.isError) void history.refetch(); if (online.isError) void online.refetch(); }}>{t('Try again', '再试一次')}</Act>
        </p>
      )}
      <p className="sf-note ev-after">
        {t('Big number: release-blocking cases passed. The line under it: the weakest watched signal. Trend lines appear once two weeks have a value. Tone and style are not scored.',
          '大数字是拦上线的题通过数，下面一行是最弱的观测信号。有两周的数据后显示趋势线。语气风格不打分。')}
      </p>
    </div>
  );
}
