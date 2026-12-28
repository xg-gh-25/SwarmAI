/**
 * DispatchCard — a Swarm Out dispatch in the chat (design
 * docs/design/2026-10-30-swarm-out-dispatch-card.md §3): what went to a Hive, or why
 * nothing did. The block is the backend's (core/swarm_out_card), built from this
 * machine's dispatch log row, never from model text; it renders in any chat tab.
 *
 * A plain card in the look of the plan card (PlanCard, planCard.css; components/look): what the
 * call did and the run's state as a tag in the head line, the title and brief, a fact per field
 * (name, value, a quieter "why"), the actions at the foot. Three variants:
 * - gone out: the run's status as the Swarm Out panel shows it (its stage, from Swarm
 *   Out's one shared runs poll, components/swarm-out/runsPoll), "View in Canvas" (the
 *   dispatching tab's Canvas Runs tab), "View in Swarm Out" and "Open Hive session";
 * - refused: why, and that nothing was sent; "Open <Brain>" when it names one;
 * - not sure (the Hive may have taken it but named no session): it may be running there.
 *
 * Text a Hive or the backend wrote (title, brief, error, acceptance) is data and is
 * never translated; the labels come from chat.swarmOut.dispatch.* in the locales.
 *
 * @exports DispatchCard, useDispatchedRun, useRunsPoll, reloadRunsPoll, hiveReasonLabel, syncLabel, liveWord
 */
import './planCard.css';
import { useContext, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { SwarmOutDispatchContent } from '../../../types';
import type { SwarmOutRun, SwarmOutRuns } from '../../../services/swarmOut';
import { POLL_MS, _resetSharedPolls, answersFor, reloadRuns, useSharedRuns } from '../../../components/swarm-out/runsPoll';
import { isRemoteId } from '../../../services/remoteSession';
import { Act, Go, Icon, Tag, type Hue } from '../../../components/look';
import { getOverlayCtxBridge } from '../../../components/layout/overlayRegistry';
import { openOverlayAt } from '../../../utils/overlayTarget';
import { runTone, type Tone } from '../../../components/swarm-out/tone';
import { STAGE_TONE_KIND, stageOf, stageWord } from '../../../components/swarm-out/stage';
import { tf } from '../tf';
import { openCanvasRuns } from '../../../utils/canvasRuns';
import { ReadOnlyContext } from '../readOnlyContext';

export const DISPATCH_POLL_MS = POLL_MS;

// ── the runs: Swarm Out's one shared poll (components/swarm-out/runsPoll) ────────

/** The run a dispatch started, from the shared poll; null until it is listed (or when
 *  there is no dispatch id: the card does not keep the poll going then). */
export function useDispatchedRun(dispatchId: string | null): SwarmOutRun | null {
  const runs = useSharedRuns(!!dispatchId).data;
  if (!dispatchId || !runs) return null;
  return runs.runs.find((r) => r.dispatch_id === dispatchId) ?? null;
}

/** Every run, from the same shared poll (the Swarm Run card reads its children from it);
 *  null until the first answer. */
export function useRunsPoll(): SwarmOutRuns | null {
  return useSharedRuns(true).data;
}

/** Ask the shared poll again now (after a command). */
export function reloadRunsPoll(): void {
  reloadRuns();
}

/** Test hook: forget the shared poll's answer. */
export function _resetDispatchPoll(): void {
  _resetSharedPolls();
}

// ── words ──────────────────────────────────────────────────────────────────────

/** Why this Hive (backend core/carriers/placement's code). */
export function hiveReasonLabel(t: TFunction, code: string | null): string | null {
  if (!code) return null;
  const busy = /^least_busy:(\d+)$/.exec(code);
  if (busy) return tf(t, 'chat.swarmOut.dispatch.reason.least_busy', 'the least busy ({{n}} running)', { n: busy[1] });
  const own = /^own_machine:(\d+)$/.exec(code);
  if (own) return tf(t, 'chat.swarmOut.dispatch.reason.own_machine', 'your own machine, with room ({{n}} running)', { n: own[1] });
  if (code === 'only_free' || code === 'idle' || code === 'named' || code === 'started') {
    return tf(t, `chat.swarmOut.dispatch.reason.${code}`, code);
  }
  return code;
}

/** How full the chosen machine is: ``2/2 runs open``, and ``over its capacity`` when a named
 *  machine went past it (backend core/swarm_out_card hive_load_text); null without a capacity. */
export function hiveLoadLabel(t: TFunction, open: number | null | undefined, capacity: number | null | undefined): string | null {
  if (open == null || !capacity) return null;
  const v = { open, capacity };
  return open > capacity
    ? tf(t, 'chat.swarmOut.dispatch.load.over', '{{open}}/{{capacity}} runs open, over its capacity', v)
    : tf(t, 'chat.swarmOut.dispatch.load.runs', '{{open}}/{{capacity}} runs open', v);
}

/** What the Brain sync did (backend dispatch_spec: up to date / synced / restored …). */
export function syncLabel(t: TFunction, s: string | null): string | null {
  if (!s) return null;
  if (s === 'up to date') return tf(t, 'chat.swarmOut.dispatch.sync.upToDate', 'Brain up to date');
  if (s === 'synced') return tf(t, 'chat.swarmOut.dispatch.sync.synced', 'Brain synced');
  if (s.startsWith('restored')) return tf(t, 'chat.swarmOut.dispatch.sync.restored', 'Brain restored on the Hive');
  return s;
}

/** The run's status as the Swarm Out panel shows it: the backend's stage and why
 *  (core/swarm_out_settle derive) through components/swarm-out/stage, the one source the
 *  panel's pill reads too, so a discarded run reads Discarded here as well. A run the
 *  backend gives no stage (a dispatch without a Project Agent) is worded from its Hive
 *  state and its result's ending, as before. Short: the card links to Swarm Out for the
 *  rest. Worded with this card's own ``t``: the panel's modules that bind the app's i18n
 *  instance at import are not loaded by a chat message. */
export function liveWord(t: TFunction, r: SwarmOutRun): string {
  if (r.stage) return stageWord(t, r.stage, r.why);
  const { state } = r;
  if (state === 'stopped' && r.result?.ended) {
    return tf(t, `swarmOut.ended.${r.result.ended}`, r.result.ended)
      + (r.result.provisional && r.result.ended !== 'no_record' ? tf(t, 'swarmOut.ended.provisional', '') : '');
  }
  if (state === 'unknown' && r.session_unknown) return tf(t, 'swarmOut.state.sessionUnknown', 'session not named');
  if (state === 'unknown' && r.state_reason === 'hive_updating') return tf(t, 'swarmOut.state.unknownUpdating', 'the Hive is updating');
  return tf(t, `swarmOut.state.${state}`, state);
}

function brainName(t: TFunction, b: string | null): string {
  if (!b) return '—';
  return b === 'General' ? tf(t, 'swarmOut.brain.general', 'General') : b;
}

function clock(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

// ── the card ───────────────────────────────────────────────────────────────────

const HUE: Record<Tone, Hue> = { ok: 'good', busy: 'run', attention: 'soon', error: 'error', unknown: 'off' };

/** One fact of what was sent; ``why``: a quieter word after it. */
function Row({ k, children, why, testId }: { k: string; children: ReactNode; why?: string | null; testId: string }) {
  return <div className="lk-fact" data-testid={testId}><dt>{k}</dt><dd>{children}{why && <small> · {why}</small>}</dd></div>;
}

export function DispatchCard({ block, sessionId }: {
  block: SwarmOutDispatchContent;
  /** the session of the chat the card is in: "View in Canvas" shows only when it
   *  dispatched the run (that tab's Canvas Runs lists it) */
  sessionId?: string;
}) {
  const { t } = useTranslation();
  const k = (key: string, fallback: string, vars?: Record<string, string | number>) =>
    tf(t, `chat.swarmOut.dispatch.${key}`, fallback, vars);
  const run = useDispatchedRun(block.ok ? block.dispatchId : null);
  const readOnly = useContext(ReadOnlyContext);
  const bridge = getOverlayCtxBridge();
  const unsure = !block.ok && block.maybeSent === true;
  // refused at intake (dispatch-center §2.3): nothing was asked of a Hive
  const refused = !block.ok && !unsure && block.refused === true;
  const doHere = () => bridge.dispatchPrompt?.(k('doHerePrompt',
    'Do this on this machine (Swarm Out refused it: {{why}}). {{title}}\n\n{{task}}',
    { why: block.error ?? '', title: block.title, task: block.task ?? '' }));

  const [kind, icon, said] = block.ok ? ['sent', 'send', k('ok', 'Dispatched to a Hive')]
    : unsure ? ['unsure', 'help', k('unsure', 'Not sure it was dispatched')]
      : refused ? ['failed', 'block', k('refused', 'Refused')] : ['failed', 'error', k('failed', 'Not dispatched')];
  const stage = run?.stage ? stageOf(run) : null;
  const tone = run ? (stage ? STAGE_TONE_KIND[stage] : runTone(run)) : null;

  // the listed run's session, which a correction may have moved to a new round, and only
  // while its commands include opening it (a discarded run's do not); before the run is
  // listed, the session the dispatch named
  const sid = run?.session_id ?? block.sessionId;
  const opens = run?.actions?.find((a) => a.key === 'open_session');
  const canOpen = block.ok && isRemoteId(sid) && !!bridge.openHiveSession && (!run?.actions || !!opens);
  const open = () => bridge.openHiveSession?.(sid as string, `${block.title} · ${block.hive ?? ''}`, opens?.variant === 'read_only');
  const hiveLoad = hiveLoadLabel(t, block.hiveOpen, block.hiveCapacity);
  const overCapacity = hiveLoad != null && (block.hiveOpen ?? 0) > (block.hiveCapacity ?? 0);
  const hint = block.dispatchId ? <>{k('id', 'Dispatch')} <code>{block.dispatchId}</code></>
    : refused && block.needsPrivate ? (block.task ? k('doHereHint', 'It can be done on this machine') : k('doHereAsk', 'It can be done on this machine: say "do it here"'))
      : !block.ok && !unsure ? k('retryHint', 'Once it is fixed, say "send it again"') : null;
  // the run did not run the way it was dispatched to (backend execution_check); worded with this
  // card's own t: components/swarm-out/live loads the locale module itself, which every test that
  // mocks react-i18next refuses
  const differs = run?.result?.execution_check?.state === 'differs' ? run.result.execution_check.why : null;

  return (
    <div data-testid="dispatch-card" data-ok={String(block.ok)} data-unsure={String(unsure)} className="pc lk-card">
      <div className="pc-bar">
        <span className="pc-out" data-kind={kind} data-testid="dispatch-status"><Icon n={icon} /><b>{said}</b></span>
        {run && tone && (
          <span data-testid="dispatch-live" data-tone={tone} data-stage={stage ?? undefined}><Tag hue={HUE[tone]}>{liveWord(t, run)}</Tag></span>
        )}
        <small className="pc-when">{clock(block.at)}</small>
      </div>
      {!block.ok && (
        <div className="pc-error" data-testid="dispatch-error">
          <span className="lk-bar" data-hue={unsure ? 'soon' : 'error'} aria-hidden />
          <div>{block.error}<small>
            {unsure ? k('maybeRunning', 'It may already be running on the Hive: look in Swarm Out before sending it again.')
              : refused ? k('refusedNothing', 'Nothing was sent: no Hive was contacted and the Brain was not synced.')
                : k('nothingSent', 'Nothing was sent to a Hive.')}</small></div>
        </div>
      )}
      {(block.title || block.brief) && (
        <div className="pc-in">
          <h3 data-testid="dispatch-title">{block.title}</h3>
          {block.brief && <p className="pc-told" data-testid="dispatch-brief">{block.brief}</p>}
        </div>
      )}
      <dl className="pc-facts">
        {block.hive && (
          <Row testId="dispatch-row-hive" k={k('row.hive', 'Hive')} why={hiveReasonLabel(t, block.hiveReason)}>
            {block.hive}{hiveLoad && <small data-tone={overCapacity ? 'soon' : undefined}> · <span data-testid="dispatch-hive-load">{hiveLoad}</span></small>}
          </Row>
        )}
        {block.brain && <Row testId="dispatch-row-brain" k={k('row.brain', 'Brain')}>{brainName(t, block.brain)}</Row>}
        {block.ok && (block.mode || block.revision) && (
          <Row testId="dispatch-row-agent" k={tf(t, 'swarmOut.card.agentDefault', 'Project Agent')} why={syncLabel(t, block.brainSync)}>
            {block.mode}{block.revision && <small>{block.mode && ' · '}{k('revision', 'definition')} <code>{block.revision.slice(0, 8)}</code></small>}
          </Row>
        )}
        {block.ok && block.execution && (
          <Row testId="dispatch-row-execution" k={k('row.execution', 'Runs')}>
            {block.execution === 'native' ? k('native', 'done directly in the session, no pipeline')
              : k('pipeline', 'pipeline · {{profile}}', { profile: block.profile ?? '?' })}
            {block.executionWhy && <small className="block" data-testid="dispatch-execution-why">{block.executionWhy}</small>}
            {differs && <small className="block" data-tone="soon" data-testid="dispatch-execution-differs">{t('swarmOut.execution.differs', { why: t(`swarmOut.execution.${differs}`) })}</small>}
          </Row>
        )}
        {block.ok && block.repos.map((r) => (
          <Row key={`${r.name}@${r.ref}`} testId="dispatch-row-repo" k={k('row.repo', 'Repository')}>
            {r.name} @ {r.ref ?? '?'} {r.sha && <code>{r.sha.slice(0, 8)}</code>}
            <small> · {k('commit', "this machine's commit")}</small>
            {r.access === 'read' && <small data-testid="dispatch-repo-readonly"> · {k('readOnly', 'read-only')}</small>}
            {r.dirty > 0 && <div data-tone="soon" data-testid="dispatch-dirty">{k('dirty', '{{count}} uncommitted files here were not sent', { count: r.dirty })}</div>}
          </Row>
        ))}
        {block.ok && block.acceptance && <Row testId="dispatch-row-acceptance" k={k('row.acceptance', 'Done when')}>{block.acceptance}</Row>}
        {block.ok && block.delivery && (
          <Row testId="dispatch-row-delivery" k={k('row.delivery', 'Delivery')}>
            {block.delivery === 'bundle' || block.delivery === 'branch-pr' ? k(`delivery.${block.delivery}`, block.delivery) : block.delivery}
          </Row>
        )}
      </dl>
      <footer>
        {hint && <span className="pc-id">{hint}</span>}
        {/* the run is listed and this chat's session answers for it (a run handed to
            another session shows there instead): this tab's Canvas Runs tab shows it
            with the session's others (not in a read-only preview) */}
        {block.ok && !readOnly && !!sessionId && !!run && answersFor(run, sessionId) && (
          <Act small icon="dock_to_left" data-testid="dispatch-view-canvas" onClick={() => openCanvasRuns({ sessionId })}>{tf(t, 'sessionRuns.viewInCanvas', 'View in Canvas')}</Act>
        )}
        {canOpen && <Act small icon="forum" data-testid="dispatch-open" onClick={open}>{k('open', 'Open Hive session')}</Act>}
        {refused && block.needsPrivate && block.task && bridge.dispatchPrompt && (
          <Act small main icon="chat" data-testid="dispatch-do-here" onClick={doHere}>{k('doHere', 'Do it here, in a chat tab')}</Act>
        )}
        {(block.ok || unsure) && bridge.showSwarmOut && <Go data-testid="dispatch-view" onClick={() => bridge.showSwarmOut?.()}>{k('view', 'View in Swarm Out')}</Go>}
        {!block.ok && !unsure && !(refused && block.needsPrivate) && block.brain && (
          <Go data-testid="dispatch-open-brain" onClick={() => openOverlayAt('brain-hub', block.brain as string)}>{k('openBrain', 'Open {{brain}}', { brain: brainName(t, block.brain) })}</Go>
        )}
      </footer>
    </div>
  );
}
