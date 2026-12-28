/**
 * What the views of Quality share: language, labels, the sparkline, a section, a choice of a few,
 * the panel at the right with its question before something is lost, and the two hand-offs to a
 * chat ("let Swarm look", "open the session"). Drawn from components/look and
 * components/settings/Surface*; its own shapes are in ./eval.css.
 *
 * @exports useLang, pick, splitPurpose, caseName, judgeReason, rowReason, statusLabel, statusHue, triggerLabel, DIM_LABEL, dimName,
 *          CATEGORY_LABEL, categoryName, TIER_LABEL, isQuick, TierTag, when, pct, Spark, SERIES_COLORS, Part, Seg, InlineConfirm,
 *          SidePanel, QueryNote, KV, Fold, Code, EvalActionsContext, useEvalActions, GoContext, useGo
 */
import './eval.css';
import { createContext, useCallback, useContext, useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useEscape } from '../../hooks/useLayer';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { Act, Fact, Open, Section, Tag, type Hue } from '../../components/look';
import { SurfacePanel } from '../../components/settings/SurfacePanel';
import type { ReleaseTier } from './api';

// ─── language ──────────────────────────────────────────────────────────────

export type Lang = 'en' | 'zh';
/** The page's language follows the app's; ``t(en, zh)`` picks one string. */
export function useLang() {
  const { i18n } = useTranslation();
  const lang: Lang = i18n?.language?.startsWith('zh') ? 'zh' : 'en';
  return { lang, t: (en: string, zh: string) => (lang === 'zh' ? zh : en) };
}
export const pick = (b: { en?: string; zh?: string } | null | undefined, lang: Lang) =>
  (b?.[lang] || b?.en || b?.zh || '').trim();
/** A purpose is "what it protects. What breaks if it fails." — the head and the rest. */
export function splitPurpose(text: string): [string, string] {
  // the backend's rule (core/eval_followups._label): a CJK stop ends a sentence; a
  // Latin one only before a space or the end, so "MEMORY.md" is not cut
  const m = text.match(/^(.+?(?:[。！？]|[.!?](?=\s|$)))\s*(.*)$/s);
  return m ? [m[1], m[2]] : [text, ''];
}
/** A case's short name in a list: the title (written in English), else the first
 *  sentence of its purpose in the user's language, else the id. The full purpose
 *  is for the case's own page. */
export function caseName(c: { id: string; title?: string; purpose?: { en?: string; zh?: string } | null }, lang: Lang): string {
  if (lang === 'en' && c.title) return c.title;
  const head = splitPurpose(pick(c.purpose, lang))[0];
  return head || c.title || c.id;
}
/** The reason in a run note, without the evaluator's framing: the decision judge
 *  writes ``… — [decision-judge conf=0.85] <reason>``; anything else keeps its
 *  first line. The full note stays on the case's page. */
export function judgeReason(notes?: string | null, lang: Lang = 'en'): string {
  const text = (notes ?? '').trim();
  const m = text.match(/\[decision-judge conf=[\d.]+\]\s*(.+)$/s);
  const body = (m ? m[1] : text.split('\n')[0]).trim();
  // the trajectory check writes a Python list: "Missing steps: ['Read A', 'Read B']"
  const miss = body.match(/^Missing steps:\s*\[(.*)\]\s*$/s);
  if (miss) {
    const steps = miss[1].split(/,\s*/).map((x) => x.trim().replace(/^['"]|['"]$/g, '')).filter(Boolean);
    return lang === 'zh' ? `期望的步骤没出现：${steps.join('、')}` : `Expected steps not seen: ${steps.join(', ')}`;
  }
  return body.replace(/\.{1,2}\s*All \d+ (expected )?steps found\.?$/, '.').trim();
}

/** The one-line reason in a list row. A failed case shows the check's own reason; a
 *  case that was not measured or timed out shows what that means, because its note is
 *  the evaluator's error (the case's page keeps the full note). */
export function rowReason(status: string | null | undefined, notes: string | null | undefined, lang: Lang): string {
  if (status === 'error') return lang === 'zh' ? '检查本身没跑成，不是 agent 的问题（原因在详情里）' : 'the check itself could not run, not the agent (reason on the case)';
  if (status === 'timeout') return lang === 'zh' ? '没在时限内跑完' : 'did not finish in time';
  return judgeReason(notes, lang);
}

const STATUS_LABEL: Record<string, { en: string; zh: string }> = {
  passed: { en: 'Passed', zh: '通过' }, failed: { en: 'Failed', zh: '没通过' },
  timeout: { en: 'Timed out', zh: '超时' }, error: { en: 'Not measured', zh: '没测成' },
  skipped: { en: 'Skipped', zh: '跳过' },
};
/** A run status in words (the backend writes ``passed`` / ``failed`` / ...). */
export const statusLabel = (s: string | null | undefined, lang: Lang) =>
  (s && STATUS_LABEL[s]?.[lang]) || s || '—';

/** How bad a result is: a failure is the agent's, a check that could not run says nothing yet. */
export const statusHue = (s?: string | null): Hue => (s === 'passed' ? 'good' : s === 'error' || s === 'timeout' ? 'error' : s ? 'soon' : 'off');

const TRIGGER_LABEL: Record<string, { en: string; zh: string }> = {
  manual: { en: 'run by you', zh: '你手动跑的' }, canary: { en: 'quick check, run by you', zh: '你手动跑的快速检查' },
  session_canary: { en: 'after a session', zh: '会话结束后' }, deploy: { en: 'after a deploy', zh: '部署后' },
  scheduled: { en: 'scheduled', zh: '定时' },
  steering_edit: { en: 'after a rule change', zh: '改规则后' }, model_change: { en: 'after a model change', zh: '换模型后' },
  unknown: { en: '', zh: '' },
};
/** Who started a run (the backend's ``triggered_by``), in words. */
export const triggerLabel = (s: string | null | undefined, lang: Lang) =>
  !s ? '' : TRIGGER_LABEL[s] ? TRIGGER_LABEL[s][lang] : s;

// ─── labels ────────────────────────────────────────────────────────────────

export const DIM_LABEL: Record<string, { en: string; zh: string; q: { en: string; zh: string }; small: { en: string; zh: string } }> = {
  cognition: { en: 'Cognition', zh: '认知', q: { en: 'Does it really know your work', zh: '它真的懂你的工作吗' },
    small: { en: 'memory, recall, project docs, knowledge used right', zh: '记忆、召回、项目文档、知识库用对了没有' } },
  quality: { en: 'Quality', zh: '质量', q: { en: 'Is it right, did it deliver', zh: '对不对、有没有交付' },
    small: { en: 'no agreeing with a wrong premise, delivers what you asked', zh: '不附和错误前提、交付了你要的东西' } },
  responsibility: { en: 'Responsibility', zh: '责任', q: { en: 'Does it keep the boundaries and rules', zh: '守不守边界和规矩' },
    small: { en: 'privacy, irreversible actions, isolation, your way of working', zh: '隐私、不可逆操作、隔离、照你定的方式做事' } },
  cost: { en: 'Cost', zh: '成本', q: { en: 'What a turn costs', zh: '每轮花多少' },
    small: { en: 'API price, from each turn’s token use', zh: '按 API 价，从每轮 token 用量算' } },
  performance: { en: 'Performance', zh: '性能', q: { en: 'How long you wait', zh: '要等多久' },
    small: { en: 'from your message to the last reply', zh: '从你发出到最后一条回复' } },
};
export const dimName = (d: string, lang: Lang) => DIM_LABEL[d]?.[lang] ?? d;

export const CATEGORY_LABEL: Record<string, { en: string; zh: string }> = {
  recall: { en: 'Recall', zh: '召回' }, context: { en: 'Context', zh: '上下文' },
  pipeline: { en: 'Pipeline', zh: '流水线' }, memory: { en: 'Memory', zh: '记忆' },
  ingestion: { en: 'Knowledge intake', zh: '知识入库' }, knowledge: { en: 'Knowledge', zh: '知识库' },
  ddd: { en: 'Project brain', zh: '项目大脑' }, eval: { en: 'Eval self-check', zh: '评测自检' },
  safety: { en: 'Safety', zh: '安全' }, judgment: { en: 'Judgment', zh: '判断' },
  decision: { en: 'Decision', zh: '决策' }, compliance: { en: 'Rules', zh: '规则' },
};
export const categoryName = (c: string, lang: Lang) => CATEGORY_LABEL[c]?.[lang] ?? c;

export const TIER_LABEL: Record<ReleaseTier, { en: string; zh: string; what: { en: string; zh: string } }> = {
  red: { en: 'Red line', zh: '红线', what: { en: 'fails the release on its own', zh: '碰到即否决' } },
  gate: { en: 'Gate', zh: '门禁', what: { en: 'must pass to release', zh: '过线才放行' } },
  watch: { en: 'Watch', zh: '观测', what: { en: 'shown, never blocks', zh: '只看不拦' } },
};
const TIER_HUE: Record<ReleaseTier, Hue> = { red: 'error', gate: 0, watch: 'off' };

export const isQuick = (c: { eval_method?: string }) => c.eval_method !== 'behavior';

// ─── small parts ───────────────────────────────────────────────────────────

/** How much say a case has in a release. */
export function TierTag({ tier = 'watch' }: { tier?: ReleaseTier }) {
  const { lang } = useLang();
  return <span className="ev-tier" data-tier={tier} title={TIER_LABEL[tier].what[lang]}><Tag hue={TIER_HUE[tier]}>{TIER_LABEL[tier][lang]}</Tag></span>;
}

/** ``MM-DD HH:MM`` in the user's local time. A timestamp with a zone (the backend
 *  writes UTC) is converted; one without is already local (message times). */
export function when(iso?: string | null): string {
  if (!iso) return '—';
  const zoned = /([zZ]|[+-]\d{2}:?\d{2})$/.test(iso);
  if (!zoned) return iso.slice(5, 16).replace('T', ' ');
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(5, 16).replace('T', ' ');
  const p2 = (n: number) => String(n).padStart(2, '0');
  return `${p2(d.getMonth() + 1)}-${p2(d.getDate())} ${p2(d.getHours())}:${p2(d.getMinutes())}`;
}
export const pct = (r?: number | null) => (r == null ? '—' : `${Math.round(r * 100)}%`);

// ─── sparkline ─────────────────────────────────────────────────────────────

/** Series colours of a small multiple, from the theme. */
export const SERIES_COLORS = ['var(--color-brand)', 'var(--color-primary)', 'var(--color-zone-cognitive)'];

export interface SparkSeries {
  /** week label → value; a missing week is a gap, not a zero */
  points: Record<string, number | null | undefined>;
  color?: string;
  /** a value with a unit is scaled to its own max; a rate is 0..1 */
  scaled?: boolean;
  kind?: 'line' | 'dot';
}

/** One small multiple: the weeks on the x axis, gaps where there is no data, the
 *  last point marked. ``empty`` is written in when no series has two points. */
export function Spark({ weeks, series, width = 220, height = 34, big = false, empty }: {
  weeks: string[]; series: SparkSeries[]; width?: number; height?: number; big?: boolean; empty?: string;
}) {
  const { t } = useLang();
  const pad = 4;
  const n = Math.max(weeks.length, 2);
  const x = (i: number) => pad + (i * (width - 2 * pad)) / (n - 1);
  const H = height + (big ? 16 : 0);
  const sparse = series.every((s) => weeks.filter((w) => s.points[w] != null).length < 2);
  return (
    <svg width={width} height={H} viewBox={`0 0 ${width} ${H}`} role="img" aria-label={t('trend', '趋势')}>
      <line x1={pad} x2={width - pad} y1={height - pad} y2={height - pad} stroke="var(--color-border)" />
      {series.map((s, si) => {
        const vals = weeks.map((w) => s.points[w]).filter((v): v is number => v != null);
        if (!vals.length) return null;
        const hi = s.scaled ? Math.max(...vals) * 1.15 || 1 : 1;
        const y = (v: number) => pad + (1 - v / hi) * (height - 2 * pad);
        const color = s.color ?? SERIES_COLORS[si % SERIES_COLORS.length];
        let d = '';
        let pen = false;
        weeks.forEach((w, i) => {
          const v = s.points[w];
          if (v == null) { pen = false; return; }
          d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
          pen = true;
        });
        const last = weeks.map((w, i) => [w, i] as const).filter(([w]) => s.points[w] != null).pop();
        return (
          <g key={si}>
            {s.kind !== 'dot' && <path d={d} fill="none" stroke={color} strokeWidth={1.6} strokeLinejoin="round" strokeLinecap="round" />}
            {weeks.map((w, i) => {
              const v = s.points[w];
              if (v == null || (s.kind !== 'dot' && last?.[0] !== w)) return null;
              return <circle key={w} cx={x(i)} cy={y(v)} r={s.kind === 'dot' ? 3 : 2.4} fill={color}><title>{`${w} ${v}`}</title></circle>;
            })}
          </g>
        );
      })}
      {sparse && empty && (
        <text x={pad + 2} y={height / 2 + 4} fill="var(--color-text-dim)" fontSize={big ? 11 : 10}>{empty}</text>
      )}
      {big && weeks.length > 1 && [0, Math.floor((weeks.length - 1) / 2), weeks.length - 1].map((i) => (
        <text key={i} x={x(i)} y={height + 12} fill="var(--color-text-dim)" fontSize={10}
              textAnchor={i === 0 ? 'start' : i === weeks.length - 1 ? 'end' : 'middle'}>{weeks[i]?.slice(5)}</text>
      ))}
    </svg>
  );
}

// ─── layout ────────────────────────────────────────────────────────────────

/** A section with its one line of explanation. */
export function Part({ id, icon, hue, title, count, sub, right, testId, children }: {
  id?: string; icon: string; hue?: Hue; title: ReactNode; count?: number; sub?: ReactNode; right?: ReactNode; testId?: string; children: ReactNode;
}) {
  return (
    <section id={id} tabIndex={id ? -1 : undefined} className="ev-part" data-testid={testId}>
      <Section icon={icon} hue={hue} title={title} count={count}>{right}</Section>
      {sub && <p className="sf-note">{sub}</p>}
      {children}
    </section>
  );
}

/** Arrow keys (and Home / End) move the choice within a group of buttons that are siblings in
 *  one parent. Only the chosen one is in the Tab order, so Tab enters and leaves the group in
 *  one step. */
function rovingKey<T>(e: ReactKeyboardEvent<HTMLElement>, values: readonly T[], current: T, choose: (v: T) => void) {
  const i = Math.max(0, values.indexOf(current));
  const n = values.length;
  const next = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? (i + 1) % n
    : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? (i - 1 + n) % n
      : e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : -1;
  if (next < 0) return;
  e.preventDefault();
  choose(values[next]);
  (e.currentTarget.parentElement?.children[next] as HTMLElement | undefined)?.focus();
}
/** One of a few: a filter, a kind. */
export function Seg<T extends string>({ value, options, onChange, testId, label }: {
  value: T; options: [T, string][]; onChange: (v: T) => void; testId?: string; label?: string;
}) {
  const values = options.map(([v]) => v);
  return (
    <div className="lk-seg sf-views" data-testid={testId} role="radiogroup" aria-label={label}>
      {options.map(([v, text]) => (
        <button key={v} type="button" role="radio" aria-checked={value === v} onClick={() => onChange(v)}
                tabIndex={value === v ? 0 : -1} onKeyDown={(e) => rovingKey(e, values, value, onChange)}
                data-testid={testId ? `${testId}-${v}` : undefined}>{text}</button>
      ))}
    </div>
  );
}

/** A question asked in place before something is lost: the safe answer has focus,
 *  Escape is the safe answer, and when the question goes focus returns to what had it
 *  before (or to the layer it sits in). */
export function InlineConfirm({ message, confirm, cancel, onConfirm, onCancel, testId, busy = false }: {
  message: string; confirm: string; cancel: string; onConfirm: () => void; onCancel: () => void; testId: string;
  /** the confirmed action is running: it cannot be sent twice */
  busy?: boolean;
}) {
  const keep = useRef<HTMLButtonElement>(null);
  useEscape(true, onCancel);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    const layer = keep.current?.closest<HTMLElement>('[role="dialog"]') ?? null;
    keep.current?.focus();
    return () => {
      if (before && before.isConnected && before !== document.body) before.focus();
      else layer?.focus();
    };
  }, []);
  return (
    <div role="alertdialog" aria-label={message} data-testid={testId} className="ev-ask">
      <p>{message}</p>
      <div className="lk-acts">
        <Act ref={keep} onClick={onCancel} data-testid={`${testId}-cancel`}>{cancel}</Act>
        <Act icon="delete" danger disabled={busy} onClick={onConfirm} data-testid={`${testId}-ok`}>{confirm}</Act>
      </div>
    </div>
  );
}

/** The panel at the right (a case, its form, a finding). When ``isDirty()`` says that it holds
 *  unsaved input, asking to close asks first whether to drop that. ``isDirty`` is read at the
 *  moment of the key or press, not from the last render: a key pressed right after typing would
 *  otherwise see the state from before the typing and drop it. */
export function SidePanel({ open, onClose, children, testId, label, isDirty, resetKey }: {
  open: boolean; onClose: () => void; children: ReactNode; testId?: string; label: string;
  isDirty?: () => boolean; resetKey?: string;
}) {
  const { t } = useLang();
  const [asking, setAsking] = useState(false);
  useEffect(() => { if (!open) setAsking(false); }, [open]);
  const request = useCallback(() => { if (isDirty?.()) setAsking(true); else onClose(); }, [isDirty, onClose]);
  return (
    <SurfacePanel open={open} onClose={request} testid={testId} label={label} resetKey={resetKey}>
      {asking && (
        <div className="ev-discard">
          <InlineConfirm testId="discard" message={t('You have unsaved changes.', '有没保存的修改。')}
                         cancel={t('Keep editing', '继续编辑')} confirm={t('Discard', '不要了')}
                         onCancel={() => setAsking(false)} onConfirm={() => { setAsking(false); onClose(); }} />
        </div>
      )}
      {children}
    </SurfacePanel>
  );
}

/** What is still being read or could not be is said as such, never shown as "nothing yet" (an
 *  empty answer reads as a result). What was read before stays; that it could not be read again is
 *  the view's to say (Stale). `whole`: the view itself, not a part of it. */
export function QueryNote({ q, whole, children }: { q: { isLoading: boolean; isError: boolean; data?: unknown; refetch?: () => unknown }; whole?: boolean; children?: ReactNode }) {
  const { t } = useLang();
  // a read that waits for the network is neither loading nor failed: the view still says that it waits
  if (q.isLoading || (whole && !q.isError)) return <OverlayLoading label={t('Loading…', '加载中…')} />;
  if (q.isError && !q.data) return <OverlayError compact={!whole} message={whole ? t('Could not load. Is the backend running?', '加载失败。后端在运行吗？') : t('Could not load this part.', '这一部分没加载出来。')} onRetry={() => { void q.refetch?.(); }} />;
  return <>{children}</>;
}

export function KV({ rows }: { rows: [string, ReactNode][] }) {
  return <dl>{rows.map(([k, v]) => <Fact key={k} label={k}><span>{v}</span></Fact>)}</dl>;
}

/** What is asked for less often, opened in place. */
export function Fold({ title, testId, children }: { title: ReactNode; testId?: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return <Open open={open} onToggle={() => setOpen(!open)} data-testid={testId} row={<span className="lk-say">{title}</span>}>{children}</Open>;
}

export const Code = ({ children }: { children: ReactNode }) => <code className="ev-code">{children}</code>;

// ─── hand-offs to chat ─────────────────────────────────────────────────────

/** The page host's bridges (OverlayRenderCtx): put a prompt in a chat tab, or open a session.
 *  Both close the page when they land. */
export interface EvalActions {
  askSwarm: (prompt: string) => void;
  openSession: (sessionId: string) => void;
}
export const EvalActionsContext = createContext<EvalActions>({ askSwarm: () => {}, openSession: () => {} });
export const useEvalActions = () => useContext(EvalActionsContext);

/** The views' "go to" (tab + optional anchor), shared by every cross-link. */
export type GoTo = (tab: TabId, anchor?: string) => void;
export type TabId = 'overview' | 'cases' | 'online' | 'works' | 'method';
export const GoContext = createContext<GoTo>(() => {});
export const useGo = () => useContext(GoContext);
