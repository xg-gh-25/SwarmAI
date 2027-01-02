/**
 * turnZones — the first level of a chat turn (chat turn spec v6,
 * Knowledge/Designs/2026-10-19-chat-turn-display-spec.md), and the tool strips inside it.
 *
 * `turnZones(view, isStreaming)` lays `deriveTurnView`'s units out as the zones the
 * turn reads in: THOUGHTS → restatement → WORKED → … → RESULT, with a pipeline part
 * (`pipelineStart` divider + one zone per started stage / gate) when the turn ran a
 * pipeline. ONE rule decides the first level, for a chat turn and for the work before a
 * run alike: a question / permission, an unrecovered final failure and the
 * pipeline divider close the current phase. The text the agent wrote between calls
 * stays in the phase, in stream order, as written; so does a thought. What it said for a
 * question / permission stands on the first level right above it (`saidFor`): a phase
 * folds, and the person answers from those words.
 *
 * Zone kinds:
 * - `thinking`      — the thoughts before anything was written or called (the receipt).
 * - `text`          — the restatement (before the first call), text with no phase open
 *                     (after a question, before any call), what was said for a card, or
 *                     the answer; `result` marks
 *                     the final answer of a turn that had calls, once it has ended.
 * - `phase`         — one WORKING / WORKED group: calls, thoughts and the text between
 *                     them, in stream order.
 * - `needs`         — a question / permission, in place.
 * - `failure`       — the turn's final call failed and nothing followed it.
 * - `pipelineStart` — `Pipeline started · <profile>`; everything after it is stage zones.
 * - `stage`         — one per started stage (a re-run is the same zone, `rounds` > 1);
 *                     its `body` holds the phases, notes and needs of that stage.
 * - `gate`          — a gate's verdict row; `earlier` lists the verdicts of its earlier rounds.
 * - `stopped`       — the user stopped the turn (`byUser`), or it ended on a call that
 *                     did not finish (`unfinished`); `receipt` (backend turn_stop): the
 *                     calls the Stop found running and how background agents ended.
 *
 * Ids come from ordinals that survive appending and the stream-end reconcile (thought
 * ordinal, text ordinal, process segment id, stage name), so while a turn streams the
 * zone list only grows: no id already shown changes, moves or goes. Work before the
 * first stage row stays where it first appeared (below the divider, or in the stage a
 * resumed run announced). One known exception: a turn that ends before the plan's last
 * stage moves its final answer out of the last stage's body to the RESULT, once, at the
 * end (while streaming it cannot be told from a note the next stage follows).
 *
 * RESULT marks one text: the first text after the turn's last call, once the turn has
 * ended — not when a question / permission still waits after it, and not
 * in a turn that stopped.
 *
 * Strips: `stripView` is what one call's strip says (the tool's own name and its object,
 * from the backend display object, else the summary); `mergeStrips` merges adjacent
 * calls of one tool with identical input, or adjacent Read / Grep / Glob.
 *
 * @exports turnZones, stripView, mergeStrips, zoneStats, phaseSegments, Zone, PhaseMember, PhaseText, PhaseSegment, StripView, StripItem
 */
import type { InterruptBlock, ProcessUnit, ThoughtUnit, ToolStep, TurnUnit, TurnView } from './turnView';
import { displayCommand, isGateStage, isUnanswered, toolCall } from './turnView';
import { stripInnerWrappers } from './commandWrappers';
import type { PipelineDocRef, PipelineStageContent, SwarmOutDispatchContent, SwarmOutPlanContent, SwarmRunContent, ToolUseContent, TurnProductContent, TurnStopContent } from '../../types';

/** What the agent wrote between calls, in the phase, where it was written. */
export interface PhaseText { kind: 'text'; text: string; textOrdinal: number }

export type PhaseMember = ProcessUnit | ThoughtUnit | PhaseText;

export interface StageZone {
  kind: 'stage';
  id: string;
  stage: string;
  status: 'running' | 'done' | 'skipped';
  rounds: number;
  /** The stage now running, while the turn streams. */
  live: boolean;
  /** The stage that follows it in the plan (shown on the live one). */
  next: string | null;
  /** The turn ended while this stage was still running. */
  stoppedHere: boolean;
  /** The turn just ended and is still settling: this was the live stage, and it keeps
   *  its place and stays open until the whole ending lands in one frame. */
  held?: boolean;
  /** ISO times from the backend rows (the latest round's start, its end). */
  startedAt?: string;
  endedAt?: string;
  /** What the completed stage produced: its one-line summary and its documents. */
  summary?: string | null;
  docs?: PipelineDocRef[];
  body: Zone[];
}

export type Zone =
  | { kind: 'thinking'; id: string; thoughts: ThoughtUnit[]; live: boolean }
  | { kind: 'text'; id: string; text: string; role: 'restatement' | 'note' | 'answer'; result: boolean;
    /** turnView's `resumed` note: a line of the app's, drawn in the UI language */
    resumed?: true;
    /** said for the card right below it: read before answering, so never dimmed */
    forCard?: true }
  | { kind: 'phase'; id: string; members: PhaseMember[]; live: boolean; held?: boolean }
  | { kind: 'needs'; id: string; block: InterruptBlock }
  /** Files written and remote actions done by the calls just before it (§3.1). */
  | { kind: 'products'; id: string; blocks: TurnProductContent[] }
  /** A Swarm Out dispatch card (core/swarm_out_card), a Swarm Run's or a dispatch plan's
   *  card (core/swarm_out_plan_card): first level, ends the open work. */
  | { kind: 'dispatch'; id: string; block: SwarmOutDispatchContent | SwarmRunContent | SwarmOutPlanContent }
  | { kind: 'failure'; id: string; step: ToolStep }
  | { kind: 'pipelineStart'; id: string; profile: string | null }
  | { kind: 'stageResult'; id: string; block: PipelineStageContent }
  | StageZone
  | { kind: 'gate'; id: string; stage: string; verdict: string; earlier: string[] }
  | { kind: 'stopped'; id: string; byUser: boolean; unfinished: boolean;
      /** The backend's reason (turn_notice), when it restarted the process or a
       *  newer message took over; absent = the reason is not known. */
      notice?: { reason: string; cause?: string };
      /** The stop receipt (turn_stop): the calls the Stop found running and the
       *  background agents it ended. Each call keeps its own strip in place
       *  (marked stopped); the receipt says it in one line. */
      receipt?: StopReceiptView };

/** What the Stopped zone sums up after "Stopped by you". */
export type StopReceiptView = Omit<TurnStopContent, 'type'>;

const firstIndex = (u: TurnUnit): number => (u.kind === 'process' ? (u.steps[0]?.index ?? -1) : u.index);

/** A phase cut at the text the agent wrote: the members before the first text, then
 *  one segment per text — the text and the calls / thoughts after it, up to the next. */
export interface PhaseSegment { note: PhaseText; members: PhaseMember[] }
export function phaseSegments(members: PhaseMember[]): { lead: PhaseMember[]; segments: PhaseSegment[] } {
  const lead: PhaseMember[] = [];
  const segments: PhaseSegment[] = [];
  for (const m of members) {
    if (m.kind === 'text') segments.push({ note: m, members: [] });
    else (segments.length ? segments[segments.length - 1].members : lead).push(m);
  }
  return { lead, segments };
}

/** A phase's id: its first member's ordinal key. */
const memberKey = (m: PhaseMember) => (m.kind === 'thought' ? `th-${m.ordinal}` : m.kind === 'text' ? `tx-${m.textOrdinal}` : m.id);

/** A completed stage row's documents (`docs`, else the older single `doc`). */
export function stageDocs(row: PipelineStageContent): PipelineDocRef[] {
  if (row.docs?.length) return row.docs;
  return row.doc ? [row.doc] : [];
}

/** The words an approval's call carries for the person: a Bash call's `description` (the
 *  gate puts it beside what the card shows). Another tool's `description` is its own input. */
function callWords(block: InterruptBlock): string {
  if (block.type !== 'cmd_permission_request' || !['Bash', 'approved_change'].includes(block.toolName)) return '';
  const words = block.toolInput?.description;
  return typeof words === 'string' ? words.trim() : '';
}

/** A unit as the zones lay it out: a card brings what was said for it, and a text that
 *  already stands on the first level is marked as said for the card below it. */
type LaidUnit = TurnUnit & { said?: { text: string; textOrdinal: number }; forCard?: true };

/** Whether the text at *i* is in a phase (`layOut`'s rule): work stands before it, with
 *  nothing between that ends the phase. */
function inPhase(units: LaidUnit[], i: number): boolean {
  let thought = false;
  for (let j = i - 1; j >= 0; j -= 1) {
    const u = units[j];
    if (u.kind === 'process') return !u.unrecoveredFailure || thought;
    if (u.kind === 'thought') thought = true;
    else if (u.kind !== 'note' && u.kind !== 'outcome') return thought && units.slice(0, j).some((x) => x.kind === 'process');
  }
  return false;
}

/**
 * Gives every card the agent's last words before it: the text goes with the card, wherever
 * the card is laid out (after a file, in a later stage, in a turn that ended on it). Not a
 * text it thought on after: that was about other work. A text already on the first level
 * stays where it is, only marked: what is shown never moves.
 */
function withWhatWasSaid(all: TurnUnit[]): LaidUnit[] {
  const units: LaidUnit[] = [...all];
  for (let c = 0; c < units.length; c += 1) {
    const card = units[c];
    if (card.kind !== 'interrupt') continue;
    let i = c - 1;
    while (i >= 0 && !['thought', 'interrupt', 'note', 'outcome'].includes(units[i].kind)) i -= 1;
    const text = units[i];
    if (!text || (text.kind !== 'note' && text.kind !== 'outcome') || (text.kind === 'note' && text.resumed)) continue;
    if (i === c - 1 || inPhase(units, i)) {
      units[c] = { ...card, said: { text: text.text, textOrdinal: text.textOrdinal } };
      units.splice(i, 1);
      c -= 1;
    } else {
      units[i] = { ...text, forCard: true };
    }
  }
  return units;
}

/**
 * What stands right above a card: the agent's text for it (`withWhatWasSaid`), then the
 * words of the asking call. The second is there because a model may return what it writes
 * before a call as a thought, which nothing tells from its reasoning.
 */
function saidFor(card: Extract<LaidUnit, { kind: 'interrupt' }>): Zone[] {
  const { block, said } = card;
  const note = (id: string, text: string): Zone => ({ kind: 'text', id, text, role: 'note', result: false, forCard: true });
  const words = callWords(block);
  return [
    ...(said ? [note(`tx-${said.textOrdinal}`, said.text)] : []),
    ...(words && !said?.text.includes(words) ? [note(`say-${block.type === 'cmd_permission_request' ? block.requestId : card.index}`, words)] : []),
  ];
}

/**
 * Lays one run of units out as zones (the chat part, or one stage's body): needs and
 * failures close the open phase; calls, thoughts and the text written between calls
 * join it, in stream order. While the turn streams, the latest text after a call
 * joins it too (it cannot be told from a note yet); once the turn ended, the text
 * after the last call is the answer, on the first level.
 */
function layOut(units: LaidUnit[], hasCalls: boolean, resultOrdinal: number | null, restatementAllowed: boolean, isStreaming = false): Zone[] {
  const out: Zone[] = [];
  let phase: Extract<Zone, { kind: 'phase' }> | null = null;
  let seenCall = false;
  const close = () => { phase = null; };
  for (const u of units) {
    if (u.kind === 'process') {
      seenCall = true;
      if (!phase) { phase = { kind: 'phase', id: `ph-${memberKey(u)}`, members: [], live: false }; out.push(phase); }
      phase.members.push(u);
      if (u.unrecoveredFailure) {
        close();
        out.push({ kind: 'failure', id: `fail-${u.unrecoveredFailure.block.id}`, step: u.unrecoveredFailure });
      }
      continue;
    }
    if (u.kind === 'thought') {
      if (!phase) { phase = { kind: 'phase', id: `ph-${memberKey(u)}`, members: [], live: false }; out.push(phase); }
      phase.members.push(u);
      continue;
    }
    if (u.kind === 'interrupt') {
      close();
      out.push(...saidFor(u), { kind: 'needs', id: `i-${u.index}`, block: u.block });
      continue;
    }
    if (u.kind === 'products') {
      // What the work just made: first level, ending the open work like a question
      // (design 2026-10-26-session-products.md §3.1). Keyed by its first call, which
      // never changes while more products of the same run of calls join it.
      close();
      out.push({ kind: 'products', id: `pr-${u.blocks[0].toolUseId}`, blocks: u.blocks });
      continue;
    }
    if (u.kind === 'dispatch') {
      close();
      // keyed by what the backend assigned (a plan card's cardId), never by its content
      // index, which the stream-end reconcile shifts: the card stays mounted
      out.push({ kind: 'dispatch', block: u.block,
        id: u.block.type === 'swarm_run' ? `sr-${u.block.runId}`
          : u.block.type === 'swarm_out_plan' ? `sp-${u.block.cardId}` : `so-${u.block.dispatchId ?? u.index}` });
      continue;
    }
    if (u.kind === 'stage') continue; // the caller splits on stage rows
    if (u.kind === 'stageResult') {
      close();
      out.push({ kind: 'stageResult', id: `sr-${u.block.stage}-${u.index}`, block: u.block });
      continue;
    }
    if (u.kind === 'note' && u.resumed) {
      close();
      out.push({ kind: 'text', id: `tx-${u.textOrdinal}`, text: '', role: 'note', result: false, resumed: true });
      continue;
    }
    // note / outcome. Text written after a call stays in the open phase.
    if (phase && seenCall && (u.kind !== 'outcome' || isStreaming)) {
      (phase as Extract<Zone, { kind: 'phase' }>).members.push({ kind: 'text', text: u.text, textOrdinal: u.textOrdinal });
      continue;
    }
    close();
    const restatement = restatementAllowed && !seenCall && !out.some((z) => z.kind === 'text');
    const answer = u.kind === 'outcome';
    out.push({
      kind: 'text',
      id: `tx-${u.textOrdinal}`,
      text: u.text,
      role: restatement && !(answer && !hasCalls) ? 'restatement' : answer ? 'answer' : 'note',
      result: answer && u.textOrdinal === resultOrdinal,
      ...(u.forCard ? { forCard: true as const } : {}),
    });
  }
  return out;
}

/** Marks the last zone of a zone list live when it is a phase, looking into a live stage. */
function markLive(zones: Zone[], isStreaming: boolean): void {
  if (!isStreaming) return;
  const last = zones[zones.length - 1];
  if (!last) return;
  if (last.kind === 'phase') last.live = true;
  if (last.kind === 'stage' && last.live) markLive(last.body, true);
}

/** The zone markLive marked a moment ago, while the turn settles: it stays open in
 *  place (its own fold timer is not consulted) so the fold, the RESULT and the
 *  ending cards all land together when the settle window closes. Idempotent. */
function markHeld(zones: Zone[]): void {
  const last = zones[zones.length - 1];
  if (!last) return;
  if (last.kind === 'phase') last.held = true;
  if (last.kind === 'stage' && last.held) markHeld(last.body);
}

/**
 * `hold` (default: `isStreaming`) keeps the streaming LAYOUT for the settle window
 * after the turn ends: the answer stays where it streamed and nothing is judged
 * ended yet (RESULT, Stopped, stopped-at). Liveness still follows `isStreaming`, so
 * WORKING reads Worked at once; only the moves wait, and then happen in one frame.
 */
export function turnZones(view: TurnView, isStreaming: boolean, hold: boolean = isStreaming, continued = false): Zone[] {
  const units = withWhatWasSaid(view.units);
  const hasCalls = units.some((u) => u.kind === 'process' && u.steps.length > 0);
  const zones: Zone[] = [];

  // The turn ended on a call that never finished. Without the user's Stop marker this
  // is only judged where the turn kept results (older history has none at all).
  const hasResults = units.some((u) => u.kind === 'process' && u.steps.some((s) => s.resultIndex !== undefined));
  // A call started before a backend turn_notice was lost by that restart / hand-over:
  // the notice accounts for it, so it alone does not make the turn "stopped".
  const notice = view.notice;
  const lost = (s: ToolStep) => !!notice && s.index < notice.index;
  const unfinished = !hold && units.some((u) => u.kind === 'process' && u.steps.some((s) => s.status === 'unknown' && !lost(s)));
  // the notice ended the turn: a hand-over, or a restart with nothing after it
  const lastIndex = Math.max(-1, ...units.map((u) => (u.kind === 'process' ? (u.steps[u.steps.length - 1]?.index ?? -1) : firstIndex(u))));
  const noticeEnds = !hold && !!notice && !unfinished
    && (notice.reason === 'superseded' || lastIndex < notice.index);
  // a segment a steer continued (chat-steer frontend §7) is not the turn's end:
  // nothing in it is judged stopped and it has no RESULT
  const stopped = !continued && (!!view.stoppedMarker || (unfinished && hasResults) || noticeEnds);

  // RESULT: the first text after the last call, once the turn ended, with nothing still
  // waiting for the user after it, in a turn that did not stop.
  let resultOrdinal: number | null = null;
  if (hasCalls && !hold && !stopped && !continued) {
    const first = units.find((u): u is Extract<LaidUnit, { kind: 'outcome' }> => u.kind === 'outcome');
    const waits = first && units.some((u) => u.kind === 'interrupt' && u.index > first.index && isUnanswered(u.block));
    if (first && !waits) resultOrdinal = first.textOrdinal;
  }

  // THINKING: the thoughts before anything was written or called.
  let lead = 0;
  while (lead < units.length && units[lead].kind === 'thought') lead += 1;
  if (lead > 0) {
    const thoughts = units.slice(0, lead) as ThoughtUnit[];
    zones.push({ kind: 'thinking', id: 'thinking', thoughts, live: isStreaming && lead === units.length && thoughts[lead - 1].live });
  }
  const rest = units.slice(lead);

  // The chat part: everything before the run's first block. A call that straddles it
  // (the run block arrives while `pipeline_v1.py create` runs) is split at the block.
  const start = view.pipelineStart?.index;
  const chat: LaidUnit[] = [];
  const pipe: LaidUnit[] = [];
  for (const u of rest) {
    if (start === undefined) { chat.push(u); continue; }
    if (u.kind === 'process') {
      const before = u.steps.filter((s) => s.index < start);
      const after = u.steps.filter((s) => s.index >= start);
      if (before.length) chat.push(after.length ? { ...u, steps: before, unrecoveredFailure: undefined } : u);
      if (after.length) pipe.push(before.length ? { ...u, id: `${u.id}-p`, steps: after } : u);
      continue;
    }
    (firstIndex(u) < start ? chat : pipe).push(u);
  }
  zones.push(...layOut(chat, hasCalls, resultOrdinal, !view.midWork, hold));

  if (start !== undefined) {
    zones.push({ kind: 'pipelineStart', id: 'pipeline-start', profile: view.pipelineStart?.profile ?? view.run?.profile ?? null });
    zones.push(...pipelineZones(pipe, view, hasCalls, isStreaming, resultOrdinal, hold));
  }

  if (stopped) {
    zones.push({ kind: 'stopped', id: 'stopped', byUser: !!view.stoppedMarker, unfinished,
      ...(noticeEnds && notice ? { notice: { reason: notice.reason, cause: notice.cause } } : {}),
      ...(view.stopReceipt ? { receipt: receiptView(view.stopReceipt) } : {}) });
  } else if (view.stopReceipt && view.stopReceipt.turn === false && !hold) {
    // background agents stopped after this turn ended: said at its end, its RESULT kept
    zones.push({ kind: 'stopped', id: 'stopped', byUser: true, unfinished: false, receipt: receiptView(view.stopReceipt) });
  }
  markLive(zones, isStreaming);
  if (hold && !isStreaming) markHeld(zones);
  return zones;
}

function receiptView(r: TurnStopContent): StopReceiptView {
  return { at: r.at, calls: r.calls ?? [], agents: r.agents ?? [], ...(r.omitted ? { omitted: r.omitted } : {}) };
}

function pipelineZones(units: LaidUnit[], view: TurnView, hasCalls: boolean, isStreaming: boolean, resultOrdinal: number | null, hold: boolean = isStreaming): Zone[] {
  const out: Zone[] = [];
  const stages = new Map<string, StageZone>();
  const gates = new Map<string, Extract<Zone, { kind: 'gate' }>>();
  const plan = (view.run?.stages ?? []).filter((s) => !isGateStage(s));
  let current: StageZone | null = null;
  const bodyUnits = new Map<StageZone, LaidUnit[]>();
  // The work before the first stage row. A resumed run announces its stage in progress
  // (pipelineStart.current): that work is the stage's, so the stage opens at once. A
  // fresh run's work stands below the divider, before the first stage, for good.
  const held: LaidUnit[] = [];
  const flushHeld = () => {
    if (held.length) { out.push(...layOut(held, hasCalls, resultOrdinal, false, hold)); held.length = 0; }
  };

  const openStage = (stage: string, row?: PipelineStageContent): StageZone => {
    let z = stages.get(stage);
    if (!z) {
      z = { kind: 'stage', id: `stage-${stage}`, stage, status: 'running', rounds: 1, live: false, next: null, stoppedHere: false, body: [] };
      flushHeld();
      stages.set(stage, z);
      bodyUnits.set(z, []);
      out.push(z);
    } else if (row && row.status === 'in_progress' && z.status !== 'running') {
      z.rounds += 1; // the same stage again: same zone, next round
      z.status = 'running';
      z.endedAt = undefined;
    }
    if (row) {
      if (row.status === 'in_progress') { z.status = 'running'; z.startedAt = row.at; }
      else {
        z.status = row.status === 'skipped' ? 'skipped' : 'done'; z.endedAt = row.at;
        z.summary = row.summary ?? null;
        z.docs = stageDocs(row);
      }
      const at = plan.indexOf(stage);
      z.next = row.next ?? (at >= 0 ? plan[at + 1] ?? null : null);
    }
    return z;
  };

  const resumed = view.pipelineStart?.current;
  if (resumed && !isGateStage(resumed)) current = openStage(resumed);

  for (const u of units) {
    if (u.kind === 'stage') {
      const { stage } = u.block;
      if (isGateStage(stage)) {
        const verdict = u.block.gate?.verdict ?? (u.block.status === 'completed' ? 'PASS' : '');
        const g = gates.get(stage);
        if (!g) {
          const zone = { kind: 'gate' as const, id: `gate-${stage}`, stage, verdict, earlier: [] as string[] };
          gates.set(stage, zone);
          out.push(zone);
        } else if (verdict) {
          if (g.verdict) g.earlier.push(g.verdict);
          g.verdict = verdict;
        }
        continue;
      }
      current = openStage(stage, u.block);
      continue;
    }
    // The answer goes outside the stages once the plan is through (or the turn ended);
    // while a stage may still follow, text the agent writes stays in the stage it
    // follows, so it never moves out and back in mid-stream.
    if (u.kind === 'outcome') {
      const planDone = !!current && current.status !== 'running' && (plan.length === 0 || plan[plan.length - 1] === current.stage);
      if (!current || planDone || !hold) { flushHeld(); out.push(...layOut([u], hasCalls, resultOrdinal, false)); continue; }
    }
    if (current) bodyUnits.get(current)!.push(u);
    else held.push(u);
  }

  flushHeld();

  // While the turn streams, the stage that took the latest work is live — open, with
  // its `next:` — even when its row already says done (the work between two stages, e.g.
  // a gate's skeptic after PLAN, or text after DELIVER): its mark stays ✓. A turn that
  // ended inside a running stage says `Stopped at X`.
  const last = current;
  for (const z of stages.values()) {
    z.body = layOut(bodyUnits.get(z) ?? [], hasCalls, resultOrdinal, false, hold);
    if (z === last) {
      if (isStreaming) { z.live = true; markLive(z.body, true); }
      else if (hold) { z.held = true; markHeld(z.body); }
      else if (z.status === 'running') z.stoppedHere = true;
    }
    if (!z.live) z.next = null;
  }
  return out;
}

/** A zone's counts for its header: calls (with the sub-agents' calls), Bash commands. */
export function zoneStats(members: PhaseMember[] | Zone[]): { steps: number; commands: number; thoughts: number } {
  let steps = 0;
  let commands = 0;
  let thoughts = 0;
  const visit = (s: ToolStep) => {
    steps += 1;
    if (s.block.name === 'Bash') commands += 1;
    s.children?.forEach(visit);
  };
  const walk = (m: PhaseMember | Zone) => {
    if (m.kind === 'process') m.steps.forEach(visit);
    else if (m.kind === 'thought') thoughts += 1;
    else if (m.kind === 'phase') m.members.forEach(walk);
    else if (m.kind === 'stage') m.body.forEach(walk);
  };
  (members as Array<PhaseMember | Zone>).forEach(walk);
  return { steps, commands, thoughts };
}

// ── Strips ───────────────────────────────────────────────────────────────────

export interface StripView {
  /** The tool's own name (MCP prefix dropped). */
  tool: string;
  /** What the strip shows: setup removed, heredoc cut, ids shortened. */
  object: string;
  /** The whole object (the hover). */
  full: string;
  /** A path object, split: the directory (home as ~) and the file name. */
  dir?: string;
  file?: string;
  /** Equal for calls with identical input. */
  mergeKey: string;
}

const PATH_TOOLS = new Set(['Read', 'Edit', 'Write', 'MultiEdit', 'NotebookEdit']);
const HOME = /^\/(?:Users|home)\/[^/\s]+\//;
const UUID = /\b([0-9a-f]{8})-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi;
const LONG_HEX = /\b([0-9a-f]{8})[0-9a-f]{8,}\b/gi;
const HEREDOC = /<<-?\s*(['"]?)([A-Za-z_][\w-]*)\1/;
const cache = new WeakMap<object, StripView>();

const shortIds = (s: string) => s.replace(UUID, '$1').replace(LONG_HEX, '$1');

/** `env [-i] A=1 B=2 ` or plain `A=1 ` in front of a command (not `f=$(…)`: that is code). */
const ENV_PREFIX = /^\s*(?:env(?:\s+-i)?\s+)?(?:[A-Za-z_][A-Za-z0-9_]*=(?:"[^"$`]*"|'[^']*'|[^\s;&|$`'"]*)\s+)+(?=[^\s;&|=])/;
/** An interpreter given by absolute path (`/x/.venv/bin/python`) — the row shows its name. */
const ABS_BIN = /(^|\s)~?\/\S*\/bin\/([\w.+-]+)(?=\s|$)/g;
/** A home path anywhere in the command. */
const HOME_ANY = /(^|[\s='"(])\/(?:Users|home)\/[^/\s]+\//g;
/** An interpreter reading its program from stdin: `python3 -I -`, `node -`, `bash -s`. */
const STDIN_PROG = /(?:^|\s)((?:python3?|node|bash|sh|ruby|perl)(?:\s+-[A-Za-z]+)*(?:\s+-)?)\s*$/;
/** A leading plain assignment statement (`B=~/x/backend;`): no code in the value. */
const ASSIGN_STMT = /^\s*([A-Za-z_][A-Za-z0-9_]*)=("[^"$`]*"|'[^']*'|[^\s;&|$`'"]*)\s*(?:;|&&|\n)\s*/;
/** `python3 -I -c "<program>"`: the program, possibly cut by the 200-char summary. */
const PY_C = /(?:^|\s)(python3?(?:\s+-[A-Za-z]+)*\s+-c)\s+(["'])([\s\S]*)$/;

/** Leading `X=value;` statements removed and every later `$X` / `${X}` replaced by
 *  its value, so `B=~/r/backend; $B/.venv/bin/python $B/s.py` reads as the command. */
function inlineAssignments(cmd: string): string {
  const vars = new Map<string, string>();
  let rest = cmd;
  for (let guard = 0; guard < 6; guard += 1) {
    const m = ASSIGN_STMT.exec(rest);
    if (!m) break;
    vars.set(m[1], m[2].replace(/^(["'])(.*)\1$/, '$2'));
    rest = rest.slice(m[0].length);
  }
  if (!vars.size || !rest.trim()) return cmd;
  return rest.replace(/\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?/g, (all, name: string) => vars.get(name) ?? all);
}

/** A `python -c` program shown by its first statement that is not an import. */
function pythonC(cmd: string): string {
  const m = PY_C.exec(cmd);
  if (!m) return cmd;
  const quote = m[2];
  const end = m[3].indexOf(quote);
  const body = end >= 0 ? m[3].slice(0, end) : m[3];
  const first = body.split(/[;\n]/).map((s) => s.trim()).find((s) => s && !/^(?:import|from)\s/.test(s));
  const head = cmd.slice(0, m.index + (m[0].length - m[0].trimStart().length));
  return `${head}${m[1]}${first ? ` · ${first}` : ''}`;
}

/** A Bash command as its strip shows it: the setup, env assignments and wrappers in
 *  front stripped (and a wrapper opening any later segment), leading `X=…;` assignments
 *  inlined, absolute interpreter paths cut to their name, home paths as `~/`, a
 *  `python -c` program and a stdin program (`python3 - <<EOF`) shown by their first
 *  meaningful line. The hover title keeps the raw command. */
function tidyBash(raw: string): string {
  let cmd = displayCommand(raw);
  for (let guard = 0; guard < 4; guard += 1) {
    const next = displayCommand(inlineAssignments(cmd.replace(ENV_PREFIX, '')));
    if (next === cmd) break;
    cmd = next;
  }
  cmd = stripInnerWrappers(cmd, true).replace(ABS_BIN, '$1$2').replace(HOME_ANY, '$1~/');
  const hd = HEREDOC.exec(cmd);
  if (!hd) return pythonC(cmd);
  const head = cmd.slice(0, hd.index);
  const prog = STDIN_PROG.exec(head);
  if (prog) {
    const body = cmd.slice(hd.index + hd[0].length).split('\n').map((l) => l.trim());
    const first = body.find((l) => l && !/^(?:import|from)\s/.test(l) && l !== hd[2] && !l.startsWith('#'));
    return `${head.slice(0, prog.index).trimEnd()}${prog.index > 0 ? ' ' : ''}${prog[1].trim()} <<${hd[2]}${first ? ` · ${first}` : ''}`;
  }
  return `${cmd.slice(0, hd.index + hd[0].length)} …`;
}

export function stripView(block: ToolUseContent): StripView {
  const hit = cache.get(block);
  if (hit) return hit;
  const name = block.name || 'Tool';
  const tool = block.display?.tool || (name.startsWith('mcp__') ? name.split('__').pop() || name : name);
  let full: string;
  let object: string;
  if (name === 'Bash') {
    full = block.display?.object ?? (block.summary || '').replace(/^Running:\s*/, '');
    object = shortIds(tidyBash(full).replace(/\s+/g, ' ').trim());
  } else {
    const call = toolCall(block);
    full = block.display?.object || call.path || call.text;
    object = block.display?.object || call.text;
    if (object === name) object = '';
    object = shortIds(object.replace(/\s+/g, ' ').trim());
  }
  const view: StripView = { tool, object, full, mergeKey: block.display?.key || `${tool}\u0000${full}` };
  if (PATH_TOOLS.has(name) && full.startsWith('/')) {
    const p = full.replace(HOME, '~/');
    const cut = p.lastIndexOf('/');
    view.dir = p.slice(0, cut + 1);
    view.file = p.slice(cut + 1);
    view.object = p;
  }
  cache.set(block, view);
  return view;
}

export interface StripItem {
  /** `tu-<first call id>`: the strip keeps its element while later calls join it. */
  key: string;
  steps: ToolStep[];
  /** A merged row: its distinct objects (file names for paths). */
  objects: string[];
  /** Set only when finished thoughts were carried in: the calls and those thoughts in
   *  stream order, which the opened row lists. */
  seq?: Array<ToolStep | ThoughtUnit>;
}

/** What a call does, for merging: reading (Read / Grep / Glob, a read-only Bash),
 *  editing (Edit / Write), running (any other Bash). Other tools have no kind and merge
 *  only with identical input. */
export type StripKind = 'explore' | 'edit' | 'run';

const EXPLORE_TOOLS = new Set(['Read', 'Grep', 'Glob', 'LS']);
const EDIT_TOOLS = new Set(['Edit', 'Write', 'MultiEdit', 'NotebookEdit']);
const LISTS = new Set(['Read', 'Grep', 'Glob']);
/** Programs that only read. A program not here, or one of these used to write, makes
 *  the command a run. */
const READ_PROGRAMS = new Set([
  'cat', 'head', 'tail', 'wc', 'grep', 'egrep', 'fgrep', 'rg', 'ls', 'nl', 'tree', 'file', 'stat',
  'du', 'pwd', 'echo', 'printf', 'true', 'sort', 'uniq', 'cut', 'tr', 'jq', 'diff', 'comm',
  'basename', 'dirname', 'realpath', 'which', 'column', 'cd', 'sed', 'find', 'git',
]);
const READ_GIT = new Set(['status', 'log', 'diff', 'show', 'grep', 'blame', 'ls-files', 'rev-parse', 'merge-base', 'branch']);

/** A Bash command that only reads: every segment (split on `&&` `||` `;` `|` newline)
 *  runs a READ_PROGRAMS program, with no redirect into a file, no heredoc, no command
 *  substitution, `sed` only with `-n` and never `-i`, `find` without an action, `git`
 *  only with a reading subcommand (`branch` without a flag that changes it). */
export function isReadOnlyCommand(cmd: string): boolean {
  const c = cmd.replace(/\d?>&\d/g, '').replace(/&?\d?>\s*\/dev\/null/g, '');
  if (!c.trim() || /[>`]|<<|\$\(/.test(c)) return false;
  const parts = c.split(/&&|\|\||[;|\n]/).map((x) => x.trim()).filter(Boolean);
  if (!parts.length) return false;
  return parts.every((part) => {
    const words = part.split(/\s+/);
    const prog = (words[0] ?? '').split('/').pop() ?? '';
    if (!READ_PROGRAMS.has(prog)) return false;
    if (prog === 'sed') return words.includes('-n') && !words.some((w) => /^-[a-zA-Z]*i/.test(w) || w.startsWith('--in-place'));
    if (prog === 'find') return !words.some((w) => /^-(exec|execdir|delete|ok|okdir|fprint\w*|fls)$/.test(w));
    if (prog === 'git') {
      const sub = words.slice(1).find((w) => !w.startsWith('-'));
      if (!sub || !READ_GIT.has(sub)) return false;
      return sub !== 'branch' || !words.some((w) => /^-(d|D|m|M|c|C|f)$|^--(delete|move|copy|force|set-upstream)/.test(w));
    }
    return true;
  });
}

export function stripKind(s: ToolStep): StripKind | null {
  const name = s.block.name;
  if (EXPLORE_TOOLS.has(name)) return 'explore';
  if (EDIT_TOOLS.has(name)) return 'edit';
  if (name === 'Bash') return isReadOnlyCommand(stripView(s.block).object) ? 'explore' : 'run';
  return null;
}

const objectOf = (s: ToolStep) => { const v = stripView(s.block); return v.file ?? v.object; };

/** The old rule: one tool, identical input, or adjacent Read / Grep / Glob of one tool. */
function sameTool(a: ToolStep, b: ToolStep): boolean {
  const x = stripView(a.block);
  const y = stripView(b.block);
  return x.tool === y.tool && (x.mergeKey === y.mergeKey || LISTS.has(b.block.name));
}

/**
 * A column of a phase (calls and the thoughts between them, stream order) as rows.
 * Adjacent calls merge when both have settled (`settled(id)`: finished and past the
 * fold delay) and they have one kind, or one tool with identical input. A failed call
 * joins like any other (strips carry no failure mark). A running, waiting or cut call,
 * an Agent, and a call that has not settled stay alone. A thought between two calls
 * that merge is carried into the merged row (`seq`); a thought with no settled call
 * after it, the one being written included, stays its own row.
 */
export function mergeColumn(entries: Array<ToolStep | ThoughtUnit>, settled: (id: string) => boolean): Array<StripItem | ThoughtUnit> {
  const out: Array<StripItem | ThoughtUnit> = [];
  const mergeable = (s: ToolStep) => (s.status === 'done' || s.status === 'error')
    && s.block.name !== 'Agent' && s.block.name !== 'Task' && settled(s.block.id);
  let last: StripItem | null = null; // the strip the next call may join
  let held: ThoughtUnit[] = [];      // thoughts after `last`, waiting for the next call
  const release = () => { out.push(...held); held = []; };
  for (const e of entries) {
    if (e.kind === 'thought') {
      if (last) held.push(e); else out.push(e);
      continue;
    }
    const prev = last?.steps[0];
    const join = last && prev && mergeable(e) && last.steps.every(mergeable)
      && ((stripKind(prev) !== null && stripKind(prev) === stripKind(e)) || sameTool(prev, e));
    if (join && last) {
      if (held.length) { last.seq = [...(last.seq ?? last.steps), ...held]; held = []; }
      last.steps.push(e);
      if (last.seq) last.seq.push(e);
      const o = objectOf(e);
      if (!last.objects.includes(o)) last.objects.push(o);
      continue;
    }
    release();
    last = { key: `tu-${e.block.id}`, steps: [e], objects: [objectOf(e)] };
    out.push(last);
  }
  release();
  return out;
}

/** Calls only (a sub-agent's own calls): `mergeColumn` without thoughts. */
export function mergeStrips(steps: ToolStep[], settled: (id: string) => boolean): StripItem[] {
  return mergeColumn(steps, settled) as StripItem[];
}

const VERBS: Record<StripKind, string> = { explore: 'Explored', edit: 'Edited', run: 'Ran' };

/** How a merged row is named: one tool with no thought carried keeps `Tool ×N`;
 *  otherwise the kind's verb with the counts. `verb` is undefined for a lone call. */
export function stripLabel(item: StripItem): { verb?: string; kind?: StripKind; calls: number; thoughts: number } {
  const calls = item.steps.length;
  const thoughts = item.seq ? item.seq.length - calls : 0;
  const kind = stripKind(item.steps[0]) ?? undefined;
  const oneTool = item.steps.every((s) => sameTool(item.steps[0], s));
  if (calls < 2 || (oneTool && thoughts === 0) || !kind) return { calls, thoughts, kind };
  return { verb: VERBS[kind], kind, calls, thoughts };
}

/** An interrupt the user has not answered yet sits in this zone list (the stage holding
 *  it stays open). */
export function hasOpenQuestion(zones: Zone[]): boolean {
  return zones.some((z) => (z.kind === 'needs' && isUnanswered(z.block)) || (z.kind === 'stage' && hasOpenQuestion(z.body)));
}

/** The window event an Agents panel's "Stop all" sends: ChatPage stops the turn (the
 *  same path as the Stop button). */
export const STOP_TURN_EVENT = 'swarm:stop-turn';

/**
 * The Agent calls of one phase, batched into Agents panels: a later Agent joins the
 * panel while any agent in it is still running when it is spawned — still pending, or
 * its result arrives after the new call (they ran at the same time). Other calls between
 * them do not split a panel. Returns, per Agent call id, the id of its panel's first agent.
 */
export function agentBatches(steps: ToolStep[]): Map<string, string> {
  const out = new Map<string, string>();
  let panel: ToolStep[] = [];
  const isAgent = (s: ToolStep) => s.block.name === 'Agent' || s.block.name === 'Task';
  for (const s of steps) {
    if (!isAgent(s)) continue;
    const running = panel.some((a) => a.status === 'pending' || a.status === 'waiting' || (a.resultIndex ?? -1) > s.index
      || (a.status === 'unknown' && a.resultIndex === undefined));
    if (!running) panel = [];
    panel.push(s);
    out.set(s.block.id, panel[0].block.id);
  }
  return out;
}
