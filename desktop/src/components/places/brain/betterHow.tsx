/**
 * betterHow — how what happens becomes something Swarm knows, the last of
 * BetterView's tiles. Written from the running code: the sources only hand things in; one worker
 * decides each unit in five steps (basic checks, the place, what it rests on, compare, write:
 * backend core/ingestion/pipeline_v2.run_unit_v2); the agent that was there decides the
 * meaning, code only checks facts (docs/design/2026-10-30-cdf-agent-decides.md).
 *
 * The drawing carries the last 7 days' numbers (the ones of "what was learned"). Below it: the
 * kinds that are kept, where each goes, four rules. In both languages here, not in the locale
 * files: the text belongs next to the figure.
 *
 * @exports BetterHow
 */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { LandedOverview } from '../../../services/ingestion';
import { fmt, placeTotals } from '../../layout/cdfText';
import { overlayQuery } from '../../layout/overlayQueries';

type Say = (en: string, zh: string) => string;

function useSay(): Say {
  const { i18n } = useTranslation();
  const zh = (i18n?.language ?? 'en').toLowerCase().startsWith('zh');
  return (en, zh_) => (zh ? zh_ : en);
}

const CARD = 'var(--color-bg)';
const LINE = 'var(--color-border)';
const TEXT = 'var(--color-text)';
const MUTED = 'var(--color-text-muted)';
const DIM = 'var(--color-text-dim)';
const KEPT = 'var(--color-status-success)';
const MOVE = 'var(--color-zone-cognitive)';

const SOURCES = ['S1', 'S7', 'S2', 'S4', 'S3', 'S6'] as const;

function FlowDiagram({ data }: { data?: LandedOverview }) {
  const say = useSay();
  const n = (v: number | undefined) => (data && v != null ? fmt(v) : '');
  const srcName: Record<string, string> = {
    S1: say('You said it', '你说的'), S7: say('Look back after a chat', '会后复盘'), S2: say('During a chat', '会话中'),
    S4: say('Code changes', '代码变更'), S3: say('Pipeline runs', '流水线运行'), S6: say('Hives and feeds', 'Hive 和订阅源'),
  };
  // a source that sent nothing this week is left out once the numbers are known
  const sources = SOURCES.filter((s) => !data || (data.sources[s] ?? 0) > 0);
  const s = data?.steps;
  const steps: Array<[string, string, string]> = [
    [say('Basic checks', '基础检查'), data ? say(`dropped ${n(s?.basicDropped)}`, `丢掉 ${n(s?.basicDropped)}`) : say('facts only', '只看事实'), DIM],
    [say('Pick the place', '定位置'), data ? say(`no place ${n(s?.placeDropped)}`, `没地方放 ${n(s?.placeDropped)}`) : say('kind × who it is about', '类型 × 关于谁'), DIM],
    [say('What it rests on', '看依据'), data ? say(`moved to a brain ${n(s?.moved)}`, `改投到 Brain ${n(s?.moved)}`) : say('for every reply: your words or a measurement', '每次都带的：你的原话或实测'), MOVE],
    [say('Compare with what it knows', '和已有的比'), data ? say(`same ${n(s?.reinforced)} · known ${n(s?.known)}`, `相同 ${n(s?.reinforced)} · 已有 ${n(s?.known)}`) : say('new · adds to · same as', '新的 · 补充 · 相同'), DIM],
    [say('Write', '写入'), data ? say(`${n(s?.written)} entries`, `${n(s?.written)} 条`) : say('with its sources and links', '带上来源和关联'), KEPT],
  ];
  const totals = placeTotals(data);
  const tiers: Array<[string, string]> = [
    [say('In every reply', '每次回复都带'), say('judgments · corrections · rules · timeline', '判断 · 纠正 · 你的规则 · 时间线')],
    [say('Project brains', '项目 Brain'), say('product · building · lessons · decisions', '产品 · 构建 · 经验 · 决定')],
    [say('General Brain & Library', '通用 Brain 和资料库'), say('by subject · references', '按主题 · 参考资料')],
  ];
  const sy = (i: number) => 40 + i * Math.min(66, 330 / Math.max(1, sources.length));
  const ky = (i: number) => 40 + i * 80;
  const ty = (i: number) => 40 + i * 130;
  const lastSource = sources.length ? sy(sources.length - 1) + 50 : 90;
  return (
    <>
    {/* the same in words: what a screen reader reads, and what a narrow window shows */}
    <ol className="bv-how-words" data-testid="better-how-words" aria-label={say('From what happened to what Swarm knows', '从发生的事到 Swarm 知道的')}>
      <li><b>{say('Where it comes from', '从哪来')}</b> {sources.map((k) => `${srcName[k]} ${n(data?.sources[k])}`.trim()).join(' · ')}</li>
      {steps.map(([title, sub]) => <li key={title}><b>{title}</b> {sub}</li>)}
      {tiers.map(([title, sub], i) => <li key={title}><b>{title}</b> {totals ? `${fmt(totals[i])} · ` : ''}{sub}</li>)}
      <li><b>{say('The next chat starts with it', '下一个会话带着它开始')}</b></li>
    </ol>
    <div className="bv-how-drawn" aria-hidden>
    <svg viewBox="0 0 1180 470" width="100%" data-testid="better-how-diagram">
      <defs>
        <marker id="cdf-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M0,0 L10,5 L0,10 z" fill={DIM} />
        </marker>
        <marker id="cdf-arrow-kept" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M0,0 L10,5 L0,10 z" fill={KEPT} />
        </marker>
      </defs>
      {([[0, say('WHERE IT COMES FROM', '从哪来')], [430, say('ONE WORKER DECIDES EACH ITEM', '逐条判断')], [880, say('WHERE IT LANDS', '落到哪里')]] as const)
        .map(([x, label]) => <text key={x} x={x} y={18} fill={MUTED} fontSize={13} fontWeight={600} letterSpacing={1}>{label}</text>)}
      {sources.map((key, i) => (
        <g key={key}>
          <rect x={0} y={sy(i)} width={210} height={50} rx={10} fill={CARD} stroke={LINE} />
          <text x={14} y={sy(i) + 30} fill={TEXT} fontSize={14} fontWeight={600}>{srcName[key]}</text>
          <text x={202} y={sy(i) + 30} fill={MUTED} fontSize={14} textAnchor="end">{n(data?.sources[key])}</text>
          <path d={`M210,${sy(i) + 25} C260,${sy(i) + 25} 260,194 300,194`} fill="none" stroke={DIM} />
        </g>
      ))}
      <rect x={300} y={160} width={96} height={68} rx={34} fill={CARD} stroke={LINE} />
      <text x={348} y={data ? 190 : 199} fill={TEXT} fontSize={14} fontWeight={600} textAnchor="middle">{say('Queue', '待写入')}</text>
      {data && <text x={348} y={210} fill={MUTED} fontSize={13} textAnchor="middle">{fmt(data.total)}</text>}
      <path d="M396,194 L430,194" stroke={DIM} markerEnd="url(#cdf-arrow)" />
      {steps.map(([title, sub, tone], i) => (
        <g key={title}>
          <rect x={430} y={ky(i)} width={290} height={58} rx={10} fill={CARD} stroke={i === steps.length - 1 ? KEPT : LINE} />
          <text x={446} y={ky(i) + 25} fill={TEXT} fontSize={15} fontWeight={600}>{title}</text>
          <text x={446} y={ky(i) + 46} fill={tone} fontSize={13}>{sub}</text>
          {i < steps.length - 1 && <path d={`M575,${ky(i) + 58} L575,${ky(i + 1)}`} stroke={DIM} markerEnd="url(#cdf-arrow)" />}
        </g>
      ))}
      <path d={`M720,${ky(2) + 29} C800,${ky(2) + 29} 800,${ty(1) + 24} 880,${ty(1) + 24}`} fill="none" stroke={MOVE} strokeDasharray="4 4" markerEnd="url(#cdf-arrow)" />
      {tiers.map(([title, sub], i) => (
        <g key={title}>
          <rect x={880} y={ty(i)} width={300} height={104} rx={10} fill={CARD} stroke={LINE} />
          <text x={896} y={ty(i) + 28} fill={TEXT} fontSize={15} fontWeight={600}>{title}</text>
          <text x={896} y={ty(i) + 48} fill={MUTED} fontSize={13}>{sub}</text>
          {totals && <text x={896} y={ty(i) + 84} fill={KEPT} fontSize={24} fontWeight={600}>{fmt(totals[i])}</text>}
          <path d={`M720,${ky(4) + 29} C820,${ky(4) + 29} 820,${ty(i) + 60} 880,${ty(i) + 60}`} fill="none" stroke={KEPT} markerEnd="url(#cdf-arrow-kept)" />
        </g>
      ))}
      <path d={`M1030,${ty(2) + 104} L1030,452 L105,452 L105,${lastSource + 6}`} fill="none" stroke={KEPT} strokeDasharray="2 5" markerEnd="url(#cdf-arrow-kept)" />
      <text x={575} y={444} fill={TEXT} fontSize={13} fontWeight={600} textAnchor="middle">{say('The next chat starts with it', '下一个会话带着它开始')}</text>
    </svg>
    </div>
    </>
  );
}

export function BetterHow() {
  const say = useSay();
  const landed = useQuery(overlayQuery.learned('7d'));
  const kinds: Array<[string, string]> = [
    [say('Lesson', '经验'), say('Principles, corrections, decisions, practices, pitfalls. The only kind that compounds.', '原则、纠正、决定、做法、坑。唯一会复利的一类。')],
    [say('Event', '事件'), say('What happened and what it changed, summarised by month.', '发生了什么、改变了什么，按月汇总。')],
    [say('Reference', '参考'), say('A document or link worth keeping; recalled, never treated as judgment.', '值得留的文档和链接，能召回，不当判断。')],
  ];
  const places: Array<[string, string]> = [
    [say('About you', '关于你'), say('how you want it → Your rules · who you are → About you · your machine → Your tools', '你要怎么做 → 你的规则 · 你是谁 → 关于你的 · 你的环境 → 你的工具')],
    [say('About how Swarm works', '关于 Swarm 怎么做事'), say('a correction, or something it learned to do → Corrections', '纠正、学会的做法 → 纠正记录')],
    [say('True anywhere', '处处成立'), say('Judgments across chats', '跨会话的判断')],
    [say('About a project', '关于某个项目'), say('decision → PROJECT · product → PRODUCT · building → TECH · lessons → IMPROVEMENT', '决定 → PROJECT · 产品 → PRODUCT · 构建 → TECH · 经验 → IMPROVEMENT')],
    [say('No such project', '项目不存在'), say('the General Brain, by subject', '通用 Brain，按主题')],
    [say('An event · a reference', '事件 · 参考'), say('Timeline · Library', '时间线 · 资料库')],
  ];
  const rules = [
    say('Whoever was in the chat decides what it means; code only checks facts.', '在场的 Swarm 判断含义，代码只核对事实。'),
    say('What every reply carries takes only your words or a measurement; the rest goes to a Brain, never dropped.', '每次回复都带的只收你的原话或实测，其余改放到 Brain，不丢。'),
    say('The same thing again is one more confirmation; a replaced entry is archived before it leaves.', '相同的多记一次确认；被替换的先归档再移走。'),
    say('Something wrong? “This is not right” on the entry, or say “forget that” in a chat.', '哪条不对，就点它的「这条不对」，或在对话里说「忘掉这条」。'),
  ];
  const pairs = (rows: Array<[string, string]>) => <dl className="bv-pairs">{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
  return (
    <div className="bv-how bv-pad" data-testid="better-how">
      <FlowDiagram data={landed.data} />
      <h4 className="bv-label">{say('What it keeps', '它留下什么')}</h4>
      {pairs(kinds)}
      <h4 className="bv-label">{say('Who it is about decides where it goes', '关于谁，就放到哪')}</h4>
      {pairs(places)}
      <h4 className="bv-label">{say('A few rules', '几条规矩')}</h4>
      <ol className="bv-list">{rules.map((rule) => <li key={rule}>{rule}</li>)}</ol>
    </div>
  );
}
