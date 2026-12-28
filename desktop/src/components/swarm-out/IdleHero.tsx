/**
 * IdleHero — what the Runs view shows while nothing runs: the machines as a honeycomb, each
 * saying in words whether it is free, stopped or cannot take work (a cell opens the Settings
 * view), beside the task that finished last: its name, how its runs ended, when, and its list
 * on demand. It is the page's tinted card then: nothing waits and nothing moves.
 *
 * A cell is a real button cut to a hexagon; two per row, the next row offset by half a cell.
 * Past MAX_CELLS machines the last cell counts the rest. The fill breathes, still under
 * reduced motion (home/home.css).
 *
 * Exports: IdleHero
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutFleet, SwarmOutFleetHive, SwarmOutRun } from '../../services/swarmOut';
import { openSwarmOutSettings } from '../common/settingsEvents';
import { Act } from '../look';
import { TaskList, TaskTally } from './list/TaskCard';
import { taskOfDone } from './list/taskModel';
import { useTaskTitle } from './list/useTaskTitle';
import { hiveStatusLabel } from './live';
import { placeOf } from './places';
import type { DonePiece } from './runGroups';
import { clock } from './runReview';
import type { Tone } from './tone';
import { carrierLabelKey, machineName } from './where';

const MAX_CELLS = 7;
/** a cell's radius and the gap between two, CSS px */
const R = 47, GAP = 4;
const W = Math.sqrt(3) * R;

type Words = (key: string, o?: Record<string, unknown>) => string;

/** One or two words for what the machine can do now; the whole reason is on the hover. */
function stateWord(h: SwarmOutFleetHive, tone: Tone, t: Words): string {
  if (h.carrier === 'agentcore') return t(h.status === 'ready' ? 'swarmOut.home.place.free' : h.status === 'failed' ? 'swarmOut.home.place.no'
    : h.status === 'disabling' ? 'swarmOut.home.place.off' : 'swarmOut.home.place.soon');
  if (tone === 'error') return t('swarmOut.home.place.no');
  if (h.status !== 'running') return hiveStatusLabel(h.status);
  if (h.saturated) return t('swarmOut.home.place.busy');
  return t(tone === 'ok' ? 'swarmOut.home.place.free' : 'swarmOut.home.place.some');
}

function Honeycomb({ fleet }: { fleet: SwarmOutFleet }) {
  const { t } = useTranslation();
  const all = fleet.hives;
  const shown = all.length > MAX_CELLS ? all.slice(0, MAX_CELLS - 1) : all;
  const cells = shown.map((h) => {
    const p = placeOf(h, t), name = machineName(h);
    return { key: h.name, name, tone: p.tone as Tone, word: stateWord(h, p.tone, t), tip: [name, t(carrierLabelKey(h.carrier)), p.tip].join(' · ') };
  });
  const more = all.length - shown.length;
  if (more > 0) cells.push({ key: '+', name: `+${more}`, tone: 'unknown', word: t('swarmOut.home.place.more'), tip: all.slice(shown.length).map((h) => `${machineName(h)} · ${placeOf(h, t).tip}`).join('; ') });
  const rows = Math.ceil(cells.length / 2);
  return (
    <div className="sh-hexs" role="group" aria-label={t('swarmOut.board.fleetTitle')} data-testid="so-honeycomb"
      style={{ width: (cells.length > 2 ? 2.5 : cells.length) * W, height: (0.5 + 1.5 * rows) * R }}>
      {cells.map((c, i) => {
        const row = Math.floor(i / 2);
        return (
          <button key={c.key} type="button" className="sh-hex" data-tone={c.tone} data-name={c.name} data-testid="so-hex" title={c.tip} aria-label={c.tip}
            onClick={openSwarmOutSettings}
            style={{ width: W - GAP, height: 2 * R - GAP, left: (i % 2) * W + (row % 2) * (W / 2) + GAP / 2, top: row * 1.5 * R + GAP / 2 }}>
            <i aria-hidden style={{ animationDelay: `${(i * 0.8).toFixed(1)}s` }} />
            <b>{c.name}</b><span>{c.word}</span>
          </button>
        );
      })}
    </div>
  );
}

export function IdleHero({ fleet, last, now, tinted = true, onOpenRun, onOpenLocal, onReload }: {
  fleet: SwarmOutFleet | null;
  /** what finished last; null: nothing ever did, or it is not read yet */
  last: DonePiece | null;
  now: number;
  /** false while something waits for the person: that card is the page's tinted one */
  tinted?: boolean;
  onOpenRun: (r: SwarmOutRun, order?: string[]) => void; onOpenLocal: (id: string) => void; onReload: () => void;
}) {
  if (!last && !fleet?.hives.length) return null;
  return (
    <article className={`${tinted ? 'lk-focus' : 'lk-card'} sh-idle`} data-hue="good" data-testid="so-idle-hero">
      {fleet && fleet.hives.length > 0 && <Honeycomb fleet={fleet} />}
      {last && <Last key={last.key} last={last} now={now} onOpenRun={onOpenRun} onOpenLocal={onOpenLocal} onReload={onReload} />}
    </article>
  );
}

function Last({ last, now, onOpenRun, onOpenLocal, onReload }: {
  last: DonePiece; now: number; onOpenRun: (r: SwarmOutRun, order?: string[]) => void; onOpenLocal: (id: string) => void; onReload: () => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const task = taskOfDone(last);
  const title = useTaskTitle(task);
  const only = task.rows.length === 1 ? task.rows[0] : null;
  const order = task.rows.flatMap((x) => (x.run ? [x.run.dispatch_id] : []));
  const at = last.endAt > 0 ? clock(new Date(last.endAt).toISOString(), now) : '';
  const go = last.kind === 'local' ? () => onOpenLocal(last.key) : only?.run ? () => onOpenRun(only.run as SwarmOutRun, order) : null;
  return (
    <>
      <div className="sh-last" data-testid="so-idle-last">
        <small>{t('swarmOut.home.last.when', { at })}</small>
        <h3 title={title}>{title}</h3>
        <TaskTally task={task} />
        {only ? go && <Act icon="visibility" onClick={go} data-testid="so-idle-open">{t('swarmOut.home.last.open')}</Act>
          : <Act icon="format_list_numbered" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="so-idle-open">
            {open ? t('swarmOut.list.less') : t('swarmOut.home.last.list', { count: task.rows.length })}</Act>}
      </div>
      {open && <div className="sh-last-list"><TaskList task={task} now={now} onOpen={(r) => onOpenRun(r, order)} onReload={onReload} /></div>}
    </>
  );
}
