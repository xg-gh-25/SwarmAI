/**
 * UsageView — where the platform's model spend goes, a page of Settings (design
 * docs/design/2026-10-29-usage-accounting.md §5; its look: 2026-12-28-swarm-out-and-settings.md).
 *
 * Its first line is the sum of the shown time and how that compares with the time before. Then:
 * what the money concentrates on, with the way to the largest (Spend); the numbers of a turn and
 * the spend by day (Spend); where it went (Where); the largest sessions, pipeline runs, jobs and
 * Hive runs, each opening what it names (Largest); what a turn costs; what the ledger cannot see.
 * Every figure comes from GET /api/usage/report (services/usage).
 *
 * A cost is the CLI's book cost. Tokens with no known price show "cost unknown", never $0. The
 * pipeline row is a split of chat spend, shown apart and never added in.
 *
 * @exports UsageView, UsageViewProps
 */
import './usage.css';
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useUsageReport, type UsageDimension, type UsageReport, type UsageTop, type UsageWindow } from '../../services/usage';
import { OverlayEmpty, OverlayError, OverlayLoading } from '../layout/OverlayState';
import { Section } from '../look';
import { Stale, SurfaceFrame } from '../settings/SurfaceFrame';
import { SurfaceTable } from '../settings/SurfaceTable';
import { change, groupName, money, pct, rowCost, tokens } from './format';
import { Largest } from './Largest';
import { Days, Insight } from './Spend';
import { Where } from './Where';

const WINDOWS: { id: UsageWindow; key: string }[] = [{ id: '7d', key: 'd7' }, { id: '30d', key: 'd30' }, { id: 'all', key: 'all' }];

export interface UsageViewProps {
  close?: () => void;
  resumeSession?: (session: unknown) => boolean;
}

export function UsageView({ close, resumeSession }: UsageViewProps) {
  const { t } = useTranslation();
  const [window, setWindow] = useState<UsageWindow>('7d');
  const q = useUsageReport(window);
  const { data, isError, refetch } = q;
  // held here, so that another time is compared by the same part
  const [by, setBy] = useState<UsageDimension>('surface');
  const [which, setWhich] = useState<UsageTop>('sessions');
  const some = data && data.total.rows > 0 ? data : null;
  const at = WINDOWS.find((w) => w.id === window)!.key;
  const cost = some && rowCost(some.total);   // null: tokens, none of them priced
  return (
    <SurfaceFrame page="usage" testid="usage-view"
      title={some && <span data-testid="usage-total">{cost ? t(`usage.headline.${at}`, { v: cost }) : t('usage.headlineUnknown', { time: t(`usage.window.${at}`) })}</span>}
      sub={data && (some ? <Compared r={some} priced={cost != null} /> : <Scope r={data} />)}
      views={{ label: t('usage.windowLabel'), testid: 'usage-window', value: window, onChange: setWindow,
        items: WINDOWS.map((w) => ({ key: w.id, label: t(`usage.window.${w.key}`), testid: `usage-window-${w.id}` })) }}>
      <Stale q={q} />
      {data ? (some ? <Report r={some} by={by} onBy={setBy} which={which} onWhich={setWhich} close={close} resumeSession={resumeSession} /> : <OverlayEmpty testid="usage-empty">{t('usage.empty')}</OverlayEmpty>)
        : isError ? <OverlayError testid="usage-error" retryTestid="usage-retry" message={t('usage.error')} onRetry={() => { void refetch(); }} />
          : <OverlayLoading label={t('usage.loading')} />}
    </SurfaceFrame>
  );
}

/** Under the sum: against the time before, a day on average, and whose spend it is. */
function Compared({ r, priced }: { r: UsageReport; priced: boolean }) {
  const { t } = useTranslation();
  const c = change(r.total.cost_usd, r.previous?.cost_usd);
  return (
    <>
      {r.previous && (c
        ? <><span className="us-change" data-dir={c.dir} data-testid="usage-change">
          {t(c.dir === 'up' ? 'usage.vsPrevUp' : c.dir === 'down' ? 'usage.vsPrevDown' : 'usage.vsPrevSame', { pct: c.pct, prev: money(r.previous.cost_usd) })}</span>{' · '}</>
        : <>{t('usage.vsPrevNone')}{' · '}</>)}
      {priced && <>{t('usage.perDay', { v: money(r.total.cost_usd / Math.max(1, r.days)) })}{' · '}</>}
      <Scope r={r} />
    </>
  );
}

/** Whose spend it is; it also says why there may be none. */
function Scope({ r }: { r: UsageReport }) {
  const { t } = useTranslation();
  const hives = r.gaps.hives_reporting.length;
  return <span data-testid="usage-scope">{hives ? t('usage.scopeHives', { count: hives }) : t('usage.scopeLocal')}</span>;
}

function Report({ r, by, onBy, which, onWhich, close, resumeSession }: {
  r: UsageReport; by: UsageDimension; onBy: (d: UsageDimension) => void; which: UsageTop; onWhich: (k: UsageTop) => void;
} & UsageViewProps) {
  const largest = useRef<HTMLElement>(null);
  return (
    <>
      <Insight r={r} onLargest={() => {
        onWhich('sessions');
        largest.current?.focus({ preventScroll: true });
        largest.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
      }} />
      <Days r={r} />
      <Where r={r} by={by} onBy={onBy} />
      <Largest r={r} at={largest} which={which} onWhich={onWhich} close={close} resumeSession={resumeSession} />
      <Turns r={r} />
      <Gaps r={r} />
    </>
  );
}

function Turns({ r }: { r: UsageReport }) {
  const { t } = useTranslation();
  if (!r.turns.turns) return null;
  const usd = (v: number) => money(v).replace(/\.00$/, '');
  return (
    <section data-testid="usage-turns">
      <Section icon="receipt_long" hue={0} title={t('usage.turns.title')} />
      <SurfaceTable label={t('usage.turns.title')} layout="few" head={[t('usage.turns.range'), t('usage.turns.turns'), t('usage.turns.share')]}
        rows={r.turns.buckets.map((b) => ({ id: String(b.from), cells: [
          b.to == null ? t('usage.turns.over', { v: usd(b.from) }) : b.from === 0 ? t('usage.turns.under', { v: usd(b.to) }) : t('usage.turns.between', { a: usd(b.from), b: usd(b.to) }),
          b.turns.toLocaleString('en-US'), pct(b.share)] }))} />
      <p className="sf-note us-after">{t('usage.turns.note')}</p>
    </section>
  );
}

function Gaps({ r }: { r: UsageReport }) {
  const { t } = useTranslation();
  const g = r.gaps;
  const items = [
    ...g.unpriced.map((u) => t('usage.gaps.unpriced', { surface: groupName(t, 'surface', { key: u.surface }), calls: u.calls, tokens: tokens(u.tokens) })),
    ...(g.imported_cost_usd > 0 ? [t('usage.gaps.imported', { cost: money(g.imported_cost_usd) })] : []),
    ...(g.live_since ? [t('usage.gaps.liveSince', { date: g.live_since.slice(0, 10) })] : []),
    ...(g.hives_reporting.length ? [] : [t('usage.gaps.noHive')]),
  ];
  if (!items.length) return null;
  return (
    <section data-testid="usage-gaps">
      <Section icon="visibility_off" hue={5} title={t('usage.gaps.title')} />
      <ul className="lk-card us-gaps">{items.map((s) => <li key={s}>{s}</li>)}</ul>
    </section>
  );
}
