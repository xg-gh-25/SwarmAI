/**
 * The run pop-up's one sentence: who has the run now and whether the person has anything to
 * do (design docs/design/2026-12-27-hive-run-popup.md §4.1). One pure function over the run
 * and the session that answers for it; the table's rows in order, the first that holds.
 *
 * Nothing else in the pop-up says the state: why it stopped, how its session ended, what is
 * still missing and an answer on its way are parts of the second line.
 *
 * ``owner`` undefined: not read yet, or a backend without the route; the sentence then says
 * what the run alone tells. The words a Hive or a session wrote are data, quoted as
 * plain text (its markdown marks taken off).
 *
 * @exports runPopState, POP_TONE, DONE_ROWS
 */
import { liveWords } from './runNow';
import type { SwarmOutAsk, SwarmOutOpenRun, SwarmOutOwner, SwarmOutRun } from '../../services/swarmOut';
import { actionsOf, clock, DONE_STAGES, stageLabel, stageOf, waitingSince, waitsOnPerson } from './runReview';
import { endWord, isDiscarded, whyNotWords } from './stage';
import { agoText, durText } from './runText';
import { stateLabel } from './live';
import { TONE_VAR } from './tone';

type T = (key: string, o?: Record<string, unknown>) => string;

export type PopRow = 'cleanup' | 'done' | 'closed' | 'keep' | 'question' | 'yours' | 'stuck' | 'unreachable' | 'running'
  | 'ownerAsks' | 'nobody' | 'owner';
export type PopTone = 'you' | 'agent' | 'run' | 'ok' | 'off';

export const POP_TONE: Record<PopTone, string> = {
  you: TONE_VAR.attention, agent: 'var(--line-judge)', run: TONE_VAR.busy, ok: TONE_VAR.ok, off: 'var(--color-text-muted)',
};

export interface PopState {
  row: PopRow;
  tone: PopTone;
  /** its dot breathes: something is working on it right now */
  live: boolean;
  title: string;
  /** the second line, in parts */
  sub: { key: string; text: string }[];
  /** the button on the right: the session that answers for it */
  opensOwner: boolean;
}

/** The whys the first line already says. */
const SAID_WHYS = new Set(['judge', 'revert', 'ask_person', 'swarm_run']);
/** The whys that say something the session's own ending does not. */
const OWN_WHYS = new Set(['nothing_to_land', 'start_failed', 'no_session']);

/** Commits came back (or wait on the Hive) that are not on this machine's branch. */
function unlanded(r: SwarmOutRun): boolean {
  return r.settle?.code !== 'landed' && (r.result?.work.repos ?? []).some((x) => x.commits_total > 0);
}

/** A pipeline stage as what the Hive is doing ("writing code"); an unknown one by its name. */
function doing(t: T, stage: string): string {
  return t(`swarmOut.pop.doing.${stage.toLowerCase()}`, { defaultValue: stage.toUpperCase() });
}

/** What the session does next with the run. */
function nextOf(r: SwarmOutRun): string {
  const stage = stageOf(r);
  if (stage === 'stopped') return 'decide';
  if (r.why === 'revert') return 'revert';
  if (r.why === 'judge') return 'judge';
  if (stage === 'needs_answer') return 'answer';
  if (r.funnel?.current === 'judge') return 'judge';
  // reviewed (taken back), not on the branch yet: the merge is what is left
  return r.funnel?.current === 'land' ? 'land' : 'review';
}

/** A name put into a sentence reads as part of it: a capital where it opens one, a space
 *  between Chinese and Latin letters. */
const spaced = (s: string): string => `${s.charAt(0).toUpperCase()}${s.slice(1)}`.replace(/(\p{Script=Han})(?=[A-Za-z])/gu, '$1 ');

/** Quoted words without the bold and code marks around them (a name such as __init__ stays). */
const plain = (s: string): string => s.replace(/\*\*|`/g, '');

export function runPopState(t: T, { r, owner, waits, asks = [], now }: {
  r: SwarmOutOpenRun; owner: SwarmOutOwner | null | undefined;
  /** the run's own waits (runReview.waitsOf) */
  waits: SwarmOutAsk[]; asks?: SwarmOutAsk[]; now: number;
}): PopState {
  const p = (k: string, o?: Record<string, unknown>) => t(`swarmOut.pop.${k}`, o);
  const stage = stageOf(r);
  const yours = waitsOnPerson(r);
  const followed = typeof r.needs_person === 'boolean';
  const who = p(owner?.hub ? 'who.hub' : 'who.dispatcher');

  // ── the parts of the second line ──
  const end = r.end?.reason && r.end.reason !== 'completed' ? endWord(t, r) : null;
  const facts: PopState['sub'] = [];
  const why = r.why && stage !== 'closed' && !SAID_WHYS.has(r.why) && (!end || OWN_WHYS.has(r.why)) ? r.why : null;
  if (why) facts.push({ key: 'why', text: t(`swarmOut.review.why.${why}`, { defaultValue: why }) });
  if (end) facts.push({ key: 'end', text: end });
  if (r.state_reason === 'answer_sent' || r.state_reason === 'answer_refused' || r.state_reason === 'background') {
    facts.push({ key: 'reason', text: t(`swarmOut.review.stateReason.${r.state_reason}`) });
  }
  // the verdict and the merge are what the first line is about: only what it does not say
  if (r.settle?.why_not.includes('nothing_back') && !r.settle.settled && stage === 'stopped' && why !== 'nothing_to_land') {
    facts.push({ key: 'nothing-back', text: p('step.nothingBack') });
  }
  const held = (r.settle?.why_not ?? []).filter((w) => w === 'files' || w === 'lessons');
  const missing = held.length ? whyNotWords(t, { ...r, settle: { ...r.settle!, why_not: held } }) : [];
  if (missing.length) facts.push({ key: 'why-not', text: p('missing', { list: missing.join(t('swarmOut.sep.list')) }) });

  const since = Date.parse(waitingSince(r, asks) ?? '');
  const waited = Number.isNaN(since) ? null : { key: 'waited', text: p('waited', { dur: durText(t, (now - since) / 1000) }) };
  const out = (row: PopRow, tone: PopTone, title: string, sub: (PopState['sub'][number] | null)[], over: Partial<PopState> = {}): PopState =>
    ({ row, tone, live: false, title: spaced(title), sub: sub.filter((x): x is PopState['sub'][number] => !!x && !!x.text), opensOwner: false, ...over });

  // what the person's main command is about, for every row that waits on them
  const main = actionsOf(r).find((a) => a.primary) ?? actionsOf(r).find((a) => a.key === 'answer');
  const yoursTitle = main?.key === 'answer' || (main?.key === 'open_session' && r.state_reason === 'answer_refused') ? p('state.question')
    : main?.key === 'accept' ? p(main.variant === 'land' || main.variant === 'manual' ? 'state.land' : 'state.verdict')
      : stage === 'stopped' ? p('state.stopped') : stage === 'awaiting' ? p('state.verdict') : p('state.decide');
  const stuckNote = r.stuck ? { key: 'stuck', text: p('state.stuck') } : null;

  // 1
  if (yours && r.cleanup_soon) {
    return out('cleanup', 'you', p(unlanded(r) ? 'state.cleanupCommits' : 'state.cleanupResult'),
      [DONE_STAGES.includes(stage) ? null : { key: 'yours', text: r.funnel?.ask?.state === 'open' ? p('state.keep') : yoursTitle }, stuckNote, ...facts]);
  }
  // 2
  if (stage === 'accepted') {
    const at = clock(r.settle?.settled?.at ?? null, now);
    const judge = r.funnel?.gates.find((g) => g.key === 'judge' && g.state === 'done');
    const judged = clock(judge?.at ?? null, now);
    const by = r.why === 'swarm_run' ? t('swarmOut.review.handled')
      : judged && (judge?.by === 'agent' || judge?.by === 'person') ? p(`doneBy.${judge.by}`, { at: judged })
        : at ? p('doneBy.other', { at }) : '';
    return out('done', 'ok', p(r.settle?.code === 'landed' ? 'state.doneLanded' : 'state.done'), [{ key: 'by', text: by }, ...facts]);
  }
  if (stage === 'closed') {
    return out('closed', 'off', stageLabel('closed', r.why),
      [{ key: 'by', text: clock(r.settle?.settled?.at ?? null, now) }, ...(isDiscarded(r) ? [] : facts)]);
  }
  // 3
  if (r.funnel?.ask?.state === 'open') {
    const asked = Date.parse(r.funnel.ask.at ?? '');
    return out('keep', 'you', p('state.keep'),
      [Number.isNaN(asked) ? waited : { key: 'waited', text: p('waited', { dur: durText(t, (now - asked) / 1000) }) }, stuckNote, ...facts]);
  }
  // 4
  if (yours && waits.some((w) => { const ph = w.phase ?? (w.refused ? 'refused' : 'waiting'); return ph === 'waiting' || ph === 'refused'; })) {
    return out('question', 'you', p('state.question'), [waited, stuckNote, ...facts]);
  }
  // 5
  if (yours) return out('yours', 'you', yoursTitle, [stage === 'running' ? null : waited, stuckNote, ...facts]);
  // 6
  if (r.stuck) return out('stuck', 'agent', p('state.stuck'), [{ key: 'stuck', text: p('stuckSub') }, ...facts], { opensOwner: true });
  // 7
  if (r.state === 'unknown') {
    const odd = r.session_unknown || r.state_reason === 'hive_updating' ? { key: 'state', text: stateLabel(r) } : null;
    return out('unreachable', 'off', p('state.unreachable'), [odd, { key: 'last', text: p(followed ? 'lastRead' : 'lastReadAlone') }, ...facts]);
  }
  // 8
  if (stage === 'running') {
    const live = r.live_stage;
    const n = live?.stage ? live.stages.indexOf(live.stage) : -1;
    const title = !live?.stage ? p('state.running')
      : n < 0 ? p('state.runningStage', { stage: doing(t, live.stage) })
        : p('state.runningStep', { stage: doing(t, live.stage), n: n + 1, total: live.stages.length });
    const now_ = r.state === 'running' ? r.live_now : null;
    const words = now_?.text ? p('quote', { text: plain(now_.text) }) : liveWords(t, now_);
    return out('running', 'run', title, [words ? { key: 'now', text: [words, agoText(t, now_!.checked_at, now)].filter(Boolean).join(' · ') } : null, ...facts],
      { live: true });
  }
  // 9
  if (owner?.waiting_input) return out('ownerAsks', 'you', p('state.ownerAsks', { who }), [waited, ...facts], { opensOwner: true });
  // 10
  if (!followed) return out('nobody', 'off', p('state.nobody'), [{ key: 'here', text: p('nobodySub') }, ...facts]);
  // 11
  const what = p(`next.${nextOf(r)}`);
  const said = owner?.said ? { key: 'said', text: [p('said', { text: plain(owner.said) }), agoText(t, owner.said_at, now)].filter(Boolean).join(' · ') } : null;
  if (owner?.handed_over) {
    const next = nextOf(r);
    const handed = next === 'answer' || next === 'decide' ? p('handedFirst', { what }) : p('handedSub', { what: next === 'land' ? p('next.review') : what });
    return out('owner', 'agent', p('state.handedOver'), [said ?? { key: 'handed', text: handed }, ...facts], { live: owner.busy, opensOwner: true });
  }
  return out('owner', 'agent', p(owner?.busy ? 'state.busy' : 'state.idle', { who, what }), [said ?? waited, ...facts],
    { live: !!owner?.busy, opensOwner: true });
}
