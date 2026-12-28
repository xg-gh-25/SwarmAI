/**
 * betterFixes — what Swarm is fixing about its own knowledge, behind one of BetterView's
 * tiles: the checks that fail, the places below their target, what is stuck on the way in. Each is
 * carried without a click by an item of its own; the row says that item's state, tries and
 * note, the same as Needs You does. What only the person can answer keeps its own way there,
 * and a finding nothing carries yet can be handed to Swarm in a chat.
 *
 * @exports useFixes, BetterFixes, Fixes
 */
import { useMemo, type ReactNode } from 'react';
import { useQuery, type UseQueryResult } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { AttentionEntry } from '../../../services/attention';
import type { CognitionHealth, FlowAttention, HealthCheck, LandedOverview } from '../../../services/ingestion';
import { overlayQuery } from '../../layout/overlayQueries';
import type { DispatchPrompt } from '../../layout/overlayRegistry';
import { itemOpener, needsYouPrompt, runOpener } from '../../layout/NeedsYouRow';
import { AutoState } from '../../layout/needYouParts';
import { Act, Icon } from '../../look';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { bytes, fmt } from '../../layout/cdfText';
import { isLow } from './betterUseful';

interface Row { key: string; title: string; tag?: string; line?: string; items: AttentionEntry[]; known: boolean }
interface Stuck { key: string; main: string; extra?: string; item?: AttentionEntry; prompt: string }
/** `unread`: reads it is made of that failed, to be tried again. */
export interface Fixes { rows: Row[]; stuck: Stuck[]; count: number | undefined; unread: Array<{ refetch: () => unknown }> }

export function checkValue(t: TFunction, c: HealthCheck): string {
  return c.status === 'no_data' || !c.value ? t('cogHealth.noData') : t(`cogHealth.checkValue.${c.id}`, c.value as Record<string, unknown>);
}

/** The items that carry a row: a check's or a place's own, and for a check carried by items
 *  of other kinds (alarms, a stall) those. */
function carriers(items: AttentionEntry[], row: { check?: string; dest?: string }, carriedBy: Record<string, string[]>) {
  const kinds = row.check ? carriedBy[row.check] ?? [] : [];
  return items.filter((it) => {
    const ctx = it.dispatch?.context ?? {};
    if (ctx.kind === 'cdf_health') return row.check ? ctx.check === row.check : ctx.dest === row.dest;
    return it.source === 'ingestion' && typeof ctx.kind === 'string' && kinds.includes(ctx.kind);
  });
}

/** An anomaly in words, and what a chat is told about it (never a stored text). */
function attentionText(t: TFunction, item: FlowAttention): { main: string; prompt: string } {
  const n = fmt(item.count ?? 0);
  if (item.code === 'spelling') return { main: t('cdf.att.spelling', { example: item.example ?? '' }), prompt: t('cdf.att.spellingPrompt') };
  const main = item.code === 'cleanup_overdue' ? t('cdf.att.cleanup_overdue', { n, size: bytes(item.bytes ?? 0) })
    : ['failed', 'waiting_long', 'links_skipped'].includes(item.code) ? t(`cdf.att.${item.code}`, { n }) : `${item.code} · ${n}`;
  return { main, prompt: main };
}

/** `count` is undefined until everything it is made of was read: unknown is never "none". */
export function useFixes(checked: UseQueryResult<CognitionHealth>, learned: UseQueryResult<LandedOverview>): Fixes {
  const { t } = useTranslation();
  const queue = useQuery(overlayQuery.needsYou());
  const health = checked.data, landed = learned.data;
  const made = useMemo(() => {
    const items = queue.data?.items ?? [];
    const by = health?.carriedBy ?? {};
    const known = queue.isSuccess;
    const rows: Row[] = health ? [
      ...health.checks.filter((c) => c.status === 'fail').map((c) => ({ key: `check-${c.id}`, known, title: t(`cogHealth.check.${c.id}`), line: checkValue(t, c),
        tag: t(`cogHealth.requirement.${c.id}`, { defaultValue: c.requirement }), items: carriers(items, { check: c.id }, by) })),
      ...health.value.destinations.filter(isLow).sort((a, b) => (a.rate ?? 0) - (b.rate ?? 0)).map((d) => ({ key: `place-${d.key}`, known,
        title: `${t(`cogHealth.dest.${d.key}`, { defaultValue: d.key })} ${Math.round((d.rate ?? 0) * 100)}%`, tag: t('cogHealth.target', { pct: Math.round(d.target * 100) }),
        line: t('cogHealth.lowLine', { scored: d.scored, weak: d.weak, withdraw: d.withdraw }), items: carriers(items, { dest: d.key }, by) })),
    ] : [];
    const carried = new Set(rows.flatMap((r) => r.items.map((it) => it.id)));
    const stuck: Stuck[] = [
      ...items.filter((it) => it.source === 'ingestion' && !carried.has(it.id)).map((it) => ({ key: it.id, item: it, main: it.title,
        extra: it.summary && it.summary !== it.title ? it.summary : undefined, prompt: needsYouPrompt(it) })),
      ...(landed?.attention ?? []).map((a, i) => {
        const { main, prompt } = attentionText(t, a);
        return { key: `flow-${i}`, main, prompt: t('cdf.att.prompt', { text: prompt }) };
      }),
    ];
    return { rows, stuck, count: health && landed && queue.data ? rows.length + stuck.length : undefined };
  }, [health, landed, queue.data, queue.isSuccess, t]);
  return { ...made, unread: [queue, learned, checked].filter((q) => q.isError && !q.data) };
}

export function BetterFixes({ fixes, onDispatch, close }: { fixes: Fixes; onDispatch: DispatchPrompt; close: () => void }) {
  const { t } = useTranslation();
  const toChat = (prompt: string) => { if (onDispatch(prompt, { autoSend: true })) close(); };
  return (
    <div data-testid="better-fixes">
      {fixes.unread.length > 0 && <OverlayError compact className="m-2" testid="better-fixes-error" retryTestid="better-fixes-retry" message={t('ui.BetterView.fixesUnread')} onRetry={() => { fixes.unread.forEach((q) => { void q.refetch(); }); }} />}
      {fixes.count === undefined && !fixes.unread.length && <OverlayLoading testid="better-fixes-loading" />}
      {fixes.rows.map((r) => (
        <Fix key={r.key} testid={`better-fix-${r.key}`} title={r.title} tag={r.tag} line={r.line}
          side={r.items.length === 1 ? <AutoState it={r.items[0]} showPerson testid="better-fix-state" />
            // only once the queue was read: a failed read says nothing about its items
            : r.items.length === 0 && r.known && <span data-testid="better-fix-state" data-state="none">{t('cogHealth.noItem')}</span>}>
          {r.items.length === 1 && r.items[0].auto?.note && <p data-testid="better-fix-note">{r.items[0].auto.note}</p>}
          {r.items.length > 1 && r.items.map((it) => (
            <p key={it.id} data-testid="better-fix-item"><AutoState it={it} showPerson testid="better-fix-state" /> {it.title}{it.auto?.note ? ` · ${it.auto.note}` : ''}</p>
          ))}
        </Fix>
      ))}
      {fixes.stuck.map((s) => {
        const opener = s.item && s.item.handler !== 'agent' ? itemOpener(s.item) : null;
        const side = !s.item ? <Act small icon="forum" onClick={() => toChat(s.prompt)}>{t('needYou.hand')}</Act>
          : s.item.handler === 'agent' ? <AutoState it={s.item} testid="better-fix-state" />
            : opener ? <Act small main icon="arrow_forward" onClick={() => runOpener(opener, close)}>{t(opener.kind === 'swarmOut' ? 'needYou.openSwarmOut' : opener.kind === 'settings' ? 'needYou.openSettings' : 'needYou.openToDecide')}</Act>
              : <Act small main icon="forum" onClick={() => toChat(s.prompt)}>{t('needYou.handle')}</Act>;
        return <Fix key={s.key} testid="better-stuck" title={s.main} line={s.extra} side={side} />;
      })}
    </div>
  );
}

function Fix({ title, tag, line, side, children, testid }: { title: string; tag?: string; line?: string; side?: ReactNode; children?: ReactNode; testid: string }) {
  return (
    <div className="lk-row bv-fix" data-testid={testid}>
      <span className="lk-mark" data-hue={5}><Icon n="build" size="xs" /></span>
      <div><p><b>{title}</b>{tag && <span> {tag}</span>}</p>{line && <p>{line}</p>}{children}</div>
      <div>{side}</div>
    </div>
  );
}
