/**
 * QuietLists — what does not ask anything of the person, each a tile with its number at the end of
 * the page, listed once asked for: what Swarm carries itself (its state, its tries, what
 * happened; no button, it needs none), what was handled (what the person decided here since the
 * app started, then what Swarm finished), and the ToDos that are finished.
 */
import { useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { AttentionEntry } from '../../../services/attention';
import type { ToDo } from '../../../types/todo';
import { AutoState, autoStateOf } from '../../layout/needYouParts';
import { TODO_DEFAULT_DAYS, TODO_FETCH_CAP } from '../../layout/overlayQueries';
import { clockTime } from '../../inbox/parts';
import { Act, Go, Icon, type Hue } from '../../look';
import { Quiet } from '../kit';
import { useDecided } from './deciding';
import { markOf } from './Hero';
import { useGoTo } from './parts';
import { faceOf } from './item';
import { TodoRow, type HandOver } from './TodoRow';
import type { TodoActs, TodoStep, useTodoRows } from './useTodos';

/** Finished ones listed at first, then with each asking. */
const FIRST = 8, STEP = 50;

export function QuietLists({ swarm, todos, acts, hand, onOlder }: {
  /** the items of the queue that are Swarm's */
  swarm: AttentionEntry[];
  todos: ReturnType<typeof useTodoRows>; acts: TodoActs; hand: HandOver; onOlder: () => void;
}) {
  const { t } = useTranslation();
  const decided = useDecided();
  const over = swarm.filter((i) => autoStateOf(i) === 'resolved');
  const going = swarm.filter((i) => autoStateOf(i) !== 'resolved');
  return (
    <div className="ny-quiets"><Quiet testid="needs-quiet" title={t('ui.NeedsPage.quiet')} groups={[
      { key: 'swarm', icon: 'autorenew', label: t('ui.NeedsPage.quietSwarm'), count: going.length, body: () => going.map((i) => <SwarmRow key={i.id} it={i} />) },
      { key: 'handled', icon: 'how_to_reg', hue: 0, label: t('ui.NeedsPage.quietHandled'), count: decided.length + over.length, body: () => (
        <>
          {decided.map((d) => (
            <QuietRow key={`${d.key}${d.at}`} mark={['check', 1]} title={d.head} side={t('ui.NeedsPage.youDecided', { what: d.what, time: clockTime(d.at) })} testid="needs-you-decided" />
          ))}
          {over.map((i) => <SwarmRow key={i.id} it={i} />)}
        </>
      ) },
      // shown with none as well: older ones are asked for in it
      ...(todos.read ? [{ key: 'finished', icon: 'done_all', hue: 1 as Hue, label: t('ui.NeedsPage.quietFinished'), ...(todos.finished.length ? { count: todos.finished.length } : {}),
        body: () => <Finished todos={todos} acts={acts} hand={hand} onOlder={onOlder} /> }] : []),
    ]} /></div>
  );
}

/** A row that only says something: no chevron, no button. */
function QuietRow({ mark: [icon, hue], title, side, state, note, testid }: { mark: [string, Hue]; title: string; side: string; state?: ReactNode; note?: ReactNode; testid: string }) {
  return (
    <div className="lk-row ny-quiet" data-testid={testid}>
      <span className="lk-mark" data-hue={hue}><Icon n={icon} size="xs" /></span>
      <span className="lk-say"><span>{title}</span><small>{side}</small>{note}</span>{state}
    </div>
  );
}

/** One thing Swarm carries itself, read-only. */
function SwarmRow({ it }: { it: AttentionEntry }) {
  const { t } = useTranslation();
  const { head, more, why } = faceOf(it);
  return (
    <QuietRow mark={[markOf(it)[0], 5]} title={head} testid="needs-you-swarm-row" state={<span className="ny-auto"><AutoState it={it} /></span>}
      side={[it.brain, t(`needYou.source.${it.source}`, { defaultValue: it.source }), more].filter(Boolean).join(' · ')}
      note={(it.auto?.note || why) && <small data-testid="needs-you-auto-note">{it.auto?.note || why}</small>} />
  );
}

function Finished({ todos, acts, hand, onOlder }: { todos: ReturnType<typeof useTodoRows>; acts: TodoActs; hand: HandOver; onOlder: () => void }) {
  const { t } = useTranslation();
  const [openId, setOpen] = useState<string | null>(null);
  const [n, setN] = useState(FIRST);
  const root = useRef<HTMLDivElement>(null);
  const go = useGoTo(root);
  const rows = todos.finished.slice(0, n);
  const onStep = (x: ToDo, step: TodoStep) => {
    const next = rows[rows.findIndex((r) => r.id === x.id) + 1] ?? rows[rows.findIndex((r) => r.id === x.id) - 1];
    void acts.act(x, step).then((ok) => {
      if (!ok || (document.activeElement && document.activeElement !== document.body && !document.activeElement.closest(`[data-id="${CSS.escape(x.id)}"]`))) return;
      const to = next && root.current?.querySelector<HTMLElement>(`[data-id="${CSS.escape(next.id)}"] [data-testid="todo-title"]`);
      (to ?? root.current?.closest('.bt-rest')?.querySelector<HTMLElement>('[aria-expanded="true"]'))?.focus();
    });
  };
  return (
    <div ref={root} data-testid="todo-finished">
      {rows.length === 0 && <p className="pl-quiet ny-own-say">{t('ui.NeedsPage.finishedNone')}</p>}
      {rows.map((x) => <TodoRow key={x.id} todo={x} part="finished" open={x.id === openId} onToggle={() => setOpen(x.id === openId ? null : x.id)} acts={acts} onStep={onStep} hand={hand} />)}
      {todos.finished.length > n && <div className="ny-more"><Go down onClick={() => { go(`[data-id="${CSS.escape(todos.finished[n].id)}"] [data-testid="todo-title"]`); setN(n + STEP); }} data-testid="todo-finished-more">{t('ui.NeedsPage.showMore', { count: todos.finished.length - n })}</Go></div>}
      {todos.finished.length <= n && todos.olderState === 'not asked' && <div className="ny-more"><Go down onClick={onOlder} data-testid="todo-older">{t('ui.NeedsPage.showOlder', { days: TODO_DEFAULT_DAYS })}</Go></div>}
      {todos.olderState === 'reading' && <p className="pl-quiet ny-own-say" role="status">{t('ui.OverlayState.loading')}</p>}
      {todos.olderState === 'failed' && <p className="bt-note ny-own-say" data-tone="error" role="alert">{t('ui.NeedsPage.olderUnread')}{' '}
        <Act small icon="refresh" onClick={todos.retryOlder} data-testid="todo-older-retry">{t('common.button.retry')}</Act></p>}
      {todos.cut && <p className="pl-quiet ny-own-say">{t('ui.NeedsPage.ownCut', { cap: TODO_FETCH_CAP })}</p>}
    </div>
  );
}
