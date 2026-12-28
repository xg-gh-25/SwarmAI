/**
 * InChats — the pipeline runs a chat on this machine drives now: a row each that opens the run's
 * card, with which chat, the profile's own stages and the one it is at, how long it has been
 * there; under it the way to that chat. They count in the page's first line and at the nav's key
 * (./homeModel ``chats``). The runs that stand still and are Swarm's to take on are one line that
 * opens.
 *
 * Exports: InChats
 */
import { useId, useState, type Ref } from 'react';
import { useTranslation } from 'react-i18next';
import { useShortTitles } from '../../../pages/chat/shortTitle';
import type { PipelineRow } from '../../layout/pipelineRows';
import { Chevron, Go, Open, Section, Tag } from '../../look';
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
    <div className="sh-chat" data-testid="sh-chat-run" data-id={r.key}>
      <button type="button" className="lk-row text-left" aria-haspopup="dialog" onClick={onOpen} title={r.title} aria-labelledby={`${id}t ${id}s`} aria-describedby={`${id}c ${id}d ${id}m`}>
        <span className="lk-say"><b id={`${id}t`} className="sh-name">{r.title}</b>
          <small id={`${id}c`}>{chat ? t('swarmOut.home.chats.chat', { title: chat }) : t('swarmOut.home.chats.someChat')}</small></span>
        <span id={`${id}s`} className="sh-chat-state"><Tag hue="run" icon="play_circle">{r.pipelineStage ? stageWord(t, r.pipelineStage) : t('swarmOut.list.state.run')}</Tag></span>
        <span className="sh-val sh-chat-time" id={`${id}d`}>{durationText(t, minutesSince(r.createdAt, now))}</span>
        <Chevron />
        <span className="sh-chat-way" data-state="run" id={`${id}m`}>
          {stages.length > 0 && <RunWay words={stages.map((s) => stageWord(t, s))} at={stages.indexOf(r.pipelineStage ?? '')} state="run" />}
          {said && <span className="sh-chat-now" key={said} data-testid="sh-chat-now">{said}</span>}
        </span>
      </button>
      {onGo && <Go onClick={onGo} data-testid="sh-chat-go">{t('swarmOut.home.chats.go')}</Go>}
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
    <section className="sh-chats" ref={cardRef} tabIndex={-1} data-testid="sh-chats">
      <Section icon="chat" hue={2} title={t('swarmOut.home.chats.title')} count={runs.length || undefined} />
      <div className="lk-card lk-rows">
        {runs.map((r) => (
          <ChatRow key={r.key} r={r} chat={(r.ownerSessionId && names[r.ownerSessionId]) || null} now={now} onOpen={() => onOpen(r.key)}
            onGo={r.ownerSessionId ? () => onGo(r) : null} />
        ))}
        {still.length > 0 && (
          <Open open={open} onToggle={() => setOpen(!open)} buttonTestid="sh-still"
            row={<span className="lk-say"><small>{t('swarmOut.home.chats.still', { count: still.length })}</small></span>}>
            {still.map((r) => (
              <button key={r.key} type="button" className="lk-row text-left" aria-haspopup="dialog" onClick={() => onOpen(r.key)} title={r.title} data-testid="sh-still-run" data-id={r.key}>
                <span className="lk-say"><span className="sh-name">{r.title}</span>
                  <small>{[r.pipelineStage && stageWord(t, r.pipelineStage), t(`swarmOut.home.chats.why.${whyStill(r)}`)].filter(Boolean).join(' · ')}</small></span>
                <Chevron />
              </button>
            ))}
          </Open>
        )}
      </div>
    </section>
  );
}
