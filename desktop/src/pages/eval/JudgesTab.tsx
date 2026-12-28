/**
 * Judges (the last part of Method) — where the L2 scores come from: the two judges as they run (model,
 * prompt, settings, what each sees and returns), how much of the release depends
 * on a judge, the methodology's requirements for a judge against what we do, and
 * how often the online judge agrees with the owner.
 */
import { Fact, Go, Tag } from '../../components/look';
import { Stale } from '../../components/settings/SurfaceFrame';
import { SurfaceTable } from '../../components/settings/SurfaceTable';
import { errorDetail, useJudgeModelSetting, useJudges, type JudgeInfo } from './api';
import { Fold, KV, Part, QueryNote, pct, useGo, useLang } from './ui';

export function JudgesTab() {
  const { t } = useLang();
  const go = useGo();
  const q = useJudges();
  const { query: settings, save } = useJudgeModelSetting();
  if (!q.data) return <QueryNote q={q} whole />;
  const J = q.data;
  const offline = J.judges.find((j) => j.id === 'offline_decision');
  const online = J.judges.find((j) => j.id === 'online_session');
  const models = Array.from(new Set([J.judge_model, ...(settings.data?.available_models ?? [])].filter(Boolean)));
  const agreement = online?.calibration?.agreement;
  const cal = online?.calibration;
  const calibrated = !!cal?.calibrated;
  const temps = Array.from(new Set(J.judges.map((j) => j.temperature))).join(' / ') || '—';
  const fixedTemp = J.judges.length > 0 && J.judges.every((j) => j.temperature === 0);
  const sameFamily = /claude/i.test(J.judge_model) && /claude/i.test(J.agent_model ?? '');

  const reqs: [string, string, 'ok' | 'gap' | 'no', string][] = [
    [t('Fixed scorer: model, prompt and temperature fixed', '固定评分器：模型、prompt、温度都固定'),
      t(`every judge fixes model and prompt; temperature ${temps}`, `每个 judge 都固定了模型和 prompt；temperature ${temps}`),
      fixedTemp ? 'ok' : 'gap', fixedTemp ? t('done', '做到') : t('temperature not 0', '温度不是 0')],
    [t('What code can check never goes to a judge', '能用代码判的绝不交给 judge'),
      t('offline cases check the trajectory first, the judge only after; online O1 and O3 are code checks', '离线考题先做轨迹检查，过了才调 judge；线上 O1、O3 全是代码检查'), 'ok', t('done', '做到')],
    [t('Uncalibrated scores stay in the watch tier', '未校准的分只进观测档，不做放行依据'),
      t('judged offline answers and the online sample are all watch', 'judge 判的离线回答和线上抽查都在观测档'), J.gating_judged === 0 ? 'ok' : 'gap', J.gating_judged === 0 ? t('done', '做到') : t('not yet', '没做到')],
    [t('Subjective items are not scored', '主观项默认不打分'), t('tone and style get no number', '语气风格不给数字'), 'ok', t('done', '做到')],
    [t('A judge error is not a score', 'judge 出错不算分'), t('a failed judge call counts as not measured, never pass or fail', 'judge 调用失败记为"没测成"，不当作通过或不通过'), 'ok', t('done', '做到')],
    [t('Judge and agent from different model families', 'judge 和被测 agent 用不同的模型家族'),
      `judge ${J.judge_model}, agent ${J.agent_model ?? '—'}`, sameFamily ? 'gap' : 'ok', sameFamily ? t('same family', '同一家族') : t('done', '做到')],
    [t('Agree with human labels before trusting it', '先和人工判定对齐再信它'),
      online?.calibration?.labels ? t(`${online.calibration.labels} labels, agreement ${pct(agreement)}`, `${online.calibration.labels} 条标注，一致率 ${pct(agreement)}`) : t('no human labels yet: the label buttons in Live sessions collect them, on low scores and on normal ones drawn at random', '还没有人工判定；真实会话里低分会话和随机抽的正常分会话上的标注按钮就是为这个准备的'),
      calibrated ? 'ok' : online?.calibration?.labels ? 'gap' : 'no',
      calibrated ? t('calibrated', '已校准') : online?.calibration?.labels ? t('not calibrated', '未校准') : t('no data', '没有数据')],
    [t('Reduce judge bias', '减少 judge 的偏差'), t('one judge, no swapped-order scoring, no panel of models; longer answers may score higher', '只有一个 judge，没有双向打分，也没有多模型评审团；偏长的回答可能被打高分'), 'no', t('not done', '没做')],
  ];
  const STATE = { ok: 'good', gap: 'soon', no: 'error' } as const;

  return (
    <section id="judges" tabIndex={-1} className="ev-judges" data-testid="eval-judges">
      <Stale q={q} />
      <Part icon="gavel" hue={2} title={t(`${J.judges.length} judges, both on ${J.judge_model}`, `${J.judges.length} 个 judge，都用 ${J.judge_model}`)} sub={t('Where the L2 scores come from', 'L2 的分数从这里来')}>
        <div className="lk-card sf-pad">
          <p className="sf-body">
            {t('A judge can be wrong too: with an outdated standard it scores a correct answer zero. So what a judge scores stays in the watch tier until it agrees with your own judgement; only then may it block a release.',
              'judge 自己也可能判错：判官用了过期的标准，agent 做对了也会被判零分。所以 judge 判的项目一律先在观测档，等和你的判断对齐了，才有资格拿去拦上线。')}
          </p>
          <div className="ev-pair ev-figures" data-testid="judge-ratio">
            <div><b>{J.gating_judged}/{J.gating_total}</b><span className="sf-note">{t('release-blocking criteria (red line + gate) that use a judge. The lower, the more solid the criteria.', '拦上线的判据（红线 + 门禁）里用 judge 的。这个比例越低，判据定义得越扎实。')}</span></div>
            <div><b>{J.cases_judged}/{J.cases_total}</b><span className="sf-note">{t('all cases that use a judge: the offline answers, in the watch tier.', '全部考题里用 judge 的：离线考题的回答判定，都在观测档。')}</span></div>
          </div>
          <dl className="ev-model">
            <Fact label={<label htmlFor="judge-model">{t('Judge model', 'judge 模型')}</label>}>
              <select id="judge-model" data-testid="judge-model" className="sf-field" value={settings.data?.eval_judge_model ?? J.judge_model} disabled={save.isPending} onChange={(e) => save.mutate(e.target.value)}>
                {models.map((m) => <option key={m} value={m}>{m}</option>)}
              </select>
              <span className="sf-note">{t('takes effect on the next run; scores before and after a change are not comparable', '下次运行开始生效；换前换后的分数不能直接比')}</span>
            </Fact>
          </dl>
          {save.isError && <p className="sf-note" data-tone="error" role="alert">{errorDetail(save.error)}</p>}
        </div>
      </Part>

      {offline && <JudgeCard j={offline} model={J.judge_model} title={t('Offline decision judge', '离线判决 judge')} where={t('step two of an offline case', '离线考题的第二步')} rows={[
        [t('Judges', '判什么'), t('whether the agent’s final answer in the sample workspace meets the case’s rubric', 'agent 在样例工作区里的最终回答，是否满足这道题的判定标准')],
        [t('Sees', '拿到什么'), t('the rubric and the final answer (first 12000 characters); no tool record, no rule files', '判定标准 + agent 的最终回答（前 12000 字）；不给工具记录，不给规则文件')],
        [t('Returns', '给出什么'), t('its reasoning against each condition of the rubric, pass / fail, a confidence, one line on what the answer actually did', '逐条对照判定标准的分析 + 通过 / 不通过 + 置信度 + 一句话说明回答实际做了什么')],
        [t('Called', '什么时候调'), t('only after the trajectory check passes', '只在轨迹检查通过之后；轨迹没过直接判不通过')],
        [t('Used by', '用在'), (offline.case_ids ?? []).join(', ') || '—'],
      ]} />}
      {online && <JudgeCard j={online} model={J.judge_model} title={t('Online session judge', '线上会话 judge')} where={t('the online sample', '线上评分的抽查')} rows={[
        [t('Judges', '判什么'), t('one exchange of a real session: delivered (goal) and sensible tools (tool), 0–1 each', '一个真实会话里的一问一答：交付了没有（goal）、工具选得对不对（tool），各 0–1 分')],
        [t('Sees', '拿到什么'), t('your question, that turn’s final answer and the tools it called; no expected answer', '你的问题 + 这一轮的最终回答 + 这一轮调用的工具名；没有标准答案')],
        [t('Returns', '给出什么'), t(`two scores, the dimension of the main weakness, a reason in your language; below ${online.low_threshold ?? 0.6} counts as done badly`, `两个分数 + 主要问题归到哪一维 + 一句用你的语言写的理由；低于 ${online.low_threshold ?? 0.6} 记为没做好`)],
        [t('Called', '什么时候调'), t(`at each online scoring run, on up to ${online.sample_cap ?? 10} sessions, corrected or unusually long ones first`, `每次线上评分时，最多 ${online.sample_cap ?? 10} 个会话，优先你纠正过的或特别长的`)],
        [t('Prompt version', 'prompt 版本'), online.prompt_sha ?? '—'],
      ]} />}

      <Part icon="rule" hue={1} title={t('Against the methodology’s requirements for a judge', '对照方法论对 judge 的要求')}
            right={<Go onClick={() => go('method', 'g-judge')}>{t('Why these?', '为什么要这些？')}</Go>}>
        <SurfaceTable label={t('Against the methodology’s requirements for a judge', '对照方法论对 judge 的要求')} testid="judge-requirements" className="sf-ends" layout="text"
                      head={[t('Requirement', '要求'), t('Now', '现在'), t('State', '状态')]}
                      rows={reqs.map(([a, b, s, label]) => ({ id: a, cells: [a, b, <Tag hue={STATE[s]}>{label}</Tag>] }))} />
      </Part>

      <Part icon="balance" hue={calibrated ? 'good' : 'soon'} title={t('Calibration · how often the judge agrees with you', '校准 · judge 和你的一致率')}>
        <div className="lk-card sf-pad">
          {cal?.labels ? (
            <div data-testid="judge-agreement">
              <div className="ev-pair ev-figures">
                <div data-testid="judge-rate-low"><b>{cal.low?.rate != null ? pct(cal.low.rate) : '—'}</b>
                  <span className="sf-note">{t(`of the ${cal.low?.labels ?? 0} low scores you labelled had a problem`, `你标过的 ${cal.low?.labels ?? 0} 个低分里确实有问题的比例`)}</span></div>
                <div data-testid="judge-rate-normal"><b>{cal.normal?.rate != null ? pct(cal.normal.rate) : '—'}</b>
                  <span className="sf-note">{t(`of the ${cal.normal?.labels ?? 0} random normal scores you labelled had a problem it missed`, `你标过的 ${cal.normal?.labels ?? 0} 个随机正常分里它漏掉问题的比例`)}</span></div>
              </div>
              <p className="sf-note ev-after" data-tone={calibrated ? undefined : 'soon'} data-testid="judge-calibrated">
                {calibrated
                  ? t('Calibrated for this prompt version.', '当前 prompt 版本已校准。')
                  : t(`Not calibrated: it needs ${cal.min_labels ?? 20} labels for this prompt version, on low and on normal scores (${cal.labels} so far).`,
                    `未校准：当前 prompt 版本要 ${cal.min_labels ?? 20} 条标注，低分和正常分都要有（现在 ${cal.labels} 条）。`)}
              </p>
            </div>
          ) : (
            <div className="ev-inline">
              <span className="sf-body">{t('No data yet. Label the low-scored sessions and the normal ones drawn at random in Live sessions; both rates appear here. A judge whose rates hold up may move its items from watch to gate.',
                '还没有数据。你在真实会话里给低分会话和随机抽的正常分会话打标注，这里显示两个比例。比例达标的 judge，判的项目才能从观测升门禁。')}</span>
              <Go onClick={() => go('online', 'low')}>{t('Go label', '去标注')}</Go>
            </div>
          )}
        </div>
      </Part>
    </section>
  );
}

function JudgeCard({ j, model, title, where, rows }: { j: JudgeInfo; model: string; title: string; where: string; rows: [string, string][] }) {
  const { t } = useLang();
  return (
    <Part icon="description" hue={5} title={title} sub={where} testId={`judge-${j.id}`}>
      <div className="lk-card sf-pad ev-judge">
        <KV rows={[...rows, [t('Settings', '设置'), `${model} · temperature ${j.temperature} · ${t('max output', '最多输出')} ${j.max_tokens} tokens`]]} />
        <Fold title={t('The full prompt and answer format (every call uses these; changing them changes the scoring)', '看完整 prompt 和回答格式（每次调用都用这一份，改它就是改评分标准）')}>
          <pre className="ev-pre">{j.system}{'\n\n'}{j.prompt}</pre>
          {j.schema && <>
            <p className="sf-note ev-acts">{t('Answer format: the judge must answer with an object of this shape (enforced by the API, not asked in the prompt)', '回答格式：judge 必须按这个结构回答（由 API 强制，不是在 prompt 里要求）')}</p>
            <pre data-testid={`judge-schema-${j.id}`} className="ev-pre">{JSON.stringify(j.schema, null, 2)}</pre>
          </>}
        </Fold>
      </div>
    </Part>
  );
}
