/**
 * Waits — what the person has to do, before anything else on the page: one card per thing
 * (./homeModel ``waits``), the first one large. A Hive's question is answered on its card
 * (../SwarmOutWaitCard); what is decided on the run says what it is and leads there; a
 * pipeline of this machine leads to its card, where its question is.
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
import { when } from '../live';
import { ago, stageLabel, stageOf, taskTag, waitingSince } from '../runReview';
import { shownTitle } from '../runGroups';
import { SwarmOutWaitCard } from '../SwarmOutWaitCard';
import type { PipelineRow } from '../../layout/pipelineRows';
import { namedInFleet } from '../where';
import type { Home, Wait } from './homeModel';

export function Waits({ home, fleet, now, onOpenRun, onOpenLocal, onReload }: {
  home: Pick<Home, 'waits' | 'refused' | 'answered'>; fleet: SwarmOutFleet | null; now: number;
  onOpenRun: (r: SwarmOutRun) => void; onOpenLocal: (id: string) => void; onReload: () => void;
}) {
  const { t } = useTranslation();
  const hivePage = <button type="button" className="bt-link" onClick={openSwarmOutSettings}>{t('swarmOut.board.fleetSettings')}</button>;
  const card = (w: Wait, i: number, title: ReactNode, since: string, body: ReactNode) => (
    <article className="sh-card sh-wait" data-first={i === 0 || undefined} data-testid="sh-wait" data-kind={w.kind} data-key={w.key}>
      <header><h3>{title}</h3>{since && <small>{since}</small>}</header>
      {body}
    </article>
  );
  const one = (w: Wait, i: number): ReactNode => {
    if (w.kind === 'chat') return card(w, i, t('swarmOut.home.wait.chat'), '', <p>{t('swarmOut.home.wait.chatSub')}</p>);
    if (w.kind === 'local') return card(w, i, w.row.title, ago(w.row.since, now), <LocalWait row={w.row} onOpen={() => onOpenLocal(w.row.key)} />);
    if (w.kind === 'ask') {
      const a = w.ask, m = namedInFleet(a.hive, fleet);
      const from = a.dispatch_title ?? (a.possible_dispatch_title ? t('swarmOut.ask.maybe', { title: a.possible_dispatch_title }) : t('swarmOut.ask.otherSession'));
      return card(w, i, <span data-testid="swarm-out-ask-source">{from}</span>, ago(a.asked_at, now),
        <SwarmOutWaitCard wait={a} mine onAnswered={onReload} source={<><span title={m.raw}>{m.name}</span>{a.asked_at ? ` · ${when(a.asked_at)}` : ''}</>} />);
    }
    const r = w.run;
    const open = <button type="button" className="btn-md btn-secondary" onClick={() => onOpenRun(r)} data-testid="sh-wait-open">
      {t(w.asks.length ? 'swarmOut.home.wait.look' : 'swarmOut.list.decide')}</button>;
    return card(w, i, shownTitle(r.title, r.wp), ago(waitingSince(r, w.asks), now), (
      <>
        {r.stuck && <p data-testid="sh-wait-stuck">{t('swarmOut.board.stuck')}</p>}
        {w.asks.map((a) => <SwarmOutWaitCard key={a.request_id} wait={a} mine onAnswered={onReload} />)}
        {w.unasked && <p data-testid="sh-wait-unasked">{t('swarmOut.waiting.unasked')} {hivePage}</p>}
        {!w.asks.length && !w.unasked && !r.stuck && <p>{r.why ? stageLabel(stageOf(r), r.why) : taskTag(r)?.text ?? t('swarmOut.board.waitsYou')}</p>}
        <div className="bt-acts">{open}</div>
      </>
    ));
  };
  const { waits, refused, answered } = home;
  if (!waits.length && !refused.length && !answered.length) return null;
  return (
    <section data-testid="sh-waits" aria-label={t('swarmOut.home.wait.label')}>
      {waits.map((w, i) => <Fragment key={w.key}>{one(w, i)}</Fragment>)}
      {answered.map((a) => <div key={`${a.hive_id}/${a.request_id}`} className="sh-answered"><SwarmOutWaitCard wait={a} onAnswered={onReload} source={a.dispatch_title ?? undefined} /></div>)}
      {refused.length > 0 && (
        <div className="sh-refused" data-testid="so-on-hive-page">
          <p className="sh-note">{t('swarmOut.waiting.refused')} {hivePage}</p>
          {refused.map((a) => <SwarmOutWaitCard key={`${a.hive_id}/${a.request_id}`} wait={a} onAnswered={onReload} />)}
        </div>
      )}
    </section>
  );
}

function LocalWait({ row, onOpen }: { row: PipelineRow; onOpen: () => void }) {
  const { t } = useTranslation();
  const asks = row.task === 'answer';
  return (
    <>
      <p>{t(asks ? 'swarmOut.home.wait.localAsks' : 'swarmOut.home.wait.localStopped')}</p>
      <div className="bt-acts"><button type="button" className="btn-md btn-primary" onClick={onOpen} data-testid="sh-wait-open">
        {t(asks ? 'swarmOut.home.wait.answer' : 'swarmOut.list.decide')}</button></div>
    </>
  );
}
