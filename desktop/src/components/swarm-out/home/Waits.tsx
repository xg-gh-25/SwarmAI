/**
 * Waits — what the person has to do, before anything else on the page: one card per thing
 * (./homeModel ``waits``), the first one the page's tinted card (``tinted``). Each says what is
 * asked of them, of which Brain and machine and since when, its name, what there is to decide,
 * and at its foot what can be done. A Hive's question is answered in its own card
 * (../SwarmOutWaitCard, with the button that sends the answer); what is decided on the run leads
 * there; a pipeline of this machine leads to its card, where its question is.
 *
 * Under them, what is settled on a Hive's own page and what was just answered from here:
 * shown, not counted.
 *
 * Exports: Waits
 */
import { Fragment, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutFleet, SwarmOutRun } from '../../../services/swarmOut';
import { openSwarmOutSettings } from '../../common/settingsEvents';
import type { PipelineRow } from '../../layout/pipelineRows';
import { Act, Go, Tag } from '../../look';
import { brainLabel, when } from '../live';
import { stageLabel, stageOf, taskTag, waitingSince } from '../runReview';
import { shownTitle } from '../runGroups';
import { SwarmOutWaitCard } from '../SwarmOutWaitCard';
import { namedInFleet, runWhere, waitText } from '../where';
import type { Home, Wait } from './homeModel';

interface Said {
  /** it asks a question; else there is something to decide */
  asks: boolean;
  /** of what, on which machine, since when */
  from: ReactNode[];
  title: ReactNode; body: ReactNode; foot?: ReactNode;
}

export function Waits({ home, fleet, now, tinted = true, onOpenRun, onOpenLocal, onReload }: {
  home: Pick<Home, 'waits' | 'refused' | 'answered'>; fleet: SwarmOutFleet | null; now: number;
  /** false while another card is the page's tinted one */
  tinted?: boolean;
  onOpenRun: (r: SwarmOutRun) => void; onOpenLocal: (id: string) => void; onReload: () => void;
}) {
  const { t } = useTranslation();
  const hivePage = <Go onClick={openSwarmOutSettings}>{t('swarmOut.board.fleetSettings')}</Go>;
  const since = (iso: string | null | undefined) => {
    const at = Date.parse(iso ?? '');
    return Number.isNaN(at) ? null : <span title={when(iso as string)}>{now - at < 60_000 ? t('swarmOut.review.ago.now') : t('swarmOut.home.wait.since', { dur: waitText(t, Math.floor((now - at) / 60_000)) })}</span>;
  };
  const place = (m: { name: string; raw?: string }) => <span title={m.raw}>{m.name}</span>;
  const say = (w: Wait): Said => {
    if (w.kind === 'chat') return { asks: true, from: [], title: t('swarmOut.home.wait.chat'), body: <p>{t('swarmOut.home.wait.chatSub')}</p> };
    if (w.kind === 'local') return local(w.row);
    if (w.kind === 'ask') {
      const a = w.ask;
      const from = a.dispatch_title ?? (a.possible_dispatch_title ? t('swarmOut.ask.maybe', { title: a.possible_dispatch_title }) : t('swarmOut.ask.otherSession'));
      return { asks: a.kind === 'question', from: [place(namedInFleet(a.hive, fleet)), since(a.asked_at)], title: <span data-testid="swarm-out-ask-source">{from}</span>,
        body: <SwarmOutWaitCard wait={a} mine onAnswered={onReload} /> };
    }
    const r = w.run;
    return { asks: w.asks.some((a) => a.kind === 'question') || w.unasked, from: [r.project_agent?.brain && brainLabel(r), place(runWhere(r, fleet)), since(waitingSince(r, w.asks))],
      title: shownTitle(r.title, r.wp),
      body: (
        <>
          {r.stuck && <p data-testid="sh-wait-stuck">{t('swarmOut.board.stuck')}</p>}
          {w.asks.map((a) => <SwarmOutWaitCard key={a.request_id} wait={a} mine onAnswered={onReload} />)}
          {w.unasked && <p data-testid="sh-wait-unasked">{t('swarmOut.waiting.unasked')} {hivePage}</p>}
          {!w.asks.length && !w.unasked && !r.stuck && <p>{r.why ? stageLabel(stageOf(r), r.why) : taskTag(r)?.text ?? t('swarmOut.board.waitsYou')}</p>}
        </>
      ),
      // the button that answers is in the question's own card: the run's is beside the point then
      foot: w.asks.length ? <Act icon="forum" onClick={() => onOpenRun(r)} data-testid="sh-wait-open">{t('swarmOut.home.wait.look')}</Act>
        : <Act main icon="rule" onClick={() => onOpenRun(r)} data-testid="sh-wait-open">{t('swarmOut.list.decide')}</Act> };
  };
  const local = (row: PipelineRow): Said => {
    const asks = row.task === 'answer';
    return { asks, from: [row.brain, t('ui.PipelineOverlay.local'), since(row.since)], title: row.title,
      body: <p>{t(asks ? 'swarmOut.home.wait.localAsks' : 'swarmOut.home.wait.localStopped')}</p>,
      foot: <Act main icon={asks ? 'help' : 'rule'} onClick={() => onOpenLocal(row.key)} data-testid="sh-wait-open">{t(asks ? 'swarmOut.home.wait.answer' : 'swarmOut.list.decide')}</Act> };
  };
  const card = (w: Wait, i: number): ReactNode => {
    const s = say(w), from = s.from.filter(Boolean);
    return (
      <article className={`${i === 0 && tinted ? 'lk-focus' : 'lk-card'} sh-wait`} data-hue="soon" data-first={i === 0 || undefined} data-testid="sh-wait" data-kind={w.kind} data-key={w.key}>
        <p className="sh-wait-top"><Tag hue="soon" icon={s.asks ? 'help' : 'rule'}>{t(s.asks ? 'swarmOut.list.state.question' : 'swarmOut.list.state.you')}</Tag>
          {from.length > 0 && <span className="sh-parts">{from.map((x, k) => <span key={k}>{x}</span>)}</span>}</p>
        <h3>{s.title}</h3>
        {s.body}
        {s.foot && <div className="lk-foot"><div className="lk-acts">{s.foot}</div></div>}
      </article>
    );
  };
  const { waits, refused, answered } = home;
  if (!waits.length && !refused.length && !answered.length) return null;
  return (
    <section className="sh-waits" data-testid="sh-waits" aria-label={t('swarmOut.home.wait.label')}>
      {waits.map((w, i) => <Fragment key={w.key}>{card(w, i)}</Fragment>)}
      {answered.map((a) => <div key={`${a.hive_id}/${a.request_id}`} className="lk-card sh-settled"><SwarmOutWaitCard wait={a} onAnswered={onReload} source={a.dispatch_title ?? undefined} /></div>)}
      {refused.length > 0 && (
        <div className="lk-card sh-settled" data-testid="so-on-hive-page">
          <p className="sh-note">{t('swarmOut.waiting.refused')} {hivePage}</p>
          {refused.map((a) => <SwarmOutWaitCard key={`${a.hive_id}/${a.request_id}`} wait={a} onAnswered={onReload} />)}
        </div>
      )}
    </section>
  );
}
