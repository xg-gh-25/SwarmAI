/**
 * decisions — what a Bot asks the person about itself, and what it keeps track of.
 *
 * `Decisions`: one block per open question and per SOP it proposed (the escalation asking for
 * a proposal is that proposal's block). The whole proposed text is shown: what is accepted is
 * what was shown (its hash goes with it).
 * `Loops`, `Tracked`: what was promised or is waited for, and what else it follows, each
 * closable. Closing, declining and "done" have a way back for a few seconds (`putAway`).
 * `useRun`: one write at a time on a Bot, its error in words, the Bots read again after it.
 *
 * @exports Decisions, Loops, Tracked, useRun, asksOf, proposalsOf, loopsOf, trackedOf
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import type { AxiosError } from 'axios';
import { invalidateOverlay } from '../layout/overlayQueries';
import { fmtTs } from '../layout/overlayShell';
import { parseApiError } from '../../services/api';
import { botsService, type BotDetail } from '../../services/bots';
import { BotOpenLoops } from '../layout/BotOpenLoops';
import { ArriveTitle, useBots } from './kit';

const pre = 'font-mono text-small whitespace-pre-wrap rounded-xl p-3 max-h-64 overflow-y-auto bg-[var(--color-bg)]';

function errorText(e: unknown): string {
  return (e as { isAxiosError?: boolean })?.isAxiosError ? parseApiError(e as AxiosError).message : String((e as Error)?.message ?? e);
}

export function useRun(): { run: (fn: () => Promise<unknown>) => Promise<void>; busy: boolean; error: string | null } {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await invalidateOverlay(qc, 'bots');
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return { run, busy, error };
}

const NONE: ReadonlySet<string> = new Set();
/** The open questions that are not an SOP proposal's own; `gone`: what was just put away. */
export const asksOf = (bot: BotDetail, gone = NONE) => {
  const proposals = new Set(bot.proposals.map((p) => p.id));
  return bot.summary.open_escalations.filter((e) => (!e.proposal || !proposals.has(e.proposal)) && !gone.has(e.escalation));
};
export const proposalsOf = (bot: BotDetail, gone = NONE) => bot.proposals.filter((p) => !gone.has(p.id));
export const trackedOf = (bot: BotDetail, gone = NONE) => bot.summary.open_items.filter((i) => !i.loop && !gone.has(i.item));
export const loopsOf = (bot: BotDetail, gone = NONE) =>
  [...(bot.open_loops?.promised ?? []), ...(bot.open_loops?.waiting ?? [])].filter((l) => !gone.has(l.item));

export function Decisions({ bot }: { bot: BotDetail }) {
  const { t } = useTranslation();
  const { run, busy, error } = useRun();
  const { gone, putAway } = useBots();
  const asks = asksOf(bot, gone);
  const proposals = proposalsOf(bot, gone);
  if (!asks.length && !proposals.length) return null;
  const scripts = Object.fromEntries((bot.current?.scripts ?? []).map((s) => [s.measure, s.sha ?? '']));
  // a script that cannot be read is neither shown nor hashed: Accept waits
  const readable = !!bot.current && bot.current.scripts.every((s) => !!s.sha);
  return (
    <section className="mb-8 flex flex-col gap-3" data-testid="bot-waiting">
      <h4 className="bt-zone">{t('ui.BotsOverlay.waiting')}</h4>
      {error && <p className="bt-note" data-tone="error" role="alert">{error}</p>}
      {asks.map((e) => (
        <article key={e.escalation} className="bt-ok" data-testid={`bot-escalation-${e.escalation}`}>
          <span className="bt-by">{fmtTs(e.at)}</span>
          <ArriveTitle id={e.escalation}>{e.summary}</ArriveTitle>
          <div className="bt-acts">
            <button type="button" className="btn-md btn-secondary" data-testid={`bot-escalation-done-${e.escalation}`}
              onClick={() => putAway({ ids: [e.escalation], bot: bot.id, counted: { bot: bot.id, kind: 'escalation' }, said: t('ui.Bots.done'), write: () => botsService.closeEscalation(bot.id, e.escalation) })}>{t('ui.BotsOverlay.escalationDone')}</button>
          </div>
        </article>
      ))}
      {proposals.map((p) => {
        const asked = bot.summary.open_escalations.find((e) => e.proposal === p.id);
        return (
          <article key={p.id} className="bt-hero" data-testid={`bot-proposal-${p.id}`}>
            <span className="bt-by">{t('ui.BotsOverlay.sopProposal', { time: fmtTs(p.at) })}</span>
            <ArriveTitle id={p.id}>{asked?.summary || t('ui.Bots.wantsNewWay')}</ArriveTitle>
            <pre className={pre}>{p.text}</pre>
            <div className="bt-acts">
              <button type="button" className="btn-md btn-primary" disabled={busy || !readable} data-testid={`bot-accept-proposal-${p.id}`}
                title={readable ? undefined : t('ui.BotsOverlay.sopUnreadable')}
                onClick={() => { void run(() => botsService.accept(bot.id, { proposal: { id: p.id, sha: p.sha }, scripts })); }}>
                {t('ui.BotsOverlay.acceptProposal')}</button>
              <button type="button" className="btn-md btn-ghost" disabled={busy} data-testid={`bot-decline-proposal-${p.id}`}
                onClick={() => putAway({ ids: [p.id], bot: bot.id, counted: { bot: bot.id, kind: 'proposal' }, said: t('ui.Bots.declined'), write: () => botsService.declineProposal(bot.id, p.id) })}>{t('ui.BotsOverlay.declineProposal')}</button>
            </div>
          </article>
        );
      })}
    </section>
  );
}

/** What was promised and what is waited for, each closable. */
export function Loops({ bot }: { bot: BotDetail }) {
  const { t } = useTranslation();
  const { gone, putAway } = useBots();
  const kept = <L extends { item: string }>(rows: L[] | undefined) => (rows ?? []).filter((l) => !gone.has(l.item));
  return <BotOpenLoops loops={{ promised: kept(bot.open_loops?.promised), waiting: kept(bot.open_loops?.waiting) }} busy={false}
    onClose={(item) => putAway({ ids: [item], bot: bot.id, said: t('ui.Bots.done'), write: () => botsService.closeLoop(bot.id, item) })} />;
}

export function Tracked({ bot }: { bot: BotDetail }) {
  const { t } = useTranslation();
  const { gone, putAway } = useBots();
  const items = trackedOf(bot, gone);
  if (!items.length) return null;
  return (
    <ul className="flex flex-col" data-testid="bot-tracked">
      {items.map((i) => (
        <li key={i.item} className="flex items-center gap-4 text-body" data-testid={`bot-tracked-${i.item}`}>
          <span className="min-w-0 flex-1 truncate" title={i.what}>{i.what}</span>
          {i.due && <span className="text-small tabular-nums text-[var(--color-text-muted)]">{t('ui.BotsOverlay.trackedDue', { date: i.due })}</span>}
          <button type="button" className="btn-md btn-ghost" data-testid={`bot-tracked-close-${i.item}`}
            onClick={() => putAway({ ids: [i.item], bot: bot.id, said: t('ui.Bots.done'), write: () => botsService.closeTracked(bot.id, i.item) })}>{t('ui.BotsOverlay.trackedClose')}</button>
        </li>
      ))}
    </ul>
  );
}
