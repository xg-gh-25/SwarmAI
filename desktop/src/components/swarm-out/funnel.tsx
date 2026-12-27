/**
 * The decisions on a run, for its pop-up (design
 * docs/design/2026-11-02-hive-run-decision-record.md §3.1):
 *  - ``AskPersonCard``: the merged result the dispatching session handed to the person: the
 *    question, where it was merged, the session's judgment, why it asks, what reverting
 *    does. The session's own words, never the Hive's;
 *  - ``DecisionsList``: every decision on the run, grouped as they happened (a correction
 *    starts the review again); one row each, the facts the host saw on click.
 *
 * Everything shown comes from the backend (core/swarm_out_record); nothing is decided here.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutAskPerson, SwarmOutDecision } from '../../services/swarmOut';
import { clock } from './runReview';
import { WARN_TEXT } from './runText';
import { TONE_VAR } from './tone';

const muted = 'text-[var(--color-text-muted)]';

/** What the person decides on a merged result the session could not judge. */
export function AskPersonCard({ ask }: { ask: SwarmOutAskPerson }) {
  const { t } = useTranslation();
  const where = [...(ask.landed?.commits ?? []).map((c) => c.slice(0, 7)), ...(ask.landed?.files ?? [])].join(', ');
  const rows: [string, string][] = [
    ['judgment', ask.judgment],
    ['why', ask.why],
    ['revert', t(ask.landed?.commits?.length ? 'swarmOut.funnel.ask.revertCommits' : 'swarmOut.funnel.ask.revertFiles')],
    ['where', where || t('swarmOut.funnel.ask.onHost')],
  ];
  return (
    <div className="rounded-xl border px-[18px] py-4" data-testid="swarm-out-ask-card"
      style={{ borderColor: `color-mix(in srgb, ${TONE_VAR.attention} 50%, var(--color-border))` }}>
      <div className="whitespace-pre-wrap break-words text-title font-semibold text-[var(--color-text)]">{ask.decide}</div>
      <dl className="m-0 mt-3 grid grid-cols-1 gap-x-4 gap-y-1.5 text-body min-[640px]:grid-cols-[max-content_minmax(0,1fr)]">
        {rows.filter(([, v]) => v).map(([k, v]) => (
          <div key={k} className="contents">
            <dt className={`max-[639px]:mt-1 ${muted}`}>{t(`swarmOut.funnel.ask.${k}`)}</dt>
            <dd className="m-0 break-words text-[var(--color-text-secondary)]" data-testid={`swarm-out-ask-${k}`}>{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** Which gate a decision belongs to. */
function gateOf(d: string): 'run' | 'review' | 'land' | 'judge' {
  if (d === 'review') return 'review';
  if (d === 'land' || d === 'place_files' || d === 'settle_without_files') return 'land';
  if (['accept', 'ask_person', 'keep', 'revert', 'reverted', 'take_over', 'discard', 'settle'].includes(d)) return 'judge';
  return 'run';
}

function Row({ e, now, open, onToggle }: { e: SwarmOutDecision; now: number; open: boolean; onToggle: () => void }) {
  const { t } = useTranslation();
  const facts = e.observed && Object.keys(e.observed).length > 0 ? e.observed : null;
  const why = e.why || (e.pick ? `→ ${e.pick}` : '');
  const person = e.by === 'person' || e.decision === 'ask_person';
  return (
    <div className="grid grid-cols-[84px_minmax(0,1fr)] items-baseline gap-x-3 gap-y-0.5 py-1.5 text-body min-[640px]:grid-cols-[84px_64px_104px_minmax(0,1fr)]"
      data-testid="swarm-out-decision" data-decision={e.decision} data-by={e.by}>
      <span className={`whitespace-nowrap tabular-nums ${muted}`}>{clock(e.at, now)}</span>
      <span style={e.by === 'person' ? { color: WARN_TEXT } : undefined}>{t(`swarmOut.funnel.by.${e.by}`)}</span>
      <span className="col-start-2 font-semibold text-[var(--color-text)] min-[640px]:col-start-auto" style={person ? { color: WARN_TEXT } : undefined}>
        {t(`swarmOut.funnel.decision.${e.decision}`, { defaultValue: e.decision })}</span>
      <span className="col-start-2 min-w-0 whitespace-pre-wrap break-words text-[var(--color-text-secondary)] min-[640px]:col-start-auto">
        {why}
        {facts && (
          <button type="button" aria-expanded={open} onClick={onToggle} title={t('swarmOut.pop.facts')} aria-label={t('swarmOut.pop.facts')}
            className={`ml-1 align-middle hover:text-[var(--color-text)] ${muted}`} data-testid="swarm-out-decision-facts">
            <span aria-hidden className="material-symbols-outlined icon-sm">{open ? 'expand_less' : 'expand_more'}</span>
          </button>
        )}
      </span>
      {e.reviewed && e.reviewed.length > 0 && (
        <span className={`col-start-2 break-words text-small min-[640px]:col-start-4 ${muted}`} data-testid="swarm-out-decision-reviewed">
          {t('swarmOut.funnel.reviewed', { files: e.reviewed.join(', ') })}</span>
      )}
      {open && facts && (
        <span className={`col-start-2 whitespace-pre-wrap break-words font-mono text-meta min-[640px]:col-start-4 ${muted}`}
          data-testid="swarm-out-decision-observed">{JSON.stringify(facts, null, 1)}</span>
      )}
    </div>
  );
}

/** Every decision on the run, grouped by gate in the order they happened. */
export function DecisionsList({ decisions, now }: { decisions: SwarmOutDecision[]; now: number }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState<number | null>(null);
  if (decisions.length === 0) return <div className={`text-body ${muted}`}>{t('swarmOut.funnel.none')}</div>;
  const groups: { gate: string; rows: { e: SwarmOutDecision; i: number }[] }[] = [];
  decisions.forEach((e, i) => {
    const g = gateOf(e.decision);
    if (!groups.length || groups[groups.length - 1].gate !== g) groups.push({ gate: g, rows: [] });
    groups[groups.length - 1].rows.push({ e, i });
  });
  return (
    <div className="flex max-w-[64em] flex-col gap-4" data-testid="swarm-out-decisions">
      {groups.map((g, gi) => (
        <div key={gi} data-testid="swarm-out-decision-group" data-gate={g.gate}>
          <div className={`mb-0.5 text-small font-semibold ${muted}`}>{t(`swarmOut.funnel.group.${g.gate}`)}</div>
          {g.rows.map(({ e, i }) => <Row key={i} e={e} now={now} open={open === i} onToggle={() => setOpen(open === i ? null : i)} />)}
        </div>
      ))}
    </div>
  );
}
