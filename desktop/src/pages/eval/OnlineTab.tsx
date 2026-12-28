/**
 * Live sessions — the owner's real sessions of the last week (backend
 * jobs/handlers/session_quality). It leads with the one number a person feels (how
 * many sessions they had to correct: the same count over the same weeks as Needs You), then the code check on every turn, the
 * judge's sample in one sentence (its random layer said apart, and "not calibrated"
 * until the owner's labels check it both ways), the sessions it scored low and the
 * random ones it scored normal: one line each, opened in place for the full reason, a
 * label (the judge's calibration, only when this batch takes labels) and hand-offs. No
 * expected answer; every measure here is in the watch tier and never blocks a release.
 */
import { useState, type ReactNode } from 'react';
import { Act, Chevron, Go, Open } from '../../components/look';
import { Stale } from '../../components/settings/SurfaceFrame';
import { useCalibrate, useEvalHealth, useRunOnline, useSessionQuality, errorDetail, type OnlineCheck, type OnlineLow, type OnlineScoring } from './api';
import { onlineLabel } from './OverviewTab';
import { Part, QueryNote, pct, useEvalActions, useLang, when, type Lang } from './ui';

/** Sessions of a list shown before "N more". */
const SHOWN = 4;

/** Below this share a meter is marked (the backend's rule 8 lists a check failing in 10% or more). */
const MARK = 0.9;

export function OnlineTab() {
  const { lang, t } = useLang();
  const q = useSessionQuality();
  const health = useEvalHealth();
  const run = useRunOnline();
  if (!q.data) return <QueryNote q={q} whole />;
  const on = q.data;
  const cal = on.calibration;
  const o3 = on.checks?.O3_CORRECTIONS;
  const corrected = o3?.checked ? o3.failed ?? null : null;
  const repeated = on.repeat_corrections?.repeats ?? 0;
  const next = health.data?.lines?.online.next_run;
  const goal = on.checks?.O4_GOAL;
  const tool = on.checks?.O5_TOOLS;
  const ok = (k?: OnlineCheck) => (k?.checked != null && k.failed != null ? k.checked - k.failed : null);
  const randomLayer = on.judge_layers?.random;
  const normal = on.normal_details ?? [];
  // O4/O5 count the targeted layer only (backend session_quality); the random layer apart
  const judgedAll = (goal?.checked ?? 0) + (randomLayer?.judged ?? 0);
  const low = [...on.low_details].sort((a, b) => (a.goal_score ?? 1) + (a.tool_score ?? 1) - ((b.goal_score ?? 1) + (b.tool_score ?? 1)));

  return (
    <div data-testid="eval-online">
      <Stale q={q} />
      <section className="lk-focus sf-answer" data-hue={corrected == null ? 'off' : corrected || repeated ? 'soon' : 'good'}>
        <p className="sf-note">
          {t(`Your ${on.sessions_checked} sessions of the last ${on.window_days ?? 7} days`, `你过去 ${on.window_days ?? 7} 天的 ${on.sessions_checked} 个会话`)}
          {' · '}{on.last_run ? t(`scored ${when(on.last_run)}`, `${when(on.last_run)} 评分`) : t('not scored yet', '还没评过')}
          {next && <> · {t('next', '下次')} {when(next)}</>}
        </p>
        <h3 data-testid="online-hero">
          {corrected != null
            ? <>{o3!.weeks ? t(`In the last ${o3!.weeks} weeks you corrected the agent in `, `最近 ${o3!.weeks} 周，你纠正了 agent `) : t('You corrected the agent in ', '你纠正了 agent ')}{t(`${corrected} of ${o3!.checked}`, `${o3!.checked} 个里的 ${corrected} 个`)}{t(' sessions.', '会话。')}{repeated > 0 && <span data-testid="online-repeats">{t(` In the last ${on.window_days ?? 7} days, ${repeated} repeated an earlier mistake.`, `最近 ${on.window_days ?? 7} 天，有 ${repeated} 次是同一个错误又犯了。`)}</span>}</>
            : t(`${on.sessions_checked} sessions checked.`, `查了 ${on.sessions_checked} 个会话。`)}
        </h3>
        <p className="sf-body">
          {t('No expected answer: the agent’s real work, checked by code on every turn and by a judge on a sample. Only on your machine; nothing here blocks a release.',
            '没有标准答案：看 agent 的真实工作，每一轮由代码检查，再抽一部分给 judge 看。只在你的机器上；这里的结果都不拦上线。')}
        </p>
        <div className="lk-foot">
          <Examples check={o3}>
            <Act icon="refresh" onClick={() => run.mutate()} disabled={run.isPending} data-testid="online-run">{run.isPending ? t('Scoring…', '评分中…') : t('Score now', '现在评一次')}</Act>
          </Examples>
          {run.isError && <p className="sf-note ev-after" data-tone="error" role="alert">{errorDetail(run.error)}</p>}
        </div>
      </section>
      {on.sampler_error && <p className="sf-note ev-after" data-tone="error">{t('The last run could not read the sessions: ', '上次没能读到会话：')}{on.sampler_error}</p>}

      {on.checks?.O1_LANGUAGE && (
        <Part icon="code" hue={0} title={t('Checked on every turn', '每一轮都查')} sub={t('by code', '代码检查')}>
          <Meter id="O1_LANGUAGE" check={on.checks.O1_LANGUAGE} />
        </Part>
      )}

      <Part icon="gavel" hue={2} title={t(`A judge read ${judgedAll} sessions`, `judge 看了 ${judgedAll} 个会话`)}
            sub={randomLayer?.sampled
              ? t(`corrected and long ones, which skew low, plus ${randomLayer.sampled} drawn at random`, `被纠正的和特别长的（所以偏低），另加 ${randomLayer.sampled} 个随机抽的`)
              : t('corrected and long ones first, so it skews low', '先挑被纠正的和特别长的，所以偏低')}>
        <div className="lk-card sf-pad ev-said-by">
          {on.judge_error ? <p className="sf-note" data-tone="error">{t('The judge failed on every sampled session: ', 'judge 在所有抽查会话上都失败了：')}{on.judge_error}</p>
            : !judgedAll ? <p className="sf-body" data-testid="online-judge-empty">{on.judge_failed ? t('The judge failed; nothing was scored.', 'judge 失败了，没有打出分。') : t('Nothing to score this time.', '这次没有可评的会话。')}</p>
              : !!goal?.checked && <p className="sf-body" data-testid="online-judge">
                {!!randomLayer?.judged && t('Corrected and long ones: ', '被纠正的和特别长的：')}
                <b>{t(`${ok(goal)} of ${goal.checked}`, `${goal.checked} 个里 ${ok(goal)} 个`)}</b>{t(' delivered what was asked', '交付了要的东西')}
                {tool?.checked ? <> · <b>{t(`${ok(tool)} of ${tool.checked}`, `${tool.checked} 个里 ${ok(tool)} 个`)}</b>{t(' used sensible tools.', '工具用得合理。')}</> : '.'}
              </p>}
          {!!randomLayer?.judged && (
            <p className="sf-body" data-testid="online-random-layer">
              {t(`Of the ${randomLayer.judged} drawn at random, it scored ${randomLayer.low} low.`, `随机抽的 ${randomLayer.judged} 个里，打了低分的 ${randomLayer.low} 个。`)}
            </p>
          )}
          {cal?.calibrated === false && !!judgedAll && (
            <p className="sf-note" data-tone="soon" data-testid="online-not-calibrated">
              {t(`Not calibrated: these scores are not checked against your labels yet (${(cal.low?.labels ?? 0) + (cal.normal?.labels ?? 0)} of ${cal.min_labels ?? 20}, on low and on normal scores).`,
                `未校准：这些分还没和你的标注对过（${(cal.low?.labels ?? 0) + (cal.normal?.labels ?? 0)} / ${cal.min_labels ?? 20} 条，低分和正常分都要有）。`)}
            </p>
          )}
          {!on.judge_error && !!on.judge_failed && !!goal?.checked && (
            <p className="sf-note" data-tone="soon" data-testid="online-judge-partial">
              {t(`The judge failed on ${on.judge_failed} of ${on.judge_sampled ?? '?'} sampled sessions; they are not counted.`,
                `judge 在 ${on.judge_sampled ?? '?'} 个抽查会话里有 ${on.judge_failed} 个失败，没算进去。`)}
            </p>
          )}
        </div>
      </Part>

      <Part id="low" icon="trending_down" hue="soon" title={t('It scored low', '打了低分的')} count={low.length} testId="online-low"
            sub={low.length ? t('open one to see where it went wrong', '点开看哪里没做好') : t('None this week.', '本周没有。')}>
        {low.length > 0 && !cal?.accepting && (
          <p className="sf-note ev-before" data-testid="calibration-closed">
            {t('Agree / disagree opens with the next run: ', '同意 / 不同意从下一次运行开始：')}
            {cal?.reason === 'scored by an older judge prompt' ? t('this batch was scored by an older judge prompt.', '这一批来自旧版 judge prompt。')
              : cal?.reason ? t('this batch was scored before labels were recorded.', '这一批在记录校准之前打的分。') : t('no state yet.', '还没有数据。')}
          </p>
        )}
        <Judged list={low} cal={cal} judged="low" lang={lang} />
      </Part>

      {normal.length > 0 && (
        <Part id="normal" icon="shuffle" hue={5} title={t('Drawn at random, scored normal', '随机抽的、打了正常分的')} count={normal.length} testId="online-normal"
              sub={t('did it miss a problem? your answer measures what it misses', '它漏掉问题了吗？你的回答用来量它漏判了多少')}>
          <Judged list={normal} cal={cal} judged="normal" lang={lang} />
        </Part>
      )}
    </div>
  );
}

/** A check's example sessions, opened under its buttons; one that is known opens its chat. */
function Examples({ check, children }: { check?: OnlineCheck; children?: ReactNode }) {
  const { t } = useLang();
  const { openSession } = useEvalActions();
  const [open, setOpen] = useState(false);
  const some = check?.examples ?? [];
  if (!some.length && !children) return null;
  return (
    <>
      <div className="lk-acts">{children}
        {some.length > 0 && <Go down aria-expanded={open} onClick={() => setOpen((o) => !o)}>{open ? t('Hide examples', '收起例子') : t(some.length === 1 ? '1 example' : `${some.length} examples`, `${some.length} 个例子`)}</Go>}
      </div>
      {open && (
        <div className="ev-list ev-after">
          {some.map((e, i) => {
            const said = <span className="lk-say"><span className="lk-cut2">{e.title || e.session_id}</span>{e.reason && <small>{e.reason}</small>}</span>;
            return e.session_id
              ? <button key={i} type="button" className="lk-row text-left" onClick={() => openSession(e.session_id!)}>{said}<Chevron /></button>
              : <div key={i} className="lk-row">{said}</div>;
          })}
        </div>
      )}
    </>
  );
}

function Meter({ id, check }: { id: string; check: OnlineCheck }) {
  const { lang, t } = useLang();
  const share = check.rate != null && check.checked ? 1 - check.rate : null;
  const ok = check.checked != null && check.failed != null ? check.checked - check.failed : null;
  return (
    <div className="lk-card sf-pad" data-testid={`online-${id}`}>
      <div className="ev-meter">
        <span className="sf-body">{onlineLabel[id]?.[lang] ?? id}</span>
        {share != null ? <b>{pct(share)}</b> : <span className="sf-note">{t('nothing to score', '没有可评的')}</span>}
      </div>
      {share != null && <div className="ev-bar" data-hue={share < MARK ? 'soon' : 'good'}><i style={{ width: `${Math.round(share * 100)}%` }} /></div>}
      {ok != null && !!check.checked && <p className="sf-note">{t(`${ok} of ${check.checked} turns`, `${check.checked} 轮里 ${ok} 轮`)}</p>}
      <Examples check={check} />
    </div>
  );
}

/** The first few of a list, and the rest on demand. */
function Judged({ list, cal, judged, lang }: { list: OnlineLow[]; cal: OnlineScoring['calibration']; judged: 'low' | 'normal'; lang: Lang }) {
  const { t } = useLang();
  const [all, setAll] = useState(false);
  if (!list.length) return null;
  return (
    <div className="lk-card">
      <div className="lk-rows">
        {(all ? list : list.slice(0, SHOWN)).map((l) => <JudgedRow key={l.session_id ?? l.title} l={l} judged={judged} accepting={!!cal?.accepting} label={cal?.labels?.[l.session_id ?? '']} lang={lang} />)}
      </div>
      {list.length > SHOWN && <div className="ev-more"><Go down aria-expanded={all} onClick={() => setAll((v) => !v)}>{all ? t('Show fewer', '收起') : t(`${list.length - SHOWN} more`, `还有 ${list.length - SHOWN} 个`)}</Go></div>}
    </div>
  );
}

const firstSentence = (s?: string) => (s ?? '').match(/^(.+?[.。!！?？])(\s|$)/s)?.[1] ?? (s ?? '');

/** A judged session: a low score (agree: there was a problem) or, drawn at random, a
 *  normal one (agree: there was none; disagree: the judge missed a problem). */
function JudgedRow({ l, accepting, label, lang, judged }: { l: OnlineLow; accepting: boolean; label?: 'agree' | 'disagree'; lang: Lang; judged: 'low' | 'normal' }) {
  const { t } = useLang();
  const { askSwarm, openSession } = useEvalActions();
  const calibrate = useCalibrate();
  const [open, setOpen] = useState(false);
  const sid = l.session_id ?? '';
  const openIt = t('Open session', '打开会话');
  return (
    <div className="ev-judged" data-testid={judged === 'low' ? 'low-session' : 'normal-session'}>
      <Open open={open} onToggle={() => setOpen((o) => !o)} row={(
        <span className="lk-say">
          <span className="lk-cut2">{l.title || sid}</span>
          <small className="ev-scores">{t('delivered', '交付')} {l.goal_score ?? '—'} · {t('tools', '工具')} {l.tool_score ?? '—'}</small>
          <small className={open ? undefined : 'lk-cut'}>{open ? l.reason : firstSentence(l.reason)}</small>
        </span>
      )}>
        {!accepting && label && (
          <p className="sf-note ev-before" data-testid="calibrate-label">
            {label === 'agree' ? t('You agreed with the judge.', '你同意了 judge。') : t('You disagreed with the judge.', '你不同意 judge。')}
          </p>
        )}
        <div className="lk-acts">
          {accepting && !!sid && (['agree', 'disagree'] as const).map((h) => (
            <Act key={h} icon={h === 'agree' ? 'thumb_up' : 'thumb_down'} data-hue={h === 'agree' ? 'good' : 'soon'} aria-pressed={label === h} disabled={calibrate.isPending} data-testid={judged === 'low' ? `calibrate-${h}` : `calibrate-normal-${h}`}
                 onClick={() => calibrate.mutate({ session_id: sid, human: h })}>
              {judged === 'low'
                ? (h === 'agree' ? t('Agree with the judge', '同意 judge') : t('Disagree', '不同意'))
                : (h === 'agree' ? t('No problem', '没问题') : t('There was a problem', '其实有问题'))}
            </Act>
          ))}
          <Act icon="auto_awesome" onClick={() => askSwarm(lang === 'zh' ? `复盘会话 ${sid} 哪里没做好，值不值得写成一条 case` : `Review session ${sid}: where it went wrong, and whether it deserves a case.`)}>
            {t('Ask Swarm', '让 Swarm 复盘')}
          </Act>
        </div>
        {calibrate.isError && <p className="sf-note ev-after" data-tone="error" role="alert">{errorDetail(calibrate.error)}</p>}
      </Open>
      {sid && <Act small icon="forum" aria-label={`${openIt}: ${l.title || sid}`} title={openIt} onClick={() => openSession(sid)}><span className="ev-wide">{openIt}</span></Act>}
    </div>
  );
}
