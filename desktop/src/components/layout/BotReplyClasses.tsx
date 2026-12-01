/**
 * BotReplyClasses — a Bot page section: which replies the Bot may send itself (design
 * docs/design/2026-11-27-bots.md §6.3, B5; backend core/bots/ladder.py).
 *
 * The decisions here: is a class that sends automatically still right (Demote), and did
 * one of its replies go wrong (I recalled it / I edited it, which demotes its class at
 * once). Approving a proposed class is in the page's "waiting for you" section, next to
 * the proposal itself; a class row only says it waits there.
 *
 * Each class row: who, direct message or thread (and public), then the one reading that
 * matters: "Sends automatically" (the one thing that stands out), "waits for your
 * approval", or the run of unedited sends against what a proposal needs ("7 of 10 sent
 * unedited"). The last demotion's reason is shown under a class that had one, in the
 * person's language by its code (``why_code``), else in the backend's words.
 * The Bot's automatic replies follow, newest first, each with the two buttons.
 *
 * Every change goes through the caller-checked Bot routes (services/bots approveClass /
 * demoteClass, run by the page so its error line and refresh apply).
 *
 * @exports BotReplyClasses
 */
import { useTranslation } from 'react-i18next';
import { SectionLabel } from '../overlay';
import { fmtTs } from './overlayShell';
import type { AutoSend, DemoteWhy, ReplyClass } from '../../services/bots';

const muted = 'text-[var(--color-text-muted)]';
const LAST_SENDS = 5;

function ClassRow({ c, busy, onDemote }: {
  c: ReplyClass; busy: boolean; onDemote: (classId: string, why: DemoteWhy) => void;
}) {
  const { t } = useTranslation();
  const where = t(c.kind === 'dm' ? 'ui.BotReplyClasses.dm' : 'ui.BotReplyClasses.thread')
    + (c.public ? ` · ${t('ui.BotReplyClasses.public')}` : '');
  const demoted = c.last_change?.change === 'demoted' && !c.automatic ? c.last_change : null;
  return (
    <li className="flex flex-col gap-0.5" data-testid={`bot-class-${c.id}`}>
      <div className="flex items-baseline gap-3 text-body">
        <span className="w-40 shrink-0 truncate font-semibold" title={c.counterpart}>{c.who || c.counterpart}</span>
        <span className={`w-32 shrink-0 text-small ${muted}`}>{where}</span>
        <span className="flex-1 min-w-0 truncate" data-testid={`bot-class-state-${c.id}`}>
          {c.automatic ? (
            <span className="font-semibold text-[var(--color-primary)]">{t('ui.BotReplyClasses.automatic')}</span>
          ) : c.proposal ? (
            <span>{t('ui.BotReplyClasses.proposed')}</span>
          ) : (
            <span className={`tabular-nums ${muted}`}>{t('ui.BotReplyClasses.evidence', { n: c.unedited, of: c.needed })}</span>
          )}
        </span>
        {c.automatic && (
          <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid={`bot-class-demote-${c.id}`}
            onClick={() => onDemote(c.id, 'not wanted')}>{t('ui.BotReplyClasses.demote')}</button>
        )}
      </div>
      {demoted && (
        <span className={`text-small ${muted}`} data-testid={`bot-class-demoted-${c.id}`}>
          {t('ui.BotReplyClasses.demotedWhy', {
            // the reason by its code (routers/bots._WHY_CODES), else the backend's words
            why: demoted.why_code ? t(`ui.BotReplyClasses.why_${demoted.why_code}`, { defaultValue: demoted.why }) : demoted.why,
            time: fmtTs(demoted.at) })}
        </span>
      )}
    </li>
  );
}

function SendRow({ s, busy, onDemote }: {
  s: AutoSend; busy: boolean; onDemote: (classId: string, why: DemoteWhy, send: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <li className="flex items-baseline gap-3 text-body" data-testid={`bot-auto-send-${s.send}`}>
      <span className={`text-small tabular-nums w-32 shrink-0 ${muted}`}>{fmtTs(s.at)}</span>
      <span className="flex-1 min-w-0 truncate">{s.who}</span>
      <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid={`bot-auto-recalled-${s.send}`}
        onClick={() => onDemote(s.class, 'recalled', s.send)}>{t('ui.BotReplyClasses.recalled')}</button>
      <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid={`bot-auto-edited-${s.send}`}
        onClick={() => onDemote(s.class, 'edited', s.send)}>{t('ui.BotReplyClasses.edited')}</button>
    </li>
  );
}

export function BotReplyClasses({ classes, sends, busy, onDemote }: {
  classes: ReplyClass[] | undefined;
  sends: AutoSend[] | undefined;
  busy: boolean;
  onDemote: (classId: string, why: DemoteWhy, send?: string) => void;
}) {
  const { t } = useTranslation();
  const rows = classes ?? [];
  const automatic = new Set(rows.filter((c) => c.automatic).map((c) => c.id));
  // a reply whose class is no longer automatic has nothing left to demote
  const recent = (sends ?? []).filter((s) => automatic.has(s.class)).slice(0, LAST_SENDS);
  if (!rows.length) return null;
  return (
    <section className="flex flex-col gap-3" data-testid="bot-reply-classes">
      <SectionLabel>{t('ui.BotReplyClasses.title')}</SectionLabel>
      <ul className="flex flex-col gap-1.5">
        {rows.map((c) => <ClassRow key={c.id} c={c} busy={busy} onDemote={onDemote} />)}
      </ul>
      {recent.length > 0 && (
        <div className="flex flex-col gap-1.5" data-testid="bot-auto-sends">
          <span className={`text-small font-semibold ${muted}`}>{t('ui.BotReplyClasses.sentItself')}</span>
          <ul className="flex flex-col gap-1.5">
            {recent.map((s) => <SendRow key={s.send} s={s} busy={busy} onDemote={onDemote} />)}
          </ul>
        </div>
      )}
    </section>
  );
}
