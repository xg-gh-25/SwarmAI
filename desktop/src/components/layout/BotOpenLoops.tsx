/**
 * BotOpenLoops — a Bot page section: what you promised and what you wait for (design
 * docs/design/2026-11-27-bots.md §8.2 C; backend core/bots/loops.py).
 *
 * Two short lists, oldest first. Each row answers "who, what, by when, how long", with a
 * Close for a loop that is done or no longer needed. The one thing that stands out is a
 * due date that has come (error colour); everything else is plain text.
 *
 * Closing goes through the caller-checked Bot route (services/bots closeLoop, run by the
 * page so its error line and refresh apply). Nothing here writes the ledger.
 *
 * @exports BotOpenLoops
 */
import { useTranslation } from 'react-i18next';
import { SectionLabel, Hint } from '../overlay';
import type { OpenLoop } from '../../services/bots';

const muted = 'text-[var(--color-text-muted)]';
const DAY_MS = 86_400_000;

/** YYYY-MM-DD of *ms* in local time (the person's day, as the backend's reminders use). */
function localDay(ms: number): string {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function LoopRow({ loop, now, busy, onClose }: {
  loop: OpenLoop; now: number; busy: boolean; onClose: (item: string) => void;
}) {
  const { t } = useTranslation();
  const since = Date.parse(loop.since);
  const days = Number.isNaN(since) ? null : Math.max(0, Math.floor((now - since) / DAY_MS));
  const dueCame = !!loop.due && loop.due <= localDay(now);
  return (
    <li className="flex items-baseline gap-3 text-body" data-testid={`bot-loop-${loop.item}`}>
      <span className="w-28 shrink-0 truncate font-semibold" title={loop.to}>{loop.to_name || loop.to || t('ui.BotOpenLoops.someone')}</span>
      <span className="flex-1 min-w-0 truncate" title={loop.title}>{loop.what}</span>
      {loop.due && (
        <span className={`text-small tabular-nums ${dueCame ? 'text-[var(--color-status-error)] font-semibold' : muted}`}
          data-testid={`bot-loop-due-${loop.item}`}>{t('ui.BotOpenLoops.due', { date: loop.due })}</span>
      )}
      {days !== null && (
        <span className={`text-small tabular-nums w-16 text-right ${muted}`} data-testid={`bot-loop-age-${loop.item}`}>
          {days === 0 ? t('ui.BotOpenLoops.today') : t('ui.BotOpenLoops.age', { count: days })}
        </span>
      )}
      <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid={`bot-loop-close-${loop.item}`}
        onClick={() => onClose(loop.item)}>{t('ui.BotOpenLoops.close')}</button>
    </li>
  );
}

function LoopList({ title, loops, testid, now, busy, onClose }: {
  title: string; loops: OpenLoop[]; testid: string; now: number; busy: boolean; onClose: (item: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col gap-1.5" data-testid={testid}>
      <span className={`text-small font-semibold ${muted}`}>{title}</span>
      {loops.length === 0 ? <Hint>{t('ui.BotOpenLoops.none')}</Hint> : (
        <ul className="flex flex-col gap-1.5">
          {loops.map((l) => <LoopRow key={l.item} loop={l} now={now} busy={busy} onClose={onClose} />)}
        </ul>
      )}
    </div>
  );
}

export function BotOpenLoops({ loops, busy, onClose, now = Date.now() }: {
  loops: { promised: OpenLoop[]; waiting: OpenLoop[] } | undefined;
  busy: boolean;
  onClose: (item: string) => void;
  now?: number;
}) {
  const { t } = useTranslation();
  const promised = loops?.promised ?? [];
  const waiting = loops?.waiting ?? [];
  if (!promised.length && !waiting.length) return null;
  return (
    <section className="flex flex-col gap-3" data-testid="bot-open-loops">
      <SectionLabel>{t('ui.BotOpenLoops.title')}</SectionLabel>
      <LoopList title={t('ui.BotOpenLoops.promised')} loops={promised} testid="bot-loops-promised"
        now={now} busy={busy} onClose={onClose} />
      <LoopList title={t('ui.BotOpenLoops.waiting')} loops={waiting} testid="bot-loops-waiting"
        now={now} busy={busy} onClose={onClose} />
    </section>
  );
}
