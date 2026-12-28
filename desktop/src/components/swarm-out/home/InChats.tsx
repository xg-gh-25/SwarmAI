/**
 * InChats — the pipeline runs a chat on this machine drives now: which chat, the profile's own
 * stages with the one it is at, how long it has been there, and the way to that chat. They
 * count in the page's first line and at the nav's key (./homeModel ``chats``). A row opens the
 * run's card. The runs that stand still and are Swarm's to take on are one line that opens.
 *
 * Exports: InChats
 */
import { useId, useState, type Ref } from 'react';
import { useTranslation } from 'react-i18next';
import { useShortTitles } from '../../../pages/chat/shortTitle';
import type { PipelineRow } from '../../layout/pipelineRows';
import { durationText } from '../list/RunRow';
import { RunWay } from '../list/RunWay';
import { stageWord } from '../list/stageWord';

type Words = (key: string, o?: Record<string, unknown>) => string;

const minutesSince = (iso: string | null | undefined, now: number): number | null => {
  const at = Date.parse(iso ?? '');
  return Number.isNaN(at) ? null : Math.max(0, Math.floor((now - at) / 60_000));
};

/** "Build for 12 min, round 2": what is recorded of where it is, never a guess. */
function nowOf(t: Words, r: PipelineRow, now: number): string | null {
  if (!r.pipelineStage) return null;
  const min = minutesSince(r.timeline?.[r.pipelineStage]?.enteredAt, now);
  const round = r.stages?.find((s) => s.name === r.pipelineStage)?.attempts ?? 1;
  const stage = stageWord(t, r.pipelineStage);
  return [min == null ? t('swarmOut.home.chats.at', { stage }) : t('swarmOut.home.chats.atFor', { stage, dur: durationText(t as never, min) }),
    round > 1 ? t('swarmOut.home.chats.round', { n: round }) : ''].filter(Boolean).join(' · ');
}

const whyStill = (r: PipelineRow): 'idle' | 'stopped' | 'unlanded' =>
  (r.local?.pauseKind === 'idle' ? 'idle' : r.stage === 'awaiting' ? 'unlanded' : 'stopped');

function ChatRow({ r, chat, now, onOpen, onGo }: {
  r: PipelineRow; chat: string | null; now: number; onOpen: () => void; onGo: (() => void) | null;
}) {
  const { t } = useTranslation();
  const id = useId();
  const stages = (r.stages ?? []).map((s) => s.name);
  const said = nowOf(t, r, now);
  return (
    <div className="rl-item" data-state="run" data-testid="sh-chat-run" data-id={r.key}>
      <button type="button" className="rl-row" aria-haspopup="dialog" onClick={onOpen} title={r.title} aria-labelledby={`${id}t ${id}s`} aria-describedby={`${id}m`}>
        <span className="rl-no" aria-hidden><span className="material-symbols-outlined icon-xs">chat_bubble</span></span>
        <span className="rl-title" id={`${id}t`}><span className="rl-name">{r.title}</span></span>
        <span className="rl-says" id={`${id}s`}><span className="rl-state" data-state="run">
          <span className="material-symbols-outlined icon-sm" aria-hidden>play_circle</span>{t('swarmOut.list.state.run')}</span></span>
        <small className="rl-time">{durationText(t, minutesSince(r.createdAt, now))}</small>
        <span className="rl-more" id={`${id}m`}>
          {stages.length > 0 && <RunWay words={stages.map((s) => stageWord(t, s))} at={stages.indexOf(r.pipelineStage ?? '')} state="run" />}
          {said && <span className="rl-now" key={said} data-testid="sh-chat-now">{said}</span>}
        </span>
      </button>
      <p className="sh-chat-of">
        <span>{chat ? t('swarmOut.home.chats.chat', { title: chat }) : t('swarmOut.home.chats.someChat')}</span>
        {onGo && <button type="button" className="bt-link" onClick={onGo} data-testid="sh-chat-go">{t('swarmOut.home.chats.go')}</button>}
      </p>
    </div>
  );
}

export function InChats({ runs, still, now, onOpen, onGo, cardRef }: {
  runs: PipelineRow[]; still: PipelineRow[]; now: number;
  onOpen: (id: string) => void;
  /** go to the chat that drives the run */
  onGo: (r: PipelineRow) => void;
  cardRef?: Ref<HTMLElement>;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const names = useShortTitles(runs.flatMap((r) => (r.ownerSessionId ? [r.ownerSessionId] : [])));
  if (!runs.length && !still.length) return null;
  return (
    <article className="rl-card sh-chats" ref={cardRef} tabIndex={-1} data-testid="sh-chats">
      {runs.length > 0 && <header><h3>{t('swarmOut.home.chats.title')}</h3><small>{t('swarmOut.home.chats.what')}</small></header>}
      {runs.map((r) => (
        <ChatRow key={r.key} r={r} chat={(r.ownerSessionId && names[r.ownerSessionId]) || null} now={now} onOpen={() => onOpen(r.key)}
          onGo={r.ownerSessionId ? () => onGo(r) : null} />
      ))}
      {still.length > 0 && (
        <button type="button" className="rl-fold" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="sh-still">
          {t('swarmOut.home.chats.still', { count: still.length })}<span className="material-symbols-outlined icon-sm" aria-hidden>{open ? 'expand_less' : 'expand_more'}</span></button>
      )}
      {open && still.map((r) => (
        <button key={r.key} type="button" className="rl-done" data-off aria-haspopup="dialog" onClick={() => onOpen(r.key)} title={r.title} data-testid="sh-still-run" data-id={r.key}>
          <span className="material-symbols-outlined icon-sm" aria-hidden>pause</span>
          <span className="rl-name">{r.title}</span>
          <small>{[r.pipelineStage && stageWord(t, r.pipelineStage), t(`swarmOut.home.chats.why.${whyStill(r)}`)].filter(Boolean).join(' · ')}</small>
        </button>
      ))}
    </article>
  );
}
