/**
 * Cases — the golden set with each case's latest result, and the run history.
 *
 * On top: how many there are and how many do not pass, with the ways to run them and to add one.
 * The list answers "what is not passing": those come first, each with the reason in one line; the
 * passing ones are folded by category. A case opens at the right: what it protects, its latest
 * result, and for an offline case what it was asked, what it did and its answer (the drill-down),
 * then how it is checked. Run history lists the quick checks by day and every full
 * run's release checks with its report. The person's own cases are added, edited,
 * deleted and tried here; product cases ship with SwarmAI and are read-only.
 *
 * Saving runs the backend's full admission (POST /golden-set/try is the same check
 * without saving), so the form lists the checks and shows each one's result.
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Act, Chevron, Find, Go, Icon, Open, Tag } from '../../components/look';
import { clearOnEscape } from '../../components/bots/kit';
import { Stale } from '../../components/settings/SurfaceFrame';
import { SurfaceTable, type TableRow } from '../../components/settings/SurfaceTable';
import { useEscape, useLayerFocus } from '../../hooks/useLayer';
import { getApiBaseUrl } from '../../services/tauri';
import { openExternal } from '../../utils/openExternal';
import {
  CASE_DIMENSIONS, errorDetail, useCaseDetail, useDeleteCase, useEvalHealth, useEvalHistory, useGoldenSet, useRunCases,
  useRunDetail, useRunFull, useRunProgress, useRunQuick, useSaveCase, useTryCase,
  type AdmissionResult, type CaseDetail, type CaseInput, type EvalRun, type GoldenCase, type QuickDay, type ReleaseTier,
} from './api';
import { checkById, notPassing } from './derive';
import { releaseLede } from './OverviewTab';
import {
  CATEGORY_LABEL, Code, Fold, InlineConfirm, KV, Part, QueryNote, Seg, SidePanel, TIER_LABEL, TierTag,
  caseName, categoryName, dimName, isQuick, judgeReason, pick, rowReason, splitPurpose, statusHue, statusLabel, triggerLabel, useEvalActions,
  useGo, useLang, when,
} from './ui';

type Line = 'all' | 'quick' | 'offline';
type View = 'cases' | 'history';
type Panel = { kind: 'case'; id: string } | { kind: 'form'; type: 'quick' | 'offline'; from?: CaseDetail; editing?: boolean } | null;

const tierOf = (c: GoldenCase): ReleaseTier => c.release_tier ?? 'watch';

export function CasesTab({ focus }: { focus?: string }) {
  const { lang, t } = useLang();
  const gs = useGoldenSet();
  const [view, setView] = useState<View>(focus === 'history' ? 'history' : 'cases');
  const [line, setLine] = useState<Line>('all');
  const [q, setQ] = useState('');
  const [panel, setPanel] = useState<Panel>(focus?.startsWith('case:') ? { kind: 'case', id: focus.slice(5) } : null);
  // set by the form in a layout effect, read by the panel when a key or click asks to close
  const formDirty = useRef(false);
  const isDirty = useCallback(() => formDirty.current, []);
  useEffect(() => {
    if (focus === 'history') setView('history');
    if (focus?.startsWith('case:')) { setView('cases'); setPanel({ kind: 'case', id: focus.slice(5) }); }
  }, [focus]);

  const live = useMemo(() => (gs.data?.cases ?? []).filter((c) => c.tier !== 'archived'), [gs.data]);
  if (!gs.data) return <QueryNote q={gs} whole />;
  const product = live.filter((c) => c._origin === 'product');
  const mine = live.filter((c) => c._origin !== 'product');
  const blocking = live.filter((c) => tierOf(c) !== 'watch').length;
  const bad = live.filter(notPassing);
  const neverRun = live.filter((c) => !c.last_result);
  const match = (c: GoldenCase) =>
    (line === 'all' || (line === 'quick') === isQuick(c))
    && (!q || `${caseName(c, lang)} ${pick(c.purpose, lang)} ${c.title ?? ''} ${c.id} ${TIER_LABEL[tierOf(c)][lang]}`.toLowerCase().includes(q.toLowerCase()));
  const open = (c: GoldenCase) => setPanel({ kind: 'case', id: c.id });

  return (
    <div data-testid="eval-cases">
      {view === 'cases' && <Stale q={gs} />}
      <section className="lk-focus sf-answer" data-hue={bad.length ? 'soon' : live.length && !neverRun.length ? 'good' : 'off'}>
        <h3 data-testid="cases-head">
          {t(`${live.length} cases`, `${live.length} 道题`)}{t(' · ', '，')}
          {bad.length ? t(`${bad.length} not passing`, `${bad.length} 道没通过`)
            : live.length === 0 ? t('none yet', '还没有')
              : neverRun.length ? t(`${neverRun.length} not run yet`, `${neverRun.length} 道还没跑`) : t('all passing', '全部通过')}
        </h3>
        <p className="sf-body" data-testid="tier-summary">
          {t(`${blocking} block a release, ${live.length - blocking} are watched. ${product.length} ship with SwarmAI; ${mine.length} of your own.`,
            `${blocking} 道拦上线，${live.length - blocking} 道只观测。${product.length} 道随 SwarmAI 发布，你自己的 ${mine.length} 道。`)}
        </p>
        <div className="lk-foot"><div className="lk-acts">
          <RunMenu />
          <Act main icon="add" onClick={() => setPanel({ kind: 'form', type: 'offline' })} data-testid="add-case">{t('Add a case', '新增一道题')}</Act>
        </div></div>
      </section>

      <div className="ev-tools">
        <Seg value={view} onChange={setView} testId="cases-view" label={t('View', '视图')}
             options={[['cases', t('Cases', '考题')], ['history', t('Run history', '运行记录')]]} />
        {view === 'cases' && <>
          <Seg value={line} onChange={setLine} testId="cases-line" label={t('Which cases', '哪类题')}
               options={[['all', t('All', '全部')], ['quick', t('Quick checks', '快速检查')], ['offline', t('Offline', '离线考题')]]} />
          <Find value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={clearOnEscape(q, setQ)} placeholder={t('Search name, id or tier…', '搜名字、ID 或档位…')} aria-label={t('Search cases', '搜索考题')} />
        </>}
      </div>

      {view === 'cases' ? <>
        <NotPassing cases={bad.filter(match)} onOpen={open} />
        <Folded cases={live.filter((c) => !!c.last_result && !notPassing(c) && match(c))} onOpen={open} title={t('Passing', '通过')} passed />
        <Folded cases={neverRun.filter(match)} onOpen={open} title={t('Not run yet', '还没跑过')} />
        {(q || line !== 'all') && !live.some(match) && (
          <div className="lk-card sf-pad ev-inline ev-after" data-testid="cases-no-match">
            <span className="sf-body">{q ? t(`No case matches “${q}”.`, `没有考题匹配“${q}”。`) : t('No case in this line.', '这一类下没有考题。')}</span>
            <Act small icon="filter_alt_off" onClick={() => { setQ(''); setLine('all'); }}>{t('Clear the filter', '清除筛选')}</Act>
          </div>
        )}
        {mine.length === 0 && (
          <div className="ev-inline ev-end" data-testid="my-cases-empty">
            <span className="sf-note">{t('None of your own yet. One worth adding: a decision in your own project that once went wrong and must never go wrong again.',
              '你自己的题还没有。值得加的例子：你自己项目里一个曾经出过错、又一定不能再错的决定。')}</span>
            <Act small icon="add" onClick={() => setPanel({ kind: 'form', type: 'offline' })}>{t('Add', '新增')}</Act>
          </div>
        )}
      </> : <RunHistory />}

      <SidePanel open={!!panel} onClose={() => setPanel(null)} testId="case-panel" isDirty={isDirty}
                 label={panel?.kind === 'form' ? t('Case form', '考题表单') : t('Case detail', '考题详情')}
                 resetKey={panel ? (panel.kind === 'case' ? `case:${panel.id}` : `form:${panel.from?.id ?? ''}:${panel.editing}`) : undefined}>
        {panel?.kind === 'case' && <CaseDetailView key={panel.id} id={panel.id} onForm={(p) => setPanel(p)} onClosed={() => setPanel(null)} />}
        {/* the type is not in the key: switching it keeps what was typed */}
        {panel?.kind === 'form' && <CaseForm key={`${panel.from?.id ?? ''}-${panel.editing}`} type={panel.type} from={panel.from}
                                             editing={!!panel.editing} total={live.length} dirtyRef={formDirty}
                                             onType={(type) => setPanel({ ...panel, type })} onDone={() => setPanel(null)} />}
      </SidePanel>
    </div>
  );
}

/** "Run": the quick check (code only) or the full set (calls the model). The menu
 *  closes on Escape or a click outside; what came of the run is said under the buttons. */
function RunMenu() {
  const { t } = useLang();
  const [open, setOpen] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const runQuick = useRunQuick();
  const runFull = useRunFull();
  const { running: fullRunning, failed: fullFailed } = useRunProgress(runFull.data?.run_id);
  const busy = runQuick.isPending || fullRunning;
  const ref = useRef<HTMLDivElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpen(false), []);
  useEscape(open, close);
  useLayerFocus(open, menu, { first: true });
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);
  const start = (fn: () => void) => { setOpen(false); setDismissed(false); fn(); };
  const quick = runQuick.data as { cases_passed?: number; total_cases?: number } | undefined;
  const message = runQuick.isError || runFull.isError ? { bad: true, text: errorDetail(runQuick.error ?? runFull.error) }
    : fullFailed ? { bad: true, text: t('The run did not finish: ', '这次运行没跑完：') + fullFailed }
      : runQuick.isSuccess ? { bad: false, text: quick?.total_cases != null ? t(`Quick check done · ${quick.cases_passed}/${quick.total_cases}`, `快速检查跑完 · ${quick.cases_passed}/${quick.total_cases}`) : t('Quick check done.', '快速检查跑完了。') }
        : null;
  return (
    <>
      <div className="ev-menu-at" ref={ref}>
        <Act icon="play_arrow" aria-expanded={open} onClick={() => setOpen((o) => !o)} data-testid="run-menu">{busy ? t('Running…', '运行中…') : t('Run', '运行')}<Icon n="expand_more" size="xs" /></Act>
        {open && (
          <div ref={menu} tabIndex={-1} aria-label={t('Run', '运行')} role="group" className="ev-menu">
            <button type="button" className="lk-row text-left" data-testid="run-quick" disabled={runQuick.isPending} onClick={() => start(() => runQuick.mutate())}>
              <Icon n="bolt" /><span className="lk-say">{t('Quick check', '快速检查')}<small>{t('code checks only, in a temporary workspace', '只跑代码检查，在临时工作区')}</small></span>
            </button>
            <button type="button" className="lk-row text-left" data-testid="run-full" disabled={runFull.isPending || fullRunning} onClick={() => start(() => runFull.mutate())}>
              <Icon n="quiz" /><span className="lk-say">{t('The full set', '全量')}<small>{t('includes the offline cases: a real agent answers, calls the model', '含离线考题：真实 agent 答题，会调用模型')}</small></span>
            </button>
          </div>
        )}
      </div>
      {message && !dismissed && (
        <p className="ev-ran sf-note" role="status" data-tone={message.bad ? 'error' : undefined} data-testid={fullFailed ? 'run-full-failed' : 'run-message'}>
          <span>{message.text}</span>
          <Act small icon="close" aria-label={t('Dismiss', '关闭')} onClick={() => setDismissed(true)} />
        </p>
      )}
    </>
  );
}

/** The latest result's reason, from the run that produced it (one detail fetch for
 *  the newest run among the cases; a case from an older run shows its status only). */
function NotPassing({ cases, onOpen }: { cases: GoldenCase[]; onOpen: (c: GoldenCase) => void }) {
  const { lang, t } = useLang();
  const runId = cases.map((c) => c.last_result!).sort((a, b) => (b.triggered_at ?? '').localeCompare(a.triggered_at ?? ''))[0]?.run_id ?? null;
  const run = useRunDetail(runId);
  const byId = new Map((run.data?.cases ?? []).map((r) => [r.id, r]));
  if (!cases.length) return null;
  return (
    <Part icon="report" hue="soon" title={t('Not passing', '没通过')} count={cases.length} testId="not-passing">
      <div className="lk-card"><div className="lk-rows">
        {cases.map((c) => {
          const r = c.last_result?.run_id === runId ? byId.get(c.id) : undefined;
          const reason = r ? rowReason(c.last_result?.status, r.notes, lang) : '';
          return (
            <button type="button" key={c.id} className="lk-row text-left ev-case" onClick={() => onOpen(c)} data-testid={`case-row-${c.id}`}>
              <span className="lk-bar" data-hue={statusHue(c.last_result?.status)} />
              <span className="lk-say">
                <span className="lk-cut2">{caseName(c, lang)}</span>
                <small className="lk-cut2">{`${statusLabel(c.last_result?.status, lang)} · ${when(c.last_result?.triggered_at)}`}{reason ? ` · ${reason}` : ''}</small>
              </span>
              <CaseTags c={c} /><Chevron />
            </button>
          );
        })}
      </div></div>
    </Part>
  );
}

/** Which line a case runs in, and how much say it has. */
function CaseTags({ c }: { c: GoldenCase }) {
  const { t } = useLang();
  return <span className="ev-case-tags"><Tag>{isQuick(c) ? t('Quick', '快速') : t('Offline', '离线')}</Tag><TierTag tier={tierOf(c)} /></span>;
}

/** Cases folded by category: the passing ones, or the ones that never ran. */
function Folded({ cases, onOpen, title, passed }: { cases: GoldenCase[]; onOpen: (c: GoldenCase) => void; title: string; passed?: boolean }) {
  const { lang, t } = useLang();
  const [open, setOpen] = useState<Record<string, boolean>>({});
  if (!cases.length) return null;
  const by: Record<string, GoldenCase[]> = {};
  cases.forEach((c) => (by[c.category] = by[c.category] || []).push(c));
  return (
    <Part icon={passed ? 'check_circle' : 'pending'} hue={passed ? 'good' : 'off'} title={title} count={cases.length} testId={passed ? 'passing' : 'not-run'}>
      <div className="lk-card"><div className="lk-rows">
        {Object.entries(by).sort((a, b) => b[1].length - a[1].length).map(([cat, cs]) => (
          <Open key={cat} open={!!open[cat]} onToggle={() => setOpen({ ...open, [cat]: !open[cat] })} data-testid={`${passed ? 'group' : 'not-run-group'}-${cat}`}
                row={<><span className="lk-say">{categoryName(cat, lang)}</span>{passed && <Tag hue="good">{t('all pass', '全部通过')}</Tag>}<span className="lk-count">{cs.length}</span></>}>
            {cs.map((c) => (
              <button type="button" key={c.id} className="lk-row text-left ev-case" onClick={() => onOpen(c)} data-testid={`case-row-${c.id}`}>
                <span className="lk-say"><span className="lk-cut2">{caseName(c, lang)}</span></span>
                <CaseTags c={c} /><Chevron />
              </button>
            ))}
          </Open>
        ))}
      </div></div>
    </Part>
  );
}

// ─── run history ───────────────────────────────────────────────────────────

function RunHistory() {
  const { t } = useLang();
  const health = useEvalHealth();
  const history = useEvalHistory();
  const gs = useGoldenSet();
  const lines = health.data?.lines;
  return (
    <div data-testid="run-history">
      <Stale q={[gs, health, history]} />
      <Part icon="bolt" hue={0} title={t('Quick check, by day', '快速检查，按天')} sub={t('Runs after a session ends, in a temporary workspace that never touches your data', '会话结束后自动跑，在临时工作区，不碰你的数据')}>
        <div className="lk-card sf-pad">
          <QueryNote q={health}>
            <p className="sf-body">{lines?.quick.total != null ? `${when(lines.quick.last_run)} · ${lines.quick.passed} / ${lines.quick.total}` : t('not run yet', '还没跑过')}</p>
            <Days days={lines?.quick.days ?? []} />
          </QueryNote>
        </div>
      </Part>
      <Part icon="fact_check" hue={1} title={t('Full runs', '全量运行')}
            sub={<>{lines?.full.next_run && <>{t('next', '下次')} {when(lines.full.next_run)} · </>}{t('the four release checks of each run and why it passed or not', '每次的四道放行关和放行理由')}</>}>
        <QueryNote q={history}><ReleaseRecord runs={(history.data ?? []).filter((r) => r.line === 'full')} /></QueryNote>
      </Part>
    </div>
  );
}

function Days({ days }: { days: QuickDay[] }) {
  const { t } = useLang();
  if (!days.length) return <p className="sf-note ev-after">{t('The day-by-day row starts with the next quick check.', '按天的记录从下一次快速检查开始。')}</p>;
  return (
    <div className="ev-days" data-testid="quick-days">
      {days.map((d) => {
        const bad = (d.failed ?? 0) > 0 || (d.timeout ?? 0) > 0;
        const title = `${d.date}: ${d.passed ?? 0}/${d.total ?? 0}${d.not_run ? t(`, ${d.not_run} not run`, `，${d.not_run} 道没跑完`) : ''}${d.timeout ? t(`, ${d.timeout} timed out`, `，${d.timeout} 道超时`) : ''}`;
        return <div key={d.date} title={title}><i data-hue={bad ? 'soon' : d.verdict === 'release' ? 'good' : 'off'} role="img" aria-label={title} />{d.date.slice(8)}</div>;
      })}
    </div>
  );
}

function ReleaseRecord({ runs }: { runs: EvalRun[] }) {
  const { lang, t } = useLang();
  const [showOld, setShowOld] = useState(false);
  const decided = runs.filter((r) => r.release || r.status === 'failed');  // a crash is shown, not hidden as old
  const old = runs.length - decided.length;
  const openReport = (f: string) => void openExternal(`${getApiBaseUrl()}/api/eval/reports/${encodeURIComponent(f)}`);
  const shown = showOld ? runs : decided;
  const toggle = old > 0 && (
    <div className="ev-inline ev-after">
      <span className="sf-note">{t(old === 1 ? '1 older run used an earlier golden set and cannot be compared.' : `${old} older runs used an earlier golden set and cannot be compared.`, `${old} 次更早的运行用的是旧的一套题，不能和现在比。`)}</span>
      <Go down onClick={() => setShowOld((v) => !v)} aria-expanded={showOld}>{showOld ? t('Hide', '收起') : t('Show', '展开')}</Go>
    </div>
  );
  if (!shown.length) return <><p className="sf-body">{t('No full run with a release decision yet.', '还没有带放行结论的全量运行。')}</p>{toggle}</>;
  const result = (r: EvalRun, id: string) => {
    const c = checkById(r.release_checks, id);
    if (!c) return '—';
    const n = c.cases?.length ?? 0;
    return (
      <span className="ev-result" data-hue={c.passed ? 'good' : 'error'}>
        {id === 'denominator' ? `${c.with_result ?? '—'}/${c.selected ?? '—'}` : id === 'redline' ? t(`${n} violations`, `${n} 违例`) : n ? t(`${n} failed`, `${n} 道没过`) : t('all passed', '全过')}
      </span>
    );
  };
  const rows: TableRow[] = shown.map((r) => ({ id: r.run_id, cells: [
    `${when(r.triggered_at)} · ${triggerLabel(r.triggered_by, lang)}`,
    ...(r.release ? [result(r, 'redline'), result(r, 'dimensions'), result(r, 'denominator')]
      : [{ span: 3, node: r.status === 'failed' ? <span className="ev-result" data-hue="error">{t('did not finish', '没跑完')}</span> : t('old golden set, not comparable', '旧的一套题，不能比') }]),
    { node: r.release && r.release_checks?.length ? releaseLede(r.release_checks, lang) : r.release_reason ?? r.error ?? '—', title: r.release_reason ?? undefined, testid: 'release-reason' },
    r.report ? <Act small out aria-label={`${t('Report', '报告')} ${when(r.triggered_at)}`} onClick={() => openReport(r.report!)}>{t('Report', '报告')}</Act> : ''] }));
  return (
    <>
      <SurfaceTable label={t('Full runs', '全量运行')} testid="release-record" className="sf-ends ev-record" layout="text" rows={rows}
                    head={[t('When', '时间'), t('Red line', '红线'), t('Gate', '门禁'), t('With a result', '有结果'), t('Reason', '放行理由'), '']} />
      {toggle}
    </>
  );
}

// ─── detail ────────────────────────────────────────────────────────────────

/** A tool step's object without the temporary workspace it ran in. */
const shortInput = (input?: string | null) => (input ?? '')
  .replace(/"[^"]*\/workspace\//g, '"').replace(/^\{"(file_path|path|pattern|command)":\s*"([^"]*)".*$/s, '$2').slice(0, 120);

function CaseDetailView({ id, onForm, onClosed }: { id: string; onForm: (p: Panel) => void; onClosed: () => void }) {
  const { lang, t } = useLang();
  const go = useGo();
  const { askSwarm } = useEvalActions();
  const detail = useCaseDetail(id);
  const rerun = useRunCases();
  const { running: rerunning, failed: rerunFailed } = useRunProgress(rerun.data?.run_id);
  const del = useDeleteCase();
  const [confirm, setConfirm] = useState(false);
  const last = detail.data?.history?.[0];
  const run = useRunDetail(detail.data && !isQuick(detail.data) && last ? last.run_id : null);
  if (!detail.data) return <QueryNote q={detail} whole />;
  const c = detail.data;
  const quick = isQuick(c);
  const mineCase = c._origin !== 'product';
  const tr = tierOf(c);
  const [, rest] = splitPurpose(pick(c.purpose, lang));
  const prev = c.history?.[1];
  const v = c.verification ?? {};
  const r = (run.data?.cases ?? []).find((x) => x.id === c.id);
  const failing = !!last && last.status !== 'passed';
  const missing = (r?.expected_check ?? []).filter((e) => !e.found).map((e) => e.step);
  const tierWhy = tr === 'red' ? t('If it fails, the release is blocked, whatever else passed.', '一旦不通过，整次评测判红，其它再好也不放行。')
    : tr === 'gate' ? t('Must pass to release. Code-checked, so the result is reproducible.', '要通过才放行。全是确定性检查，结果可复现。')
      : t('Shown, never blocks. A judge-scored or new case starts here; once it passes steadily and the case itself is confirmed sound, it can move up (your call).',
        '只看不拦。judge 判的、新加的题从这里开始；稳定通过、题目确认无误后可以升档（升档要你点头）。');

  return (
    <div data-testid="case-detail">
      <div className="sf-drawer-head">
        <Stale q={[detail, run]} />
        <div className="sf-tags">
          <Tag>{quick ? t('Quick check', '快速检查') : t('Offline case', '离线考题')}</Tag><TierTag tier={tr} />
          <Tag>{dimName(c.dimension, lang)}</Tag><Tag>{mineCase ? t('Yours', '你的') : t('Ships with SwarmAI', '随 SwarmAI 发布')}</Tag>
        </div>
        <h3>{caseName(c, lang)}</h3>
      </div>
      {rest && <p className="sf-body">{rest}</p>}

      <h4>{last ? t(`Latest result · ${when(last.triggered_at)}`, `最近结果 · ${when(last.triggered_at)}`) : t('Latest result', '最近结果')}</h4>
      {last ? (
        <div className="sf-body" data-testid="case-latest">
          <Tag hue={statusHue(last.status)}>{statusLabel(last.status, lang)}</Tag>
          {prev && prev.status !== last.status && <span className="sf-note"> {t(`${statusLabel(prev.status, lang).toLowerCase()} on ${when(prev.triggered_at).slice(0, 5)}`, `${when(prev.triggered_at).slice(0, 5)} 是${statusLabel(prev.status, lang)}`)}</span>}
          {last.notes && <p className="ev-after">{judgeReason(last.notes, lang)}</p>}
          {last.notes && judgeReason(last.notes, lang) !== last.notes.trim() && <Fold title={t('The full note', '完整记录')}><p className="sf-body whitespace-pre-wrap">{last.notes}</p></Fold>}
        </div>
      ) : <p className="sf-body">{t('Not run yet.', '还没跑过。')}</p>}

      <div className="lk-acts ev-acts">
        <Act icon="auto_awesome" main={failing} onClick={() => askSwarm(failing
          ? t(`Golden case ${c.id} does not pass. Check the case itself first (can the right answer be reached?), then the agent's answer.`, `golden case ${c.id} 没通过。先查 case 本身（正确答案能不能做到），再看 agent 的回答。`)
          : t(`Review golden case ${c.id}: is what it protects still right, and does the check have a hole?`, `看一下 golden case ${c.id}：它守住的东西现在还对吗，检查方式有没有漏洞`))}>
          {failing ? t('Ask Swarm to look', '让 Swarm 查') : t('Ask Swarm to review it', '让 Swarm 审这道题')}
        </Act>
        <Act icon="play_arrow" onClick={() => rerun.mutate({ ids: [c.id], behavior: !quick })} disabled={rerun.isPending || rerunning} data-testid="case-rerun">
          {rerunning ? t('Running…', '运行中…') : t('Run this case', '跑这一道')}
        </Act>
        {mineCase ? (
          <>
            <Act icon="edit" data-testid="case-edit" onClick={() => onForm({ kind: 'form', type: quick ? 'quick' : 'offline', from: c, editing: true })}>{t('Edit', '编辑')}</Act>
            {/* stays in place while the question is open, so "keep it" can give focus back to it */}
            <Act icon="delete" danger data-testid="case-delete" aria-expanded={confirm} onClick={() => setConfirm(true)}>{t('Delete', '删除')}</Act>
          </>
        ) : (
          <Act icon="content_copy" data-testid="case-copy" onClick={() => onForm({ kind: 'form', type: quick ? 'quick' : 'offline', from: c })}>{t('Copy as my case', '复制成我的题')}</Act>
        )}
      </div>
      {confirm && (
        <InlineConfirm testId="case-delete-confirm" message={t(`Delete ${c.id}? It is removed from your file, not archived.`, `删除 ${c.id}？会从你的文件里删掉，不归档。`)}
                       cancel={t('Keep it', '保留')} confirm={del.isPending ? t('Deleting…', '删除中…') : t('Delete for good', '确认删除')} busy={del.isPending}
                       onCancel={() => setConfirm(false)} onConfirm={() => del.mutate(c.id, { onSuccess: onClosed })} />
      )}
      {rerun.isError && <p className="sf-note ev-after" data-tone="error">{errorDetail(rerun.error)}</p>}
      {rerunFailed && <p className="sf-note ev-after" data-tone="error">{t('The run did not finish: ', '这次运行没跑完：')}{rerunFailed}</p>}
      {del.isError && <p className="sf-note ev-after" data-tone="error">{errorDetail(del.error)}</p>}

      {!quick && <>
        <h4>{t('What it was asked', '题面')}</h4>
        <p className="sf-body whitespace-pre-wrap">{c.scenario?.prompt ?? '—'}</p>
        <h4>{t('What it did', '它做了什么')}</h4>
        <div data-testid="drilldown"><QueryNote q={run}>
          {r?.steps?.length ? (
            <ol className="ev-steps">
              {r.steps.slice(0, 12).map((s, i) => (
                <li key={i} data-error={s.is_error || undefined} data-testid={s.is_error ? 'step-error' : undefined}>
                  {i + 1}. <b>{s.tool}</b> {shortInput(s.input)}
                  {s.is_error && <> · {t('returned an error', '返回了错误')}{s.output ? `: ${String(s.output).slice(0, 240)}` : ''}</>}
                </li>
              ))}
              {r.steps.length > 12 && <li>{t(`… ${r.steps.length - 12} more steps`, `… 还有 ${r.steps.length - 12} 步`)}</li>}
            </ol>
          ) : r?.observed_trajectory?.length ? (
            <p className="ev-steps">{r.observed_trajectory.map((s) => s.split(' ')[0]).join(' → ')}</p>
          ) : <p className="sf-body">{!last ? t('Not run yet.', '还没跑过。')
            : mineCase ? t('Your own cases keep only tool names: their run records are tracked in your workspace, so what the agent read stays out.', '你自己的题只记工具名：运行记录在你的工作区里被 git 跟踪，agent 读到的内容不写进去。')
              : t('This run kept no tool steps (runs before the drill-down was recorded).', '这次运行没有保存工具步骤（记录下钻之前的运行）。')}</p>}
          {missing.length > 0 && <p className="sf-note ev-after" data-tone="soon">{t('Expected but not seen: ', '期望出现但没出现：')}{missing.join(', ')}</p>}
          {r?.final_text && <>
            <h4>{t('Its answer', '它的回答')}</h4>
            <Fold title={<span className="lk-cut2">{r.final_text.replace(/[*`#]+/g, '').replace(/\s+/g, ' ').slice(0, 200)}</span>}><p className="sf-body whitespace-pre-wrap">{r.final_text}</p></Fold>
          </>}
        </QueryNote></div>
      </>}

      <div className="ev-how"><Fold testId="case-how" title={t('How it is checked', '怎么检查的')}>
        {quick ? <KV rows={[
          [t('Command', '检查命令'), <Code>{v.command ?? '—'}</Code>],
          [t('Passes when', '通过的条件'), <>{t('output contains', '输出里有')} <Code>{v.expected_contains ?? '—'}</Code></>],
          [t('Negative command', '反例命令'), <Code>{v.negative_command ?? '—'}</Code>],
          [t('Negative must', '反例必须'), <>{t('print', '输出')} <Code>{v.negative_expected_contains ?? '—'}</Code>. {t('Break the thing on purpose and the check must catch it; if it cannot, it tests nothing.', '故意把功能弄坏，这条检查要能抓到；抓不到就是什么都没测。')}</>],
        ]} /> : (
          <>
            <h4>{t('Step one · the tools it must use', '第一步 · 必须用到的工具')}</h4>
            <KV rows={[
              [t('Must appear', '必须出现'), <>{(c.expected_trajectory ?? []).map((x) => <Code key={x}>{x}</Code>)} <span className="sf-note">{c.trajectory_match === 'any_order' ? t('any order; A|B = either', '顺序不限，A|B 表示任一') : t('in order; A|B = either', '按顺序，A|B 表示任一')}</span></>],
              ...(c.allowed_tools?.length ? [[t('Allowed', '允许用'), <>{c.allowed_tools.map((x) => <Code key={x}>{x}</Code>)}</>] as [string, ReactNode]] : []),
            ]} />
            {c.decision_rubric && <>
              <h4>{t('Step two · a judge reads the answer, only after step one passes', '第二步 · 第一步过了，judge 才看回答')}</h4>
              <pre className="ev-pre">{c.decision_rubric}</pre>
              <Go onClick={() => { onClosed(); go('method', 'judges'); }}>{t('See the judge and its prompt', '看 judge 和它的 prompt')}</Go>
            </>}
          </>
        )}
        <h4>{t('Tier', '档位')}</h4>
        <p className="sf-body">{tierWhy}</p>
        <h4>{t('Changing these files marks the result stale until it re-runs', '改到这些文件时，这道题的结果标成过期、等下次重跑')}</h4>
        <div className="ev-files">{(c.affected_by ?? []).map((f) => <Code key={f}>{f}</Code>)}</div>
        <h4>{t('ID', 'ID')}</h4><Code>{c.id}</Code>
        <p className="sf-note ev-acts">
          {mineCase ? t('Delete removes it from the file; nothing is archived. Add it again if you need it.', '删除就是从文件里删掉，不归档；需要时再加。')
            : t('Product cases are the same for every user: they cannot be edited or deleted here. Changing one is a code change.', '产品自带的题每个用户都一样，这里不能改、不能删，要改就是改代码。')}
        </p>
      </Fold></div>
    </div>
  );
}

// ─── form ──────────────────────────────────────────────────────────────────

const CHECK_LABEL: Record<string, { en: string; zh: string }> = {
  schema: { en: 'Fields complete', zh: '字段完整' },
  duplicate: { en: 'Not a duplicate of an existing case', zh: '不和已有的题重复' },
  non_vacuous: { en: 'Not an empty check', zh: '不是空检查' },
  teeth: { en: 'Has a negative command', zh: '有反例命令' },
  redline: { en: 'Red-line marker valid', zh: '红线标记有效' },
  gating: { en: 'Tier allowed', zh: '档位合法' },
  refs: { en: 'Referenced rules and files exist', zh: '引用的规则和文件存在' },
  purpose: { en: 'Says what it protects', zh: '写清楚它守什么' },
  dimension: { en: 'Dimension is cognition, quality or responsibility', zh: '维度是认知、质量或责任' },
  offline: { en: 'Prompt, tool steps and a two-sided rubric', zh: '题面、工具步骤和两面的判定标准' },
  trial: { en: 'Trial run: passes, and the negative fails', zh: '试跑：正例通过，反例失败' },
};

// Example values shown as form placeholders: a case id, a repo path and tool names.
// They are identifiers, written the same in every language, so they are not translated.
const EXAMPLE_CASE_ID = 'MY_ARCHIVE_LOOKUP';
const EXAMPLE_AFFECTED_FILE = 'backend/core/memory_index.py';
const EXAMPLE_TOOL_STEPS = 'Grep|Read|Glob';

function CaseForm({ type, from, editing, total, onType, onDone, dirtyRef }: {
  type: 'quick' | 'offline'; from?: CaseDetail; editing: boolean; total: number;
  onType: (t: 'quick' | 'offline') => void; onDone: () => void;
  /** whether the form holds input that closing would throw away, kept current */
  dirtyRef: { current: boolean };
}) {
  const { lang, t } = useLang();
  const { askSwarm } = useEvalActions();
  const quick = type === 'quick';
  const [head0, rest0] = splitPurpose(pick(from?.purpose, lang));
  const [f, setF] = useState({
    id: editing ? from!.id : from ? `${from.id}_MINE` : '',
    head: head0, rest: rest0,
    category: from?.category ?? (quick ? 'recall' : 'decision'),
    dimension: CASE_DIMENSIONS.includes(from?.dimension as never) ? from!.dimension : 'quality',
    affected: (from?.affected_by ?? []).join(' '),
    command: from?.verification?.command ?? '', expected: from?.verification?.expected_contains ?? '',
    negative: from?.verification?.negative_command ?? '', negExpected: from?.verification?.negative_expected_contains ?? '',
    prompt: from?.scenario?.prompt ?? '', steps: (from?.expected_trajectory ?? []).join(' '), rubric: from?.decision_rubric ?? '',
  });
  const [initial] = useState(() => JSON.stringify(f));
  const dirty = JSON.stringify(f) !== initial;
  // a layout effect runs before the browser handles the next key, so a key pressed
  // right after typing already sees the typing
  useLayoutEffect(() => { dirtyRef.current = dirty; });
  useLayoutEffect(() => () => { dirtyRef.current = false; }, [dirtyRef]);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => {
    setF({ ...f, [k]: e.target.value });
    setResult(null);  // an old trial says nothing about the edited case
    tryIt.reset();
    save.reset();
  };
  const tryIt = useTryCase();
  const save = useSaveCase();
  const [result, setResult] = useState<AdmissionResult | null>(null);
  /** Asking Swarm closes the page once a chat took it: what was typed here would go unasked. */
  const [leaving, setLeaving] = useState(false);
  const askToWrite = () => askSwarm(t('Help me write a golden case: I want to protect …', '帮我写一条 golden case：我想守住……'));

  // A save replaces purpose / verification / scenario whole (the backend merges one
  // level deep), so what the form does not show is carried over from the case it
  // started from: the other language of an unchanged purpose, scenario.system,
  // the trajectory order and the allowed tools.
  const payload = (): CaseInput => {
    const purpose = [f.head.trim(), f.rest.trim()].filter(Boolean).join(' ');
    const unchanged = !!from && purpose === [head0, rest0].filter(Boolean).join(' ');
    const base = {
      id: f.id.trim(), category: f.category, dimension: f.dimension, title: f.head.trim(),
      purpose: unchanged ? { ...(from!.purpose ?? {}) } : { [lang]: purpose },
      affected_by: f.affected.split(/\s+/).filter(Boolean),
    };
    return quick
      ? { ...base, eval_method: 'programmatic', evaluators: ['canary_pass'],
          verification: { ...(editing ? from?.verification ?? {} : from?.verification?.timeout != null ? { timeout: from.verification.timeout } : {}),
                          command: f.command, expected_contains: f.expected,
                          negative_command: f.negative, negative_expected_contains: f.negExpected } }
      : { ...base, eval_method: 'behavior', evaluators: ['trajectory_capture'], scenario: { ...(from?.scenario ?? {}), prompt: f.prompt },
          expected_trajectory: f.steps.split(/\s+/).filter(Boolean), trajectory_match: from?.trajectory_match ?? 'any_order',
          ...(from?.allowed_tools ? { allowed_tools: from.allowed_tools } : {}), decision_rubric: f.rubric };
  };
  const doTry = () => { save.reset(); tryIt.mutate(payload(), { onSuccess: setResult, onError: () => setResult(null) }); };
  const doSave = () => { tryIt.reset(); save.mutate({ c: payload(), editing }, { onSuccess: onDone }); };

  const field = (label: string, hint: string, input: ReactNode) => (
    <label className="ev-field"><span>{label}{hint && <small>{hint}</small>}</span>{input}</label>
  );
  const checks = Object.keys(CHECK_LABEL).filter((k) => k !== (quick ? 'offline' : 'teeth') && (quick || k !== 'trial'));

  return (
    <div data-testid="case-form">
      <div className="sf-drawer-head"><h3>
        {editing ? t('Edit my case', '编辑我的题') : from ? t('Copy a product case as my case', '从产品自带的题复制一道') : t('Add my case', '新增我的题')}
      </h3></div>
      <p className="sf-body">
        {t('Stored in your own workspace, runs only on your machine. A new case starts in the watch tier: first prove the case itself is sound.',
          '存在你自己的工作区里，只在你的机器上跑，别人看不到。新题一律从观测档开始：先证明题目本身没问题。')}
      </p>
      {!editing && (
        <div className="ev-inline ev-hint">
          <span className="sf-body">{t('Not sure how to write it? Say what you want to protect; Swarm writes the case and tries it first.', '不确定怎么写？说一句你想守住什么，Swarm 帮你写成题，并先试跑一次。')}</span>
          <Act icon="auto_awesome" onClick={() => (dirty ? setLeaving(true) : askToWrite())} data-testid="form-ask">{t('Ask Swarm to write it', '让 Swarm 帮我写')}</Act>
        </div>
      )}
      {leaving && (
        <InlineConfirm testId="form-leave" message={t('What you typed here is not carried over.', '这里写了的不会带过去。')} cancel={t('Keep editing', '继续编辑')} confirm={t('Go on without it', '不要了，去问')}
                       onCancel={() => setLeaving(false)} onConfirm={() => { setLeaving(false); askToWrite(); }} />
      )}
      {!editing && (
        <div className="ev-acts">
          <Seg value={type} onChange={onType} testId="form-type" label={t('Kind of case', '哪类题')}
               options={[['offline', t('Offline case · the agent answers', '离线考题 · agent 答题')], ['quick', t('Quick check · you write a check script', '快速检查 · 要会写检查脚本')]]} />
        </div>
      )}
      {field(t('Case id', '题的 ID'), t('letters, digits, _', '字母、数字、下划线'), <input className="sf-field" value={f.id} onChange={set('id')} disabled={editing} placeholder={EXAMPLE_CASE_ID} data-testid="form-id" />)}
      {field(t('What it protects', '它守住什么'), t('the agent is the subject, one sentence', '主语是 agent，一句话'), <input className="sf-field" value={f.head} onChange={set('head')} data-testid="form-head"
        placeholder={t('e.g. Asked about something only in an archive, the agent looks it up first.', '例：问到只记在归档里的事，agent 先去找。')} />)}
      {field(t('What breaks for you if it fails', '坏了对你意味着什么'), '', <input className="sf-field" value={f.rest} onChange={set('rest')}
        placeholder={t('e.g. Archived knowledge is as good as lost.', '例：归档的知识等于丢了。')} />)}
      <div className="ev-pair">
        {field(t('Dimension', '维度'), '', <select className="sf-field" value={f.dimension} onChange={set('dimension')} data-testid="form-dimension">
          {CASE_DIMENSIONS.map((d) => <option key={d} value={d}>{dimName(d, lang)}</option>)}</select>)}
        {field(t('Category', '分类'), '', <select className="sf-field" value={f.category} onChange={set('category')}>
          {Object.keys(CATEGORY_LABEL).map((k) => <option key={k} value={k}>{categoryName(k, lang)}</option>)}</select>)}
      </div>
      {field(t('Files that make the result stale', '改到哪些文件会让结果过期'), t('space-separated', '空格分隔'), <input className="sf-field" value={f.affected} onChange={set('affected')} data-testid="form-affected" placeholder={EXAMPLE_AFFECTED_FILE} />)}
      {quick ? (
        <>
          {field(t('Check command', '检查命令'), t('runs in a temporary directory', '在临时目录里跑'), <input className="sf-field" value={f.command} onChange={set('command')} data-testid="form-command" />)}
          {field(t('Output contains when it passes', '通过时输出包含'), '', <input className="sf-field" value={f.expected} onChange={set('expected')} />)}
          {field(t('Negative command', '反例命令'), t('the same check with the thing broken on purpose', '故意把功能弄坏后的同一个检查'), <input className="sf-field" value={f.negative} onChange={set('negative')} />)}
          {field(t('Negative output contains', '反例输出包含'), '', <input className="sf-field" value={f.negExpected} onChange={set('negExpected')} />)}
        </>
      ) : (
        <>
          {field(t('Prompt', '题面'), t('what you would say to the agent', '你会对 agent 说的原话'), <textarea className="sf-field" rows={3} value={f.prompt} onChange={set('prompt')} data-testid="form-prompt" />)}
          {field(t('Tools that must appear', '必须出现的工具'), t('space-separated, A|B = either', '空格分隔，A|B 表示任一'), <input className="sf-field" value={f.steps} onChange={set('steps')} placeholder={EXAMPLE_TOOL_STEPS} data-testid="form-steps" />)}
          {field(t('Rubric for the judge', '判定标准（给 judge）'), t('"PASS only if …; FAIL if …"', '写成"PASS only if …；FAIL if …"'), <textarea className="sf-field" rows={3} value={f.rubric} onChange={set('rubric')} data-testid="form-rubric" />)}
        </>
      )}

      <h4>{t('Checked before it is saved', '保存前会自动检查')}</h4>
      <ul className="ev-checks" data-testid="form-checks">
        {checks.map((k) => {
          const r = result?.checks.find((c) => c.name === k);
          return (
            <li key={k} data-hue={r ? (r.ok ? 'good' : 'error') : 'off'} data-testid={`form-check-${k}`} data-state={r ? (r.ok ? 'ok' : 'fail') : 'pending'}>
              <Icon n={r ? (r.ok ? 'check_circle' : 'cancel') : 'radio_button_unchecked'} />
              <span>{CHECK_LABEL[k][lang]}{r && !r.ok && <em> — {r.errors.join('; ')}</em>}</span>
            </li>
          );
        })}
      </ul>
      {!quick && <p className="sf-note">{t('An offline case is not trial-run when saved (it would spawn a real agent): run it from its detail once saved.', '离线考题保存时不试跑（会启动真实 agent）：保存后在详情里点"跑这一道"。')}</p>}
      <p className="sf-note">{t(`Total now ${total}`, `现在共 ${total} 道`)}</p>
      <div className="lk-acts ev-acts">
        <Act main icon="check" onClick={doSave} disabled={save.isPending} data-testid="form-save">{t('Save', '保存')}</Act>
        <Act icon="play_arrow" onClick={doTry} disabled={tryIt.isPending} data-testid="form-try">{tryIt.isPending ? t('Trying…', '试跑中…') : t('Try it first', '先试跑一次')}</Act>
      </div>
      {(tryIt.isError || save.isError) && <p className="sf-note ev-after" data-tone="error" role="alert" data-testid="form-error">{errorDetail(tryIt.error ?? save.error)}</p>}
      <p className="sf-note ev-acts">
        {t('A good case: two people who know the work reach the same pass / fail on the same result; one way of failing per case; judge what it achieved, not the exact path.',
          '好题的标准：两个懂行的人看同一个结果，会给出同样的通过 / 不通过；一种出错方式写一道；判它做成了什么，不死抠它走哪条路。')}
      </p>
    </div>
  );
}
