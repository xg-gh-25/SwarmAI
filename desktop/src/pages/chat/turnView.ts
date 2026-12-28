/**
 * turnView — the ONE display projection of an assistant turn.
 *
 * `deriveTurnView(content, isStreaming)` turns a message's content blocks into
 * ordered render units. It is a pure function of the store's message (no React,
 * no cache, no second copy of state) so every chat surface that needs to know
 * "what is this turn doing / is that tool done" projects from the same answer.
 *
 * Why it exists: before this module, `groupConsecutiveTools` judged a tool done
 * only when its tool_result was present, while `MergedToolBlock` judged the same
 * no-result state as complete. The backend never persists tool_result blocks, so
 * a reloaded turn could never fold and two modules disagreed about one fact.
 *
 * Unit kinds (time order is always preserved):
 * Stream order is never changed. Only ADJACENT blocks of the same kind are
 * grouped (XG 2026-10-17: "遵守 streaming response 的顺序").
 * - `process`   — a run of ADJACENT tool calls; each call renders as one strip.
 * - `thought`   — a thinking passage, in its place in the stream (never promoted
 *                 out of the work: there is no intent thought, chat display v8);
 *                 adjacent thinking blocks are one passage.
 * - `note`      — text the agent wrote BETWEEN tool calls; it stays in its WORKED phase,
 *                 where it was written, and does not close it (turnZones).
 * - `stage`     — a `pipeline_stage` block: a stage the BACKEND saw start or finish
 *                 in run.json (not model text). Splits the process; `turnZones`
 *                 (turnZones.ts) makes one stage zone per started stage.
 * - `outcome`   — text AFTER the last tool call: the answer. Rendered in full, first
 *                 level (a note and the answer are both text zones keyed by
 *                 textOrdinal, so text that turns from answer into note never moves).
 * - `interrupt` — a block that needs the user (question / permission).
 *                 Never folded; also splits the process.
 * - `dispatch`  — a `swarm_out_dispatch` block (the card of a Swarm Out dispatch), a
 *                 `swarm_run` block or a `swarm_out_plan` block (a dispatch plan's card)
 *                 the BACKEND wrote after the call's result. Splits the process like products.
 *
 * The first level of the turn (THOUGHTS · restatement · WORKED · note · … · pipeline ·
 * RESULT) is laid out by `turnZones` (turnZones.ts, chat turn spec v6) from these
 * units. `toolCall` is a call's real tool name and command (and the path a file tool
 * touched).
 *
 * Not units: the backend's display blocks (`pipeline_run`, `pipeline_attention`,
 * `pipeline_summary`, `turn_deliverables`, `turn_changes`, `turn_look`) are lifted into
 * `TurnView.run / attention / summary / deliverables / changes / look`.
 * They have a fixed place in the turn (the ending), not a place in the flow, so they never split a segment or count as "later".
 *
 * The done rule (single source): a tool_use is DONE iff it has a tool_result, OR
 * a later TEXT / thinking block follows it (the model only writes again after its
 * tool calls returned), OR the message is no longer streaming — UNLESS an
 * unanswered permission request / question follows it, in which
 * case it is WAITING (it has not run; an interrupt is appended after the very
 * call it gates).
 * A later tool_use alone does NOT prove completion — the model may issue several
 * tool calls in parallel in one message, and each stays pending until its own
 * result arrives. Results are persisted in compact form (status + one-line
 * outcome, since 2026-10-18), so a reloaded turn shows failures and outcomes;
 * older turns have none and fall back to the inference above.
 *
 * Sub-agents: a tool_use / tool_result with `parentToolUseId` belongs to the
 * sub-agent run by that Agent step. It is nested under that step (`children`)
 * and ignored by everything else here, so a sub-agent's 40 reads never look
 * like the main agent's steps.
 *
 * @exports deriveTurnView, hasTurnChanges, toolCall, displayCommand, extractNextSteps, extractLeft, splitLeft, cutLine, copyTextOf,
 *          isGateStage, isUnanswered, stripStageHeading,
 *          and the TurnView / TurnUnit / ProcessUnit / ThoughtUnit / Step / ToolStep /
 *          ToolStatus / ToolCallView / NextStepsResult types
 */
import { stripWrappers } from './commandWrappers';
import type {
  BackgroundFinishedContent,
  ContentBlock,
  ToolResultContent,
  ToolUseContent,
  AskUserQuestionContent,
  CmdPermissionContent,
  PipelineStageContent,
  PipelineRunContent,
  PipelineAttentionContent,
  PipelineSummaryContent,
  TurnDeliverable,
  TurnChangesContent,
  SwarmOutDispatchContent,
  SwarmOutPlanContent,
  SwarmRunContent,
  TurnStopContent,
  TurnProductContent,
  TurnOutcomeContent,
  TextContent,
  SubAgentProgress,
} from '../../types';
import type { LookFacts } from '../../components/common/PageLooks';
import { isModelBlocked } from '../../stores/modelWaitStore';

/** Whether a `turn_changes` block has anything to show: in-place rows, a landing,
 *  or a notice about landings that could not be read (an empty block is dropped). */
export function hasTurnChanges(block: TurnChangesContent | undefined | null): boolean {
  if (!block) return false;
  return !!(block.files?.length || block.landed?.length || block.unknown?.length
    || block.unverified || block.landedTruncated);
}

/** `waiting` = the tool has not run: an unanswered permission / question gates it.
 *  `unknown` = the turn ENDED on this call (no result, nothing written after it) —
 *  it may have been stopped or cut off, so it is not claimed done. */
export type ToolStatus = 'pending' | 'waiting' | 'unknown' | 'done' | 'error';

export interface ToolStep {
  kind: 'tool';
  block: ToolUseContent;
  index: number;
  status: ToolStatus;
  result?: ToolResultContent;
  /** The content index of its result block, when there is one: an Agent whose result
   *  comes after a later Agent's call ran at the same time as it (one Agents panel). */
  resultIndex?: number;
  /** An Agent step's own sub-agent steps (tool_use blocks whose
   *  `parentToolUseId` is this step), in stream order. */
  children?: ToolStep[];
  /** An Agent step's sub-agent status: live (`subagent_progress`) while
   *  streaming, else the outcome its Agent result kept (`result.subagent`). */
  progress?: SubAgentProgress;
}

/** A segment step. Thinking is not a step: it is a `thought` unit of its own. */
export type Step = ToolStep;

export type InterruptBlock = AskUserQuestionContent | CmdPermissionContent;

export interface ProcessUnit {
  kind: 'process';
  /** `seg-<ordinal>` — the segment's position among the message's process
   *  segments. Ordinals survive both appending (streaming) and the stream-end
   *  reconcile, which drops live-only tool_result blocks and would shift any
   *  block-index key. */
  id: string;
  /** ADJACENT tool calls, in stream order. */
  steps: Step[];
  /** The turn's final tool failed and nothing followed it — shown outside the fold. */
  unrecoveredFailure?: ToolStep;
}

export type TurnUnit =
  | ProcessUnit
  /** Text the model wrote between tool calls — shown in the stream, in order.
   *  Text units (note / outcome) carry `textOrdinal`: their place among the turn's text
   *  blocks. Unlike `index` it survives the stream-end reconcile (which drops tool_result
   *  and thinking blocks), and one text block keeps it while it turns from outcome into
   *  note — a stable key. */
  | { kind: 'note'; text: string; index: number; textOrdinal: number;
    /** no text of the model's: here a turn could not reach the model, and the reply went
     *  on after it (backend core/model_wait). Worded where it is drawn. */
    resumed?: true; left?: string[] }
  | { kind: 'stage'; block: PipelineStageContent; index: number }
  /** A direct run's completed stage: not a pipeline turn, so no stage groups — the
   *  stage's summary and documents stand in the stream where it completed. */
  | { kind: 'stageResult'; block: PipelineStageContent; index: number }
  /** A thinking passage. `ordinal` = its place among the turn's thoughts (a stable
   *  key); `live` = it is still streaming. */
  | ThoughtUnit
  /** ``left``, on any text a turn ended with (a later turn in the same bubble makes the
   *  answer before it a note): the lines of its ```left block, drawn under the text. */
  | { kind: 'outcome'; text: string; index: number; textOrdinal: number; left?: string[] }
  | { kind: 'interrupt'; block: InterruptBlock; index: number }
  /** What consecutive calls produced (`turn_product` blocks of top-level calls, in
   *  order; design 2026-10-26-session-products.md §3.1): a first-level element that
   *  ends the open work, like a question. A sub-agent's products are on the card only. */
  | { kind: 'products'; blocks: TurnProductContent[]; index: number }
  /** A Swarm Out dispatch card (`swarm_out_dispatch`, backend core/swarm_out_card): what
   *  the dispatch call just before it sent, or why nothing went; a Swarm Run's card; a
   *  dispatch plan's card (`swarm_out_plan`, core/swarm_out_plan_card). First level, like
   *  products. */
  | { kind: 'dispatch'; block: SwarmOutDispatchContent | SwarmRunContent | SwarmOutPlanContent; index: number };

export interface ThoughtUnit {
  kind: 'thought';
  text: string;
  index: number;
  ordinal: number;
  live: boolean;
  /** how long it took to write, its blocks added up; absent where none says */
  ms?: number;
}

export interface TurnView {
  units: TurnUnit[];
  /** The message's last turn ended in an error and only its persisted `turn_outcome`
   *  says so (a reloaded turn: the live error line and its card are gone). Shown as the
   *  same error card as live, not as a unit. Or a restart cut it (`daemon_stopped`, code
   *  `DAEMON_STOPPED`, no message: the card has its own words) and nothing came after it. */
  failure?: { code?: string; message: string; suggestedAction?: string;
    /** the raw API error, and when the turn ended: a model that could not be reached */
    detail?: string; at?: string };
  /** The pipeline run's alignment (the first `pipeline_run` block), if any. */
  run?: PipelineRunContent;
  /** What the run needs the user to look at (the latest `pipeline_attention`). */
  attention?: PipelineAttentionContent;
  /** The finished run's execution summary (the latest `pipeline_summary`). */
  summary?: PipelineSummaryContent;
  /** The turn's products (`turn_deliverables`), by absolute path, first-seen order. */
  deliverables: TurnDeliverable[];
  /** Deliverables the backend did not list (`turn_deliverables.omitted`), summed. */
  deliverablesOmitted: number;
  /** Every `turn_product` block of the turn, in order (top-level and sub-agent). */
  products: TurnProductContent[];
  /** The turn's code changes (the latest `turn_changes`), if the backend sent them. */
  changes?: TurnChangesContent;
  /** What was seen of the turn's pages (`turn_look`): each page's latest entry. */
  look?: LookFacts;
  /** Action lines lifted from a trailing ```next-steps block of the final outcome. */
  nextSteps: string[];
  /** What the person asked for that is not done: ``left`` of the last answer, when it is
   *  the last thing in the bubble (a later turn that wrote and called nothing leaves it so). */
  left: string[];
  /** The outcome text (no process notes, no next steps, no ``left`` lists: Copy adds
   *  those in the UI language, `copyTextOf`). */
  copyText: string;
  /** The content starts with a tool RESULT: the tail of a compacted / resumed turn.
   *  Nothing in it is how the ask was read, so it has no lead text. */
  midWork: boolean;
  /** Where the pipeline part of the turn begins: the content index of its first
   *  pipeline block (run or stage row) of a non-direct run, and the run's profile.
   *  Everything before it is the chat part (turnZones, chat turn spec v6 §5).
   *  `current`: when that first block is a run block announcing a stage already in
   *  progress (a resumed run), that stage; null for a fresh run or a stage row. It is
   *  fixed by the first block, so where the work before the first stage row goes never
   *  changes while the turn streams. */
  pipelineStart?: { index: number; profile: string | null; current: string | null };
  /** The user pressed Stop in this view (the live `*Stopped*` marker ChatPage
   *  appends; it is not rendered as text), or the backend's stop receipt is here. */
  stoppedMarker?: boolean;
  /** The backend's stop receipt (`turn_stop`, core/turn_stop): what was running when
   *  the user stopped the turn and how background agents ended. */
  stopReceipt?: TurnStopContent;
  /** The latest backend `turn_notice` (why a call did not finish) and its content
   *  index: a call started before it with no result was lost by that event. */
  notice?: { reason: string; cause?: string; index: number };
  /** A turn the CLI started to answer finished background agents: those agents
   *  (`background_finished`, shown as one line at the turn's top). */
  backgroundFinished?: BackgroundFinishedContent['agents'];
}

const INTERRUPT_TYPES = new Set(['ask_user_question', 'cmd_permission_request']);
/** The text block ChatPage appends to the live message when the user presses Stop. */
export const STOP_MARKER_RE = /^\s*---\s*\n\s*\*Stopped\*\s*$/;

/** An interrupt the user has not answered yet (so the call before it has not run). */
export function isUnanswered(b: InterruptBlock): boolean {
  if (b.type === 'cmd_permission_request') return !b.decision;
  return !b.answers || Object.keys(b.answers).length === 0;
}

function buildResultMap(content: ContentBlock[]): Map<string, ToolResultContent> {
  const map = new Map<string, ToolResultContent>();
  for (const b of content) {
    if (b.type === 'tool_result') map.set(b.toolUseId, b);
  }
  return map;
}

/** A sub-agent's tool call or result: it nests under its Agent step and is
 *  invisible to the main turn's structure (segments, done rule, outcome). */
const isSubAgentBlock = (b: ContentBlock): boolean =>
  (b.type === 'tool_use' || b.type === 'tool_result') && !!b.parentToolUseId;

/** The step that stands for an Agent called in an earlier turn (its sub-agent's calls
 *  arrived in this message): it nests them, so they are not lost. */
const standInAgent = (id: string): ToolUseContent => ({
  type: 'tool_use', id, name: 'Agent', summary: 'Agent: background agent from an earlier turn',
  category: 'agent', display: { tool: 'Agent', object: 'background agent from an earlier turn', key: `stand-${id}` },
} as ToolUseContent);

/** Backend-written display blocks that are not part of the turn's flow (the run's
 *  alignment, what needs the user, the turn's products): lifted into TurnView
 *  fields, invisible to segments, the done rule and the outcome. */
const DISPLAY_TYPES = new Set(['pipeline_run', 'pipeline_attention', 'pipeline_summary', 'turn_deliverables', 'turn_changes', 'turn_look', 'turn_notice', 'background_finished', 'turn_stop', 'turn_product', 'turn_outcome']);

/** Derive the display units for one assistant message. Pure.
 *  `progress` is the streaming message's live sub-agent status, by Agent id. */
export function deriveTurnView(
  content: ContentBlock[],
  isStreaming: boolean,
  progress?: Record<string, SubAgentProgress>,
): TurnView {
  const results = buildResultMap(content);
  const resultAt = new Map<string, number>();
  content.forEach((b, i) => { if (b.type === 'tool_result') resultAt.set(b.toolUseId, i); });
  // Sub-agent steps by the Agent tool_use they ran under, in stream order.
  const children = new Map<string, Array<{ block: ToolUseContent; index: number }>>();
  content.forEach((b, index) => {
    if (b.type === 'tool_use' && b.parentToolUseId) {
      const list = children.get(b.parentToolUseId) ?? [];
      list.push({ block: b, index });
      children.set(b.parentToolUseId, list);
    }
  });

  // The stream handler's live error line (`_liveError`) stands in for the turn's outcome
  // until the outcome arrives (live, as an `assistant` event right after the error).
  // Once the turn's own error outcome is there, the outcome says it, live and after a
  // reload alike: the line is not shown, so the error is the same card in both.
  const supersededLive = new Set<number>();
  content.forEach((b, i) => {
    if (b.type !== 'text' || !(b as TextContent)._liveError) return;
    const end = content.findIndex((x, j) => j > i && x.type === 'turn_outcome');
    const o = end >= 0 ? content[end] as TurnOutcomeContent : undefined;
    if (o && o.ended === 'error' && o.message?.trim()) supersededLive.add(i);
  });

  let lastToolIdx = -1;
  const hasResults = content.some((b) => b.type === 'tool_result');
  for (let i = content.length - 1; i >= 0; i -= 1) {
    if (content[i].type === 'tool_use' && !isSubAgentBlock(content[i])) { lastToolIdx = i; break; }
  }
  // Backward scan, per index i:
  //   laterBlock[i]   — some non-tool_result block follows i
  //   laterNonTool[i] — some text/thinking follows i: the model wrote again, so the
  //                     tool calls before it returned
  //   gatedAfter[i]   — the NEXT text/thinking/interrupt after i is an UNANSWERED
  //                     interrupt (the call before it is waiting on the user)
  const laterBlock: boolean[] = new Array(content.length).fill(false);
  const laterNonTool: boolean[] = new Array(content.length).fill(false);
  const gatedAfter: boolean[] = new Array(content.length).fill(false);
  let seen = false;
  let seenNonTool = false;
  let gate = false;
  for (let i = content.length - 1; i >= 0; i -= 1) {
    laterBlock[i] = seen;
    laterNonTool[i] = seenNonTool;
    gatedAfter[i] = gate;
    const b = content[i];
    if (isSubAgentBlock(b) || DISPLAY_TYPES.has(b.type)) continue;
    // The Stop marker is written by the app when the user stops the turn, not by the
    // model: it proves nothing returned, so the call before it stays unknown (stopped).
    if (b.type === 'text' && STOP_MARKER_RE.test(b.text || '')) continue;
    if (b.type !== 'tool_result') seen = true;
    if (b.type === 'text' || b.type === 'thinking') { seenNonTool = true; gate = false; }
    if (INTERRUPT_TYPES.has(b.type)) gate = isUnanswered(b as InterruptBlock);
  }

  // A user Stop interrupts the calls it found running; the CLI then hands each an
  // error result written for the model ("doesn't want to proceed…"). That is a stop,
  // not a failure. The backend's receipt names those calls; until it arrives (live,
  // right after Stop) the app's marker stands for the last call alone.
  let stopReceipt: TurnStopContent | undefined;
  for (const b of content) if (b.type === 'turn_stop') stopReceipt = b;
  // a call that was still waiting for approval never ran: it is not "stopped"
  const stoppedIds = new Set((stopReceipt?.calls ?? []).filter((c) => c.ran !== false).map((c) => c.toolUseId));
  const markerOnly = !stopReceipt && content.some((b) => b.type === 'text' && STOP_MARKER_RE.test(b.text || ''));
  const cutByStop = (id: string, index: number, result?: ToolResultContent) =>
    (!result || result.isError) && (stoppedIds.has(id) || (markerOnly && index === lastToolIdx && !!result));

  const units: TurnUnit[] = [];
  let seg: ProcessUnit | null = null;
  let ordinal = 0;
  // Stream order is never changed: a process segment is a run of ADJACENT
  // tool calls; any text, thought, stage row or interrupt closes it.
  const openSeg = (): ProcessUnit => {
    if (!seg) {
      seg = { kind: 'process', id: `seg-${ordinal}`, steps: [] };
      ordinal += 1;
      units.push(seg);
    }
    return seg;
  };

  let run: PipelineRunContent | undefined;
  // A direct run (profile `direct`: a code change made outside the pipeline, in its own
  // worktree) is not a pipeline: its stage and run blocks do not make this a pipeline
  // turn, so it shows as a chat turn (XG 2026-10-19). The run's latest profile decides:
  // a run moved up to a pipeline profile shows as one from then on.
  const runProfile = new Map<string, string>();
  for (const b of content) {
    if ((b.type === 'pipeline_stage' || b.type === 'pipeline_run') && typeof b.profile === 'string') {
      runProfile.set(b.runId, b.profile.toLowerCase());
    }
  }
  const isRunBlock = (b: ContentBlock): b is PipelineStageContent | PipelineRunContent =>
    b.type === 'pipeline_stage' || b.type === 'pipeline_run';
  const isPipelineBlock = (b: ContentBlock) => isRunBlock(b) && runProfile.get(b.runId) !== 'direct';
  // A pipeline turn: its stage headings are said by the backend rows (stripStageHeading).
  const pipelineTurn = content.some(isPipelineBlock);
  const pipelineAt = content.findIndex(isPipelineBlock);
  let pipelineStart: TurnView['pipelineStart'];
  if (pipelineAt >= 0) {
    const first = content[pipelineAt] as PipelineStageContent | PipelineRunContent;
    pipelineStart = {
      index: pipelineAt,
      profile: runProfile.get(first.runId) ?? first.profile ?? null,
      current: first.type === 'pipeline_run' ? first.current ?? null : null,
    };
  }
  let stoppedMarker = false;
  let notice: TurnView['notice'];
  let backgroundFinished: TurnView['backgroundFinished'];
  let thoughts = 0;
  let texts = 0;
  let attention: PipelineAttentionContent | undefined;
  let summary: PipelineSummaryContent | undefined;
  const deliverables: TurnDeliverable[] = [];
  let deliverablesOmitted = 0;
  const products: TurnProductContent[] = [];
  /** Files that already have an in-turn product row (one row per file per turn). */
  const shownFiles = new Set<string>();
  let changes: TurnChangesContent | undefined;
  let look: LookFacts | undefined;
  /** Where the turn being read began: after the last `turn_outcome` (the end of a turn). */
  let turnFrom = 0;
  /** The text unit a persisted error outcome was shown as, and that outcome. */
  let failedOutcome: { unit: TurnUnit; block: TurnOutcomeContent } | undefined;
  /** The latest turn end a restart of SwarmAI caused. */
  let cutOutcome: TurnOutcomeContent | undefined;
  let nextSteps: string[] = [];
  /** How many units there were when ``nextSteps`` was read: anything after makes them stale. */
  let stepsAt = -1;
  // The blocks a turn's answer ends with, lifted off its last text. One bubble can hold
  // several turns (a background agent finished and the CLI answered it): each turn's own
  // ending is lifted, so an earlier answer never falls back to its raw blocks.
  const liftEnding = (streaming: boolean) => {
    const lastText = () => {
      const u = units[units.length - 1];
      return u && (u.kind === 'outcome' || u.kind === 'note') && u.index >= turnFrom ? u : undefined;
    };
    let u = lastText();
    if (!u) return;
    const n = extractNextSteps(u.text, streaming);
    // a text of next steps alone: what is left stands at the end of the text before it
    if (n.text.trim()) u.text = n.text;
    else { units.pop(); u = lastText(); }
    if (u) {
      const l = extractLeft(u.text, streaming);
      if (l.text.trim() || l.left.length) { u.text = l.text; if (l.left.length) u.left = l.left; }
      else units.pop();
    }
    nextSteps = n.steps;
    stepsAt = units.length;
  };
  // One tool step (and its sub-agent children) into the open process segment. `stand`:
  // a stand-in Agent step for sub-agent calls whose Agent was called in an earlier turn
  // (a background agent still running): running while the turn streams, else done.
  const pushToolStep = (block: ToolUseContent, index: number, stand = false) => {
    const cut = !stand && !isStreaming && cutByStop(block.id, index, results.get(block.id));
    // a call the Stop interrupted: its error result is the CLI's note to the model
    const result = cut ? undefined : results.get(block.id);
    const status: ToolStatus = stand ? (isStreaming ? 'pending' : 'done') : cut ? 'unknown' : result?.isError
      ? 'error'
      : result
        ? 'done'
        : gatedAfter[index]
          ? 'waiting'
          : laterNonTool[index]
            ? 'done'
            : isStreaming
              ? 'pending'
              // The turn ended with no result for it and nothing written after:
              // stopped or cut off. Where results are recorded (every returned
              // call has one) that holds for EVERY such call — parallel calls end
              // together. Older history kept no results at all; there a later call
              // is the only sign the earlier ones returned, so only the last one
              // is unknown.
              : hasResults || index === lastToolIdx
                ? 'unknown'
                : 'done';
    const step: ToolStep = { kind: 'tool', block, index, status, result };
    if (resultAt.has(block.id)) step.resultIndex = resultAt.get(block.id);
    const subs = children.get(block.id);
    // The sub-agent's outcome: live progress while streaming, else what its
    // Agent result kept (status, steps, duration, summary — persisted).
    const live = isStreaming ? progress?.[block.id] : undefined;
    const kept = result?.subagent ? { ...result.subagent, parentToolUseId: block.id } : undefined;
    // a background launch stays `background` while its agent reports running live
    const subOutcome = kept?.status === 'background' && (!live || live.status === 'running')
      ? { ...live, ...kept } : live ?? kept;
    const subCut = subOutcome?.status === 'failed' || subOutcome?.status === 'stopped';
    if (subs) {
      // A sub-agent step is done when its own result came back; without one it
      // shares its Agent's fate (running while it runs, cut off if it was).
      step.children = subs.map(({ block: sb, index: si }) => {
        const r = results.get(sb.id);
        const s: ToolStatus = r?.isError ? 'error' : r ? 'done'
          : status === 'pending' || status === 'unknown' || status === 'waiting' ? status
            : subCut ? 'unknown' : 'done';
        return { kind: 'tool', block: sb, index: si, status: s, result: r };
      });
    }
    if (subOutcome) step.progress = subOutcome;
    openSeg().steps.push(step);
  };
  // The Agent calls of this message; a sub-agent call under any other id ran under an
  // Agent of an earlier turn and gets a stand-in step where its first call is.
  // (any tool_use id here counts: a sub-agent's own Agent nests its calls itself)
  const agentIds = new Set(content.filter((b) => b.type === 'tool_use').map((b) => (b as ToolUseContent).id));
  const standIns = new Set<string>();
  content.forEach((block, index) => {
    if (block.type === 'tool_result') return; // consumed by its tool_use
    if (isSubAgentBlock(block)) {
      if (block.type === 'tool_use' && block.parentToolUseId && !agentIds.has(block.parentToolUseId) && !standIns.has(block.parentToolUseId)) {
        const parent = block.parentToolUseId;
        standIns.add(parent);
        pushToolStep(standInAgent(parent), index, true);
      }
      return; // nested under its Agent step
    }
    if (isRunBlock(block) && !isPipelineBlock(block)) {
      // A direct run (above) has no stage groups, but what it produced is shown: each
      // completed stage's summary and documents (its end summary is lifted below, for
      // every profile).
      if (block.type === 'pipeline_stage' && block.status === 'completed' && !isGateStage(block.stage)
               && (block.summary || block.docs?.length || block.doc)) {
        seg = null;
        units.push({ kind: 'stageResult', block, index });
      }
      return;
    }
    if (block.type === 'pipeline_run') {
      // …unless the turn itself starts that stage (the block is written from the state
      // AFTER the call that announced it, so `current` may be a stage this very call
      // starts — its own start row opens it).
      const startsHere = content.some((b) => b.type === 'pipeline_stage' && b.status === 'in_progress'
        && b.runId === block.runId && b.stage === block.current);
      const stages = Array.isArray(block.stages) ? block.stages : [];
      if (!run && block.current && !startsHere) {
        // A run announced mid-way (a resumed run): its current stage is running from
        // here — open its row now (an end block later in the turn updates it).
        seg = null;
        units.push({ kind: 'stage', index, block: {
          type: 'pipeline_stage', runId: block.runId, stage: block.current, status: 'in_progress',
          ordinal: null, position: stages.indexOf(block.current) >= 0 ? stages.indexOf(block.current) + 1 : null,
          total: stages.length, profile: block.profile, next: null, nextOrdinal: null,
          gate: null, summary: null, at: block.at,
        } });
      }
      // The first block of the run is its alignment; a later one of the same run (the
      // profile was set or changed) brings the plan: its profile, stages.
      if (!run) run = block;
      else if (run.runId === block.runId) {
        run = {
          ...run,
          profile: block.profile ?? run.profile,
          stages: stages.length ? stages : run.stages,
        };
      }
      return;
    }
    if (block.type === 'pipeline_attention') { attention = block; return; }
    if (block.type === 'pipeline_summary') { summary = block; return; }
    if (block.type === 'background_finished') {
      if (Array.isArray(block.agents) && block.agents.length) backgroundFinished = [...(backgroundFinished ?? []), ...block.agents];
      return;
    }
    if (block.type === 'turn_stop') return; // stopReceipt, read above
    if (block.type === 'turn_outcome') {
      liftEnding(false);
      // A turn that ended in an error says so once, where it ended (one message can
      // hold several turns), from this outcome: live (its live error line is then not
      // shown, `supersededLive`) and after a reload alike. The message's last turn gets
      // the error card (`failure`, set below: its Continue acts on the latest turn); an
      // earlier one keeps a line. A turn persisted while the CLI's own "API Error: ..."
      // line was still shown as a reply holds that line: not twice. A turn the person
      // stopped did not fail, whatever its outcome says: before the backend recorded a
      // Stop as `none`, many read `error` (core/turn_outcome).
      const stoppedTurn = content.slice(turnFrom, index).some((b) => b.type === 'turn_stop' && b.turn !== false);
      if (block.ended === 'daemon_stopped' && !stoppedTurn) cutOutcome = block;
      const failed = block.ended === 'error' && !stoppedTurn ? block.message?.trim() : undefined;
      if (failed && !content.slice(turnFrom, index).some((b) => b.type === 'text'
          && !(b as TextContent)._liveError && (b.text || '').includes(failed))) {
        seg = null;
        units.push(isModelBlocked(block.code)
          ? { kind: 'note', text: '', index, textOrdinal: texts, resumed: true }
          : { kind: 'outcome', text: `⚠️ ${failed}`, index, textOrdinal: texts });
        texts += 1;
        failedOutcome = { unit: units[units.length - 1], block };
      }
      turnFrom = index + 1;
      return;
    }
    if (block.type === 'turn_notice') {
      notice = { reason: String(block.reason || ''), cause: block.cause, index };
      return;
    }
    if (block.type === 'turn_changes') {
      if (hasTurnChanges(block as unknown as TurnChangesContent)) changes = block;
      return;
    }
    if (block.type === 'turn_look') {
      const now = Array.isArray(block.pages) ? block.pages : [];
      const kept = (look?.pages ?? []).filter((p) => !now.some((n) => n.page === p.page));
      look = { pages: [...kept, ...now], page_for: block.page_for ?? look?.page_for };
      return;
    }
    if (block.type === 'turn_deliverables') {
      if (typeof block.omitted === 'number' && block.omitted > 0) deliverablesOmitted += block.omitted;
      for (const f of block.files ?? []) {
        if (f?.absolutePath && !deliverables.some((d) => d.absolutePath === f.absolutePath)) deliverables.push(f);
      }
      return;
    }
    if (block.type === 'turn_product') {
      products.push(block);
      if (block.parentToolUseId) return; // a sub-agent's product: on the card only
      // One row per file in the turn (Gawan 2026-10-26): a file written again keeps
      // the row it already has. The repeat is not a zone and does not end the work.
      if (block.product === 'file') {
        if (shownFiles.has(block.absolutePath)) return;
        shownFiles.add(block.absolutePath);
      }
      seg = null;
      const prev = units[units.length - 1];
      if (prev?.kind === 'products') prev.blocks.push(block);
      else units.push({ kind: 'products', blocks: [block], index });
      return;
    }
    if (block.type === 'swarm_out_dispatch' || block.type === 'swarm_run' || block.type === 'swarm_out_plan') {
      seg = null;
      units.push({ kind: 'dispatch', block, index });
      return;
    }
    if (block.type === 'pipeline_stage') {
      seg = null;
      units.push({ kind: 'stage', block, index });
      return;
    }
    if (INTERRUPT_TYPES.has(block.type)) {
      seg = null;
      units.push({ kind: 'interrupt', block: block as InterruptBlock, index });
      return;
    }
    if (block.type === 'text') {
      if (supersededLive.has(index)) return; // its turn's outcome says it (above)
      const raw = block.text || '';
      if (!raw.trim()) return;
      if (STOP_MARKER_RE.test(raw)) { stoppedMarker = true; return; }
      const textOrdinal = texts;
      texts += 1;
      const text = pipelineTurn ? stripStageHeading(raw) : raw;
      if (!text.trim()) return; // only a stage heading: the backend row says it
      seg = null;
      if (index > lastToolIdx) {
        units.push({ kind: 'outcome', text, index, textOrdinal });
      } else {
        // What the model says between tool calls stays in the stream, in order.
        units.push({ kind: 'note', text, index, textOrdinal });
      }
      return;
    }
    if (block.type === 'thinking') {
      const text = block.thinking || '';
      if (!text.trim()) return;
      seg = null;
      // Two thinking blocks with nothing between them are one passage of thought
      // (the model thought on before writing or calling anything): one row.
      const prev = units[units.length - 1];
      if (prev?.kind === 'thought') {
        prev.text = `${prev.text.trimEnd()}\n\n${text.trimStart()}`;
        if (block.durationMs !== undefined) prev.ms = (prev.ms ?? 0) + block.durationMs;
        return;
      }
      units.push({ kind: 'thought', text, index, ordinal: thoughts, live: false,
        ...(block.durationMs !== undefined ? { ms: block.durationMs } : {}) });
      thoughts += 1;
      return;
    }
    if (block.type === 'tool_use') { pushToolStep(block, index); return; }
  });
  // a turn whose end is not recorded (still streaming, or older than the record)
  if (units[units.length - 1]?.kind === 'outcome') liftEnding(isStreaming);
  if (stepsAt !== units.length) nextSteps = [];

  // The message's last turn failed and only its outcome says so: the error card, not
  // a line (an outcome before the end of the content is an earlier turn's: its line).
  // It is the last turn's when no turn ended after it: no later turn_outcome, and only
  // display blocks after it (a turn stopped at once writes no text, but its own outcome).
  let failure: TurnView['failure'];
  const endsTheMessage = (end: TurnOutcomeContent) => content.slice(content.indexOf(end) + 1)
    .every((b) => b.type !== 'turn_outcome' && DISPLAY_TYPES.has(b.type));
  if (cutOutcome && endsTheMessage(cutOutcome)) failure = { code: 'DAEMON_STOPPED', message: '' };
  if (failedOutcome && endsTheMessage(failedOutcome.block)) {
    units.splice(units.indexOf(failedOutcome.unit), 1);
    const b = failedOutcome.block;
    failure = {
      message: (b.message || '').trim(),
      ...(b.code ? { code: b.code } : {}),
      ...(b.suggested_action ? { suggestedAction: b.suggested_action } : {}),
      ...(isModelBlocked(b.code) ? { ...(b.detail ? { detail: b.detail } : {}), ...(b.at ? { at: b.at } : {}) } : {}),
    };
  }
  // "the reply went on here" needs a reply after it: a try that was refused again has none
  const isResumed = (u: TurnUnit | undefined) => !!u && u.kind === 'note' && !!u.resumed;
  for (let i = units.length - 1; i >= 0; i -= 1) {
    if (isResumed(units[i]) && (i === units.length - 1 || isResumed(units[i + 1]))) units.splice(i, 1);
  }

  if (!isStreaming && lastToolIdx >= 0 && !laterBlock[lastToolIdx]) {
    for (const u of units) {
      if (u.kind !== 'process') continue;
      const tail = u.steps.find((st): st is ToolStep => st.kind === 'tool' && st.index === lastToolIdx);
      if (tail && tail.status === 'error') u.unrecoveredFailure = tail;
    }
  }

  // A turn whose content starts with a tool RESULT is the tail of a compacted /
  // resumed one: its opening thought is mid-work, not how the ask was read.
  const midWork = content[0]?.type === 'tool_result';

  if (isStreaming) {
    // A thought still streaming is itself the live item (it carries the spinner).
    // Otherwise no live row — the streaming bee is the turn's one spinner.
    const last = units[units.length - 1];
    if (last?.kind === 'thought') last.live = true;
  }

  const final = units[units.length - 1];
  const left = (final?.kind === 'outcome' && final.left) || [];
  const copyText = copyTextOf(units, () => '');
  return { units, nextSteps, left, copyText, run, attention, summary, deliverables, deliverablesOmitted, products, changes, look, midWork, pipelineStart,
    ...(failure ? { failure } : {}),
    // a receipt for background agents only (no turn ran) does not stop this turn
    stoppedMarker: stoppedMarker || (!!stopReceipt && stopReceipt.turn !== false),
    ...(stopReceipt ? { stopReceipt } : {}), notice, backgroundFinished };
}

/** The answer as Copy takes it: each outcome text, then what it leaves undone as ``list``
 *  words it. No next steps, and no process notes unless ``notes``. */
export function copyTextOf(units: TurnUnit[], list: (left: string[]) => string, notes = false): string {
  return units.flatMap((u) => (u.kind === 'outcome' || (notes && u.kind === 'note')
    ? [u.text, u.left ? list(u.left) : ''] : [])).filter(Boolean).join('\n\n');
}

// ── Tool calls ──────────────────────────────────────────────────────────────
//
// The backend `summary` is a prose string (backend/core/tool_summarizer.py,
// e.g. `Running: <cmd>`, `Reading <path>`). Other code parses it by prefix too,
// so it is NOT changed here — this is a read-only adapter for display.

/** Leading shell setup that says nothing about what the command does. */
// Each setup segment may carry redirections (`2>/dev/null`) and `|| cd <fallback>`
// chains, and ends at `&&`, `;` or a newline — shapes measured in real summaries.
const SETUP_RE = /^\s*(?:cd|export\s+[A-Za-z_][A-Za-z0-9_]*=(?:"[^"]*"|'[^']*')?|source|set\s+-)[^\n;&|]*(?:\|\|\s*(?:cd[^\n;&|]*|exit\b[^\n;&|]*|true\b|\{[^}]*\}))*\s*(?:&&|;|\n)\s*/;
/** What is left when the (200-char-truncated) summary held nothing but setup. */
const SETUP_ONLY_RE = /^\s*(?:cd|export|source|set)\b/;
/** Code inside a setup segment: substitution, process substitution, a brace block. */
const SETUP_CODE_RE = /\$\(|`|<\(|>\(|\{/;
/** A Bash command as a strip shows it, so the row is still the real command: leading cd /
 *  export / source / set setup and the wall-clock cap in front of it removed
 *  (commandWrappers' display form: timeout, the perl alarm cap, scripts.capped). */
export function displayCommand(cmd: string): string {
  let rest = cmd;
  for (let guard = 0; guard < 8; guard += 1) {
    const setup = SETUP_RE.exec(rest);
    // A "setup" segment that runs code (`source <(curl …)`, `export X=$(…)`,
    // `cd x || { curl …; }`) is part of what ran — the row keeps it.
    if (setup && SETUP_CODE_RE.test(setup[0])) break;
    const next = stripWrappers(rest.replace(SETUP_RE, ''), true);
    if (next === rest) break;
    rest = next;
  }
  return rest;
}

/** The real call, for display (chat display v7.12): the tool's own name and its own
 *  command / arguments — never a translated verb or kind. A Bash command loses only
 *  what never says what it does: leading cd / export / source / set setup and the
 *  wall-clock cap in front of it (displayCommand).
 *  File tools name their path (`path` makes it a link). Pure; cached per block. */
export interface ToolCallView {
  tool: string;
  text: string;
  path?: string;
}

/** The verb backend tool_summarizer puts in front of a non-Bash summary (its formats:
 *  `Reading p` · `Writing to p` · `Searching web for q` · `Searching for q` ·
 *  `Fetching u` · `Listing p` · `Loading tools: …` · `Using skill: s` ·
 *  `Writing N todos` · `Agent: …` / `Agent (name): …` · `MCP: tool — ctx`).
 *  Case-sensitive: the summarizer's own words, never a word of the arguments. */
const SUMMARY_VERB_RE = /^(?:Reading|Writing to|Searching web for|Searching for|Fetching|Listing|Loading tools:|Using skill:|Writing(?= \d+ todos?\b)|Agent(?: \([^)]*\))?:|MCP:)\s*/;
const HOME_RE = /^\/(?:Users|home)\/[^/\s]+\//;

/** backend tool_summarizer MAX_SUMMARY_LENGTH — a summary this long was cut. */
const SUMMARY_CAP = 200;
/** The file a `Reading p` / `Writing to p` summary names, unless the backend truncated
 *  the summary through the path. */
function summaryPath(raw: string): string | undefined {
  const prefix = ['Reading ', 'Writing to '].find((p) => raw.startsWith(p));
  const path = prefix ? raw.slice(prefix.length).trim() : '';
  return path && raw.length < SUMMARY_CAP ? path : undefined;
}

const callCache = new WeakMap<object, ToolCallView>();

export function toolCall(block: ToolUseContent): ToolCallView {
  const hit = callCache.get(block);
  if (hit) return hit;
  const tool = block.name || 'Tool';
  const summary = (block.summary || '').trim();
  let view: ToolCallView;
  if (tool === 'Bash') {
    const rest = displayCommand(summary.replace(/^Running:\s*/, ''));
    // A summary cut inside its setup leaves only the setup: say so, do not show it. (A
    // setup kept because it runs code still ends in a separator: it is shown.)
    const cut = SETUP_ONLY_RE.test(rest) && !SETUP_RE.test(rest);
    const text = cut ? '…' : rest.replace(/\s+/g, ' ').trim();
    // No command at all (an empty or bare "Running:" summary): the tool name alone.
    view = { tool, text: text || tool };
  } else {
    // `Using <name>` says nothing but the name; `<name>: ctx` is the generic form.
    let text = summary === `Using ${tool}` ? ''
      : summary.startsWith(`${tool}: `) ? summary.slice(tool.length + 2)
        : summary.replace(SUMMARY_VERB_RE, '');
    // The home directory is the one prefix every path repeats: shown as ~ (the full
    // path stays the link's target and tooltip).
    // `mcp__srv__email_search` + `MCP: email_search — q`: the name is already on the row.
    if (tool.startsWith('mcp__')) {
      const short = tool.split('__').pop() ?? '';
      if (text.startsWith(`${short} — `)) text = text.slice(short.length + 3);
      else if (text.trim() === short) text = '';
    }
    text = text.trim().replace(HOME_RE, '~/') || tool;
    const path = summaryPath(block.summary || block.name || '');
    view = path ? { tool, text, path } : { tool, text };
  }
  callCache.set(block, view);
  return view;
}

// ── Next steps ──────────────────────────────────────────────────────────────
//
// AGENT.md R18 format (it states the limits below to the model, keep them equal):
// a desktop reply may END with a fenced ```next-steps block,
// one action per line. It is lifted out of the rendered answer and shown as
// clickable chips. While streaming, any trailing fragment that could still
// become that fence is hidden so the raw block never flashes.
//
// A reply that ends work with something still open says so in a ```left block directly
// before the next steps, or alone at the end: one line per thing not done. It is lifted
// the same way, and shown as a list of the answer (LeftList) and in the task state.

const NEXT_FENCE = '```next-steps';
const LEFT_FENCE = '```left';
const MAX_NEXT_STEPS = 3;
/** A chip must show exactly what one click sends — so lines are short... */
const MAX_STEP_CHARS = 120;
/** High-confidence unresolved references that force the user to scroll up and
 * map internal working context. The model contract is the primary fix (AGENT
 * R18); this parser rejects ONLY shapes whose whole line is opaque. It must not
 * infer semantics from a keyword appearing inside an otherwise named action:
 * "发布第 2 版 OAuth schema" and "Run 4 targeted tests" are self-contained. */
const ZH_DEICTIC_RE = /(?:这个|那个|这些|那些|上述|上面|前面|前述|该项|此项|该|此)(.*)$/i;
const ZH_GENERIC_TAIL_RE = /^\s*(?:(?:问题|方案|修改|改动|内容|选项|步骤|工作|任务|版本|计划|做法|run)\s*)?(?:(?:再|并|继续|做|修复|修改|改|合并|部署|重跑|处理|确认|执行|采用|应用|完成|一下|吧|即可|了)\s*)*[。.!！]?\s*$/i;
const EN_DEICTIC_RE = /\b(?:this|that|the\s+above|the\s+previous|above|previous)\b(.*)$/i;
const EN_GENERIC_TAIL_RE = /^\s*(?:(?:issue|change|plan|option|item|run|version|approach|task|work|step)\s*)?(?:(?:now|next|instead|please|again)\s*)*[.!]?\s*$/i;
const OPAQUE_ZH_ORDINAL_RE = /^(?:请\s*)?(?:(?:处理|继续|完成|修复|修改|合并|查看|确认|执行|部署|重跑|做)\s*)?第\s*(?:\d+|[一二三四五六七八九十百]+)\s*(?:项|个|步|条|种|版)\s*(?:(?:选|选择)\s*(?:方案|选项)?\s*[A-Z](?:\s*(?:\/|还是|或)\s*[A-Z])?)?\s*(?:吧|即可)?[。.!！]?$/i;
const OPAQUE_ZH_CHOICE_RE = /^(?:请\s*)?(?:选|选择|采用|确认|用)\s*(?:方案|选项)?\s*[A-Z](?:\s*(?:\/|还是|或)\s*[A-Z])?\s*(?:吧|即可)?[。.!！]?$/i;
const OPAQUE_DEICTIC_RUN_RE = /^(?:这个|那个|上述|上面|前面|前述|该|此)\s*Run\s*#?\s*\d+\b/i;
const OPAQUE_RUN_RE = /^(?:请\s*|please\s+)?(?:(?:继续|处理|修复|修改|合并|查看|确认|执行|部署|重跑|continue|handle|process|fix|merge|review|confirm|execute|deploy|rerun)\s+)?Run\s*#?\s*\d+\s*(?:again|next|再|并|继续|修|改|合|处理|确认)?\s*[。.!！]?$/i;
const OPAQUE_EN_ITEM_RE = /^(?:please\s+)?(?:(?:do|handle|process|continue|complete|fix|review|use|apply|merge|deploy|rerun)\s+)?(?:item|step|option|version)\s*#?\s*\d+\s*(?:again|next|please)?[.!]?$/i;
const OPAQUE_EN_CHOICE_RE = /^(?:please\s+)?(?:choose|pick|select|use)\s+(?:(?:option|approach|plan)\s+)?[A-Z](?:\s*(?:\/|or)\s*[A-Z])?\s*(?:please)?[.!]?$/i;

function hasOpaqueDeicticTail(step: string, marker: RegExp, genericTail: RegExp): boolean {
  const match = marker.exec(step);
  return match !== null && genericTail.test(match[1] ?? '');
}

export function isSelfContainedNextStep(step: string): boolean {
  return !(
    hasOpaqueDeicticTail(step, ZH_DEICTIC_RE, ZH_GENERIC_TAIL_RE)
    || hasOpaqueDeicticTail(step, EN_DEICTIC_RE, EN_GENERIC_TAIL_RE)
    || OPAQUE_ZH_ORDINAL_RE.test(step)
    || OPAQUE_ZH_CHOICE_RE.test(step)
    || OPAQUE_DEICTIC_RUN_RE.test(step)
    || OPAQUE_RUN_RE.test(step)
    || OPAQUE_EN_ITEM_RE.test(step)
    || OPAQUE_EN_CHOICE_RE.test(step)
  );
}
/** ...and carry nothing invisible that could hide text: C0/C1 controls, private
 *  use, line/paragraph separators, soft hyphen, bidi marks/overrides/isolates,
 *  zero-width space / word joiners / BOM, TAG characters and variation selectors
 *  1-15 + supplementary ones — so the chip shows exactly what one click sends
 *  (RP65). Deliberately KEPT: ZWNJ/ZWJ (U+200C/D) and VS16 (U+FE0F), which real
 *  emoji and scripts need. No `\p{Cn}`: unassigned-ness depends on the WebKit's
 *  Unicode version, so it would delete newer emoji on older macOS. */
// eslint-disable-next-line no-misleading-character-class -- these variation selectors are listed precisely to be stripped
const INVISIBLE_RE = /[\p{Cc}\p{Co}\p{Zl}\p{Zp}\u00AD\u061C\u180E\u200B\u200E\u200F\u202A-\u202E\u2060-\u2064\u2066-\u206F\uFEFF\uFE00-\uFE0E\u{E0000}-\u{E007F}\u{E0100}-\u{E01EF}]/gu;

export interface NextStepsResult {
  /** The answer text with the block removed (trailing whitespace trimmed). */
  text: string;
  /** Up to 3 action lines (empty when there is no block, or while streaming). */
  steps: string[];
}

/** The lines of a block, as shown: no list bullet, nothing invisible, no empty line. */
const blockLines = (body: string): string[] => body
  .split('\n')
  .map((l) => l.replace(INVISIBLE_RE, '').replace(/^\s*(?:[-*•]|\d+[.)])\s+/, '').trim())
  .filter((l) => l.length > 0 && l !== '```');

/** A line of a block cut to what a chip or a one-line label holds. */
export const cutLine = (l: string): string => (l.length > MAX_STEP_CHARS ? `${l.slice(0, MAX_STEP_CHARS - 1)}…` : l);

/** A code fence line, also on a list item's line or indented under one. */
const FENCE_RE = /^\s*(?:(?:[-*+]|\d{1,9}[.)])\s+)*(`{3,}|~{3,})([^\n]*)$/;

/** Does ``text`` end inside a code block that quotes markdown: one fenced with more than
 *  three backticks or with tildes (how a fence is quoted), or marked as markdown? Any other
 *  block left open is a slip (an unclosed or unbalanced ``` earlier in the answer), and
 *  never costs the answer its own ending. */
function endsInsideQuote(text: string): boolean {
  let open = '';
  let quotes = false;
  for (const line of text.split('\n')) {
    const m = FENCE_RE.exec(line);
    if (!m) continue;
    const marks = m[1];
    const info = m[2].trim();
    if (!open) {
      if (marks[0] === '`' && info.includes('`')) continue;   // inline code, not a fence
      open = marks;
      quotes = marks.length > 3 || marks[0] === '~' || /^(?:markdown|md)\b/i.test(info);
    } else if (marks[0] === open[0] && marks.length >= open.length && !info) open = '';
  }
  return open !== '' && quotes;
}

/** Split the ``fence`` block that ENDS a text off it: the text before it and the block's
 *  body ('' when there is none, or while streaming). A block anywhere else, or quoted
 *  inside another code block, is ordinary text. While streaming, a last line that could
 *  still become the fence is held back. */
function takeTrailingBlock(text: string, fence: string, isStreaming: boolean): { text: string; body: string } {
  const start = `\n${text}`.lastIndexOf(`\n${fence}`);
  const after = start >= 0 ? text.slice(start + fence.length) : '';
  if (start >= 0 && /^(?:\s|$)/.test(after) && !endsInsideQuote(text.slice(0, start))) {
    const close = after.indexOf('\n```');
    if (close < 0 || after.slice(close + 4).trim() === '') {
      const body = close >= 0 ? after.slice(0, close) : after;
      return { text: text.slice(0, start).replace(/\s+$/, ''), body: isStreaming ? '' : body };
    }
  }
  if (isStreaming) {
    const line = text.lastIndexOf('\n') + 1;
    const last = text.slice(line);
    if (last.startsWith('`') && fence.startsWith(last) && !endsInsideQuote(text.slice(0, line))) {
      return { text: text.slice(0, line).replace(/\s+$/, ''), body: '' };
    }
  }
  return { text, body: '' };
}

/** Split a trailing ```next-steps block off an answer. Pure. */
export function extractNextSteps(text: string, isStreaming: boolean): NextStepsResult {
  const r = takeTrailingBlock(text, NEXT_FENCE, isStreaming);
  return { text: r.text, steps: blockLines(r.body).filter(isSelfContainedNextStep).slice(0, MAX_NEXT_STEPS).map(cutLine) };
}

/** A ```left line as what is not done and who or what it waits for, which stands after its
 *  last colon (AGENT.md R18). A line without one is all "what". Pure. */
export function splitLeft(line: string): { what: string; waits?: string } {
  const m = /^(.*\S)\s*(?:：\s*|:\s+)(\S.*)$/.exec(line);
  return m ? { what: m[1], waits: m[2] } : { what: line };
}

/** Split a trailing ```left block (what the person asked for that is not done) off an
 *  answer whose next steps are already split off. Every line, whole: how many are shown is
 *  the list's business (LeftList), and Copy takes all. Pure. */
export function extractLeft(text: string, isStreaming: boolean): { text: string; left: string[] } {
  const r = takeTrailingBlock(text, LEFT_FENCE, isStreaming);
  return { text: r.text, left: blockLines(r.body) };
}

/** A gate row's stage name: gate0 / gate1 / gate2. */
export const isGateStage = (stage: string): boolean => /^gate\d$/i.test(stage);

/** A model-written stage heading ("## ✦ ⑤ BUILD", "## ★ Gate 0: SUPPORTED"). */
const STAGE_HEADING_RE = /^\s*#{1,6}\s*[✦★]/;
const GATE_HEADING_RE = /\bgate\s*[012]\b/i; // the pipeline writes "★ GATE 1: …" too
/** The verdict right after "Gate N" (":", "—", "**" between) is a pass — never "NO-GO". */
const GATE_PASS_RE = /\b[Gg]ate\s*[012][\s:：*—–-]*(PASS|SUPPORTED|PROCEED|GO)\b(?!-)/i;

/** In a pipeline turn, a text's leading stage heading and its "→ …" lines are what
 *  the backend row already says: they are removed, the rest of the text is kept. A
 *  gate heading that is not a pass keeps the whole text (its reasons). Returns ''
 *  when nothing is left. Text with no such heading is returned unchanged. */
export function stripStageHeading(text: string): string {
  const lines = text.split('\n');
  let i = 0;
  while (i < lines.length && !lines[i].trim()) i += 1;
  if (i >= lines.length || !STAGE_HEADING_RE.test(lines[i])) return text;
  if (GATE_HEADING_RE.test(lines[i]) && !GATE_PASS_RE.test(lines[i])) return text;
  i += 1;
  while (i < lines.length && (/^\s*→/.test(lines[i]) || !lines[i].trim())) i += 1;
  return lines.slice(i).join('\n');
}
