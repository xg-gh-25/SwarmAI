/**
 * BotSettingsPanel — a Bot's 设置 page (redesign 2026-12-14, mock
 * Knowledge/Designs/2026-12-14-bots-settings-report-mock.html): one row per decision the
 * person makes about the Bot, its label on the left and the answer on the right, in this
 * order:
 * 1. 目标 — the goal in the person's words. Without one the page opens with a line saying
 *    that only the goal is missing (and what is already set), the goal box with the Bot's
 *    own "keeps" sentence offered to fill in, and 保存并启动. With one: the goal, its date
 *    and 修改, which opens the box.
 * 2. 运行 — the status, where it runs and why it is not working, Pause / Resume (when it
 *    could run); a review Bot's published comments folded under it (what stops it).
 * 3. 它能自己做什么 — one 自己做 / 先问我 switch per action of the policy (each click saves the
 *    policy with that one change), what always goes to the person (``escalate``), and the
 *    reply classes it may send itself (BotReplyClasses).
 * 4. 它审什么 — a review Bot's packages (folded) and its bar (ReviewBarLine).
 * 5. 它看什么 — the accepted inputs (each removable after a confirmation, never the last,
 *    never the Inbox Bot's Inbox), inputs named but not accepted, inputs it can add, when it
 *    wakes, and the people and projects it watches (each added or removed in place).
 * 6. 它能读什么 — the Brains and personal facts its policy reads.
 * 7. 它怎么做 — when the SOP was accepted; its text, scripts and method folded under 查看全文.
 *    When what is on disk differs from what was accepted (or nothing was), that is said and
 *    Accept stands out; else Accept is inside the fold.
 * 8. 高级 — the policy as JSON, for what the switches do not cover.
 * A changed Bot's records come first (what a confirm keeps), and an Inbox Bot's wakes last.
 * Every change goes through services/bots (the caller-checked Bot routes), via ``run``.
 *
 * @exports BotSettingsPanel
 */
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import type { AxiosError } from 'axios';
import { parseApiError } from '../../services/api';
import { botsService, type BotCard, type BotDetail, type BotPolicy } from '../../services/bots';
import { fmtTs } from './overlayShell';
import { Hint, SectionLabel } from '../overlay';
import { BotReplyClasses } from './BotReplyClasses';
import { SandboxNote } from './BotDrafts';
import { PublishedComments, ReviewBarLine, isReviewBot } from './BotsReview';
import { placeLabel, statusReason, unmetWords, type T } from './botsText';

const muted = 'text-[var(--color-text-muted)]';
const pre = 'font-mono text-small whitespace-pre-wrap rounded-md border border-[var(--color-border)] p-2 max-h-64 overflow-y-auto';
const field = 'rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] p-2 text-body';
const chip = 'inline-flex items-center gap-1 rounded-full border border-[var(--color-border)] px-2.5 py-px text-small';

function errorText(e: unknown): string {
  const axiosLike = (e as { isAxiosError?: boolean })?.isAxiosError;
  return axiosLike ? parseApiError(e as AxiosError).message : String((e as Error)?.message ?? e);
}

/** The colour of the status words in 运行 (the left list's dot, in words). */
const STATE_VAR: Record<BotCard['status'], string> = {
  idle: '--color-status-success', paused: '--color-text-muted', not_started: '--color-text-muted',
  cant_run: '--color-status-warning', failing: '--color-status-error', changed: '--color-status-error',
};

/** One decision: its label (and what it means) left, the answer right; stacked when narrow. */
function Row({ label, hint, testid, children }: { label: string; hint?: string; testid?: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[176px_minmax(0,1fr)] gap-6 border-b border-[var(--color-border)] py-4 last:border-b-0 @max-[640px]:grid-cols-1 @max-[640px]:gap-2"
      data-testid={testid}>
      <div className="text-body font-semibold">
        {label}
        {hint && <span className={`block text-small font-normal ${muted}`}>{hint}</span>}
      </div>
      <div className="flex min-w-0 flex-col gap-2">{children}</div>
    </div>
  );
}

/** 自己做 / 先问我 for one action. */
function ModeSwitch({ action, mode, busy, onSet, t }: {
  action: string; mode: 'auto' | 'person'; busy: boolean; onSet: (m: 'auto' | 'person') => void; t: T;
}) {
  return (
    <span className="inline-flex overflow-hidden rounded-md border border-[var(--color-border)] text-small" role="group"
      aria-label={t(`ui.BotSettings.act_${action}`, { defaultValue: action })} data-testid={`bot-act-${action}`} data-mode={mode}>
      {(['auto', 'person'] as const).map((m) => (
        <button key={m} type="button" aria-pressed={mode === m} disabled={busy || mode === m}
          className={`px-2.5 py-0.5 ${mode === m ? 'bg-[color-mix(in_srgb,var(--color-text)_12%,transparent)] text-[var(--color-text)]' : muted}`}
          data-testid={`bot-act-${action}-${m}`} onClick={() => onSet(m)}>
          {t(`ui.BotSettings.mode_${m}`)}</button>
      ))}
    </span>
  );
}

/** The people or projects it watches: chips, each removable, and a box to add one. */
function WatchList({ kind, names, busy, onSave, t }: {
  kind: 'people' | 'projects'; names: string[]; busy: boolean; onSave: (next: string[]) => void; t: T;
}) {
  const [text, setText] = useState('');
  const add = () => {
    const more = text.split(/[,\n]/).map((x) => x.trim()).filter((x) => x && !names.includes(x));
    if (!more.length) return;
    setText('');
    onSave([...names, ...more]);
  };
  const label = kind === 'people' ? t('ui.BotsOverlay.watchPeople') : t('ui.BotsOverlay.watchProjects');
  return (
    <div className="flex flex-wrap items-center gap-1.5" data-testid={`bot-watch-${kind}-list`}>
      <span className={`w-16 shrink-0 text-small ${muted}`}>{label}</span>
      {names.map((n) => (
        <span key={n} className={chip} data-testid={`bot-watch-${kind}-${n}`}>
          {n}
          <button type="button" className={`${muted} hover:text-[var(--color-text)]`} disabled={busy}
            aria-label={t('ui.BotSettings.removeName', { name: n })} data-testid={`bot-watch-remove-${kind}-${n}`}
            onClick={() => onSave(names.filter((x) => x !== n))}>×</button>
        </span>
      ))}
      <input className="w-40 rounded-md border border-dashed border-[var(--color-border)] bg-transparent px-2 py-px text-small"
        value={text} onChange={(e) => setText(e.target.value)} aria-label={label}
        placeholder={kind === 'people' ? t('ui.BotSettings.addPerson') : t('ui.BotSettings.addProject')}
        data-testid={`bot-watch-${kind}`}
        onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add(); } }} />
      {text.trim() && (
        <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid={`bot-watch-add-${kind}`}
          onClick={add}>{t('ui.BotSettings.add')}</button>
      )}
    </div>
  );
}

/** When it wakes, in words: each input it wakes on, each timer. */
function triggerWords(triggers: BotDetail['definition']['triggers'], inputName: (k: string) => string, t: T): string {
  return triggers.map((x) => {
    if (x.kind === 'timer') {
      return /^\d{1,2}:\d{2}$/.test(x.value) ? t('ui.BotSettings.timerDaily', { time: x.value }) : x.value;
    }
    return t('ui.BotSettings.wakeOnInput', { input: inputName(x.value) });
  }).join(' · ');
}

export function BotSettingsPanel({ bot, busy, run, goalRef, verdict, canPause, isInbox, wakes, t }: {
  bot: BotDetail; busy: boolean;
  run: (fn: () => Promise<unknown>) => Promise<void>;
  /** the goal box: the status line's "write the goal" focuses it */
  goalRef: React.MutableRefObject<HTMLTextAreaElement | null>;
  /** the status in one sentence (BotPage's) */
  verdict: string;
  canPause: boolean;
  /** the Inbox Bot: its Inbox input is never removed (that Bot is the Inbox) */
  isInbox: boolean;
  /** the Inbox Bot's wakes (its work area shows no wakes), else null */
  wakes: ReactNode;
  t: T;
}) {
  const [goal, setGoal] = useState('');
  const [editingGoal, setEditingGoal] = useState(false);
  const [policyText, setPolicyText] = useState('');
  const [removing, setRemoving] = useState<string | null>(null);
  const [showScope, setShowScope] = useState(false);
  // the approved reply classes are changed by approve / demote (BotReplyClasses), not here:
  // left out of what is saved, and the backend keeps them when a saved policy has none
  const editable = useMemo<Omit<BotPolicy, 'auto_classes'> | null>(() => {
    if (!bot.policy) return null;
    const { auto_classes: _kept, ...rest } = bot.policy;
    return rest;
  }, [bot.policy]);
  const storedPolicy = editable ? JSON.stringify(editable, null, 2) : '';
  // reset the editors only when the stored values change (a refetch builds new objects with
  // the same content, which must not wipe what the person is typing)
  useEffect(() => {
    setGoal(bot.goal?.said ?? '');
    setEditingGoal(false);
    setPolicyText(storedPolicy);
    setRemoving(null);
  }, [bot.id, bot.goal?.said, storedPolicy]);

  const [policyNote, setPolicyNote] = useState<{ saved: true } | { error: string } | null>(null);
  const savePolicyText = () => run(async () => {
    setPolicyNote(null);
    let parsed: unknown;
    try {
      parsed = JSON.parse(policyText);
    } catch {
      setPolicyNote({ error: t('ui.BotsOverlay.policyNotJson') });
      throw new Error(t('ui.BotsOverlay.policyNotJson'));
    }
    try {
      await botsService.setPolicy(bot.id, parsed);
    } catch (e) {
      setPolicyNote({ error: t('ui.BotsOverlay.policyNotSaved', { reason: errorText(e) }) });
      throw e;
    }
    setPolicyNote({ saved: true });
  });
  const setMode = (action: string, mode: 'auto' | 'person') => {
    if (!editable) return;
    void run(() => botsService.setPolicy(bot.id, { ...editable, act: { ...editable.act, [action]: mode } }));
  };

  const noGoal = !bot.goal;
  const goalChanged = goal.trim() !== (bot.goal?.said ?? '').trim();
  const inputName = (k: string) => t(`ui.BotsOverlay.input_${k}`, { defaultValue: k });
  const inputsHere = bot.accepted.inputs ?? bot.definition.inputs;
  const notAccepted = bot.definition.inputs.filter((k) => !inputsHere.includes(k));
  const offers = bot.offers ?? [];
  const changedKinds = bot.records_changed ?? [];
  const runsAt = bot.home?.accepted ? bot.home.runs_at : null;
  const place = placeLabel(runsAt ?? bot.runtime ?? 'local', t);
  const homeReasons = unmetWords(bot.home?.unmet, bot.home?.reasons, bot.home?.home ?? bot.runtime, t);
  const delegated = Object.entries(bot.delegate ?? {});
  const current = bot.current;
  const shownScripts = Object.fromEntries((current?.scripts ?? []).map((s) => [s.measure, s.sha ?? '']));
  const scriptsReadable = !!current && current.scripts.every((s) => !!s.sha);
  // what is on disk is not what was accepted (or nothing was): Accept stands out
  const sopDiffers = !!current?.sop.sha && !!bot.accepted.sop_sha && current.sop.sha !== bot.accepted.sop_sha;
  const scriptsDiffer = (current?.scripts ?? []).some((s) => !!s.sha && bot.accepted.scripts[s.measure] !== s.sha);
  const needsAccept = !!current && (!bot.accepted.at || sopDiffers || scriptsDiffer);
  const act = editable ? Object.entries(editable.act) : [];
  const brains = bot.policy?.read.brains;
  const personal = bot.policy?.read.personal ?? [];
  const review = isReviewBot(bot);
  const scope = bot.review_scope ?? [];
  const watch = { people: bot.watch?.people ?? [], projects: bot.watch?.projects ?? [] };
  const saveWatch = (kind: 'people' | 'projects', next: string[]) => {
    void run(() => botsService.setWatch(bot.id, { ...watch, [kind]: next }));
  };

  const acceptButton = (
    <button type="button" className={`btn-sm ${needsAccept ? 'btn-primary' : 'btn-ghost'} self-start`} data-testid="bot-accept"
      disabled={busy || !current?.sop.sha || !scriptsReadable}
      onClick={() => run(() => botsService.accept(bot.id, { sop_sha: current?.sop.sha ?? '', scripts: shownScripts,
        ...(current?.method?.sha ? { method_sha: current.method.sha } : {}) }))}>
      {t('ui.BotsOverlay.accept')}</button>
  );

  return (
    <div className="flex max-w-4xl flex-col @container" data-testid="bot-settings">
      {noGoal && (
        <div className="mb-2 rounded-lg border px-4 py-3 text-body" data-testid="bot-settings-no-goal"
          style={{ borderColor: 'color-mix(in srgb, var(--color-status-warning) 40%, transparent)',
                   background: 'color-mix(in srgb, var(--color-status-warning) 8%, transparent)' }}>
          <span className="font-semibold text-[var(--color-status-warning)]">{t('ui.BotSettings.noGoalTitle')}</span>{' '}
          <span className={muted}>{bot.policy && bot.accepted.at ? t('ui.BotSettings.noGoalReady') : t('ui.BotSettings.noGoalBody')}</span>
        </div>
      )}
      {bot.status === 'changed' && (
        <section className="mb-2 flex flex-col gap-2 rounded-lg p-3" data-testid="bot-records-changed"
          style={{ background: 'color-mix(in srgb, var(--color-status-error) 8%, transparent)' }}>
          <SectionLabel>{t('ui.BotsOverlay.recordsChanged')}</SectionLabel>
          <p className="text-body">{statusReason(bot, t)}</p>
          <p className={`text-small ${muted}`}>{t('ui.BotsOverlay.recordsChangedHint')}</p>
          {/* what a confirm would keep, shown whole where it is not elsewhere on the page */}
          {changedKinds.includes('goal') && (
            <div className="flex flex-col gap-2" data-testid="bot-changed-goal">
              <span className="text-small font-semibold">{t('ui.BotsOverlay.goal')}</span>
              <p className="text-body border-l-2 border-[var(--color-primary)] pl-3">{bot.goal?.said ?? '—'}</p>
              <textarea className={field} rows={2} value={goal} onChange={(e) => setGoal(e.target.value)}
                aria-label={t('ui.BotsOverlay.goal')} data-testid="bot-changed-goal-input" />
              <button type="button" className="btn-sm btn-ghost self-start" disabled={busy || !goal.trim()} data-testid="bot-changed-goal-save"
                onClick={() => run(() => botsService.setGoal(bot.id, goal))}>{t('ui.BotsOverlay.saveGoal')}</button>
            </div>
          )}
          {changedKinds.includes('accepted') && (
            <div className="flex flex-col gap-1" data-testid="bot-changed-accepted">
              <span className="text-small font-semibold">{t('ui.BotsOverlay.sop')}</span>
              <pre className={pre}>{bot.accepted_sop ?? '—'}</pre>
              <span className={`text-small ${muted}`}>{t('ui.BotsOverlay.changedScripts', {
                scripts: Object.keys(bot.accepted.scripts).join(', ') || '—',
                inputs: (bot.accepted.inputs ?? []).map(inputName).join(', ') || '—',
              })}</span>
            </div>
          )}
          {changedKinds.includes('definition') && (
            <div className="flex flex-col gap-1" data-testid="bot-changed-definition">
              <span className="text-small font-semibold">{t('ui.BotsOverlay.changedDefinition')}</span>
              <pre className={pre}>{bot.definition_text ?? '—'}</pre>
            </div>
          )}
          <button type="button" className="btn-sm btn-primary self-start" disabled={busy} data-testid="bot-records-confirm"
            onClick={() => run(() => botsService.confirmRecords(bot.id))}>{t('ui.BotsOverlay.confirmRecords')}</button>
        </section>
      )}

      <Row label={t('ui.BotsOverlay.goal')} hint={t('ui.BotSettings.goalHint')} testid="bot-settings-goal">
        {bot.goal && !editingGoal ? (
          <>
            <p className="text-body border-l-2 border-[var(--color-primary)] pl-3" data-testid="bot-goal-current">{bot.goal.said}</p>
            <span className={`flex items-center gap-2 text-small ${muted}`}>
              {bot.goal.at && t('ui.BotSettings.goalWritten', { time: fmtTs(bot.goal.at) })}
              <button type="button" className="btn-sm btn-ghost" data-testid="bot-goal-edit-open"
                onClick={() => { setEditingGoal(true); setTimeout(() => goalRef.current?.focus(), 0); }}>
                {t('ui.BotSettings.change')}</button>
            </span>
          </>
        ) : (
          <>
            <textarea ref={goalRef} className={`${field} max-w-2xl`} rows={2} value={goal}
              onChange={(e) => setGoal(e.target.value)} aria-label={t('ui.BotsOverlay.goal')}
              placeholder={t('ui.BotSettings.goalPlaceholder')} data-testid="bot-goal-input" />
            {noGoal && bot.keeps && goal.trim() !== bot.keeps && (
              <span className={`text-small ${muted}`} data-testid="bot-goal-suggest">
                {t('ui.BotSettings.suggest')}{' '}
                <button type="button" className="text-[var(--color-primary)] hover:underline" data-testid="bot-goal-suggest-use"
                  onClick={() => { setGoal(bot.keeps); goalRef.current?.focus(); }}>{bot.keeps}</button>
                {' '}{t('ui.BotSettings.suggestHint')}
              </span>
            )}
            <span className="flex items-center gap-2">
              <button type="button" className="btn-sm btn-primary" disabled={busy || !goal.trim() || !goalChanged}
                data-testid="bot-goal-save" onClick={() => run(() => botsService.setGoal(bot.id, goal))}>
                {bot.goal ? t('ui.BotsOverlay.changeGoal') : t('ui.BotSettings.saveAndStart')}</button>
              {bot.goal && (
                <button type="button" className="btn-sm btn-ghost" data-testid="bot-goal-edit-cancel"
                  onClick={() => { setGoal(bot.goal?.said ?? ''); setEditingGoal(false); }}>{t('ui.BotsOverlay.cancel')}</button>
              )}
            </span>
          </>
        )}
      </Row>

      <Row label={t('ui.BotSettings.running')} testid="bot-runtime">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-body" data-testid="bot-pause">
          <span className="font-medium" style={{ color: `var(${STATE_VAR[bot.status]})` }} data-testid="bot-run-state">
            ● {t(`ui.BotsOverlay.state_${bot.status}`)}</span>
          {/* without a goal the line above the rows says why it does not run */}
          <span className={`min-w-0 text-small ${muted}`}>{noGoal ? t('ui.BotSettings.runsOn', { place }) : `${t('ui.BotSettings.runsOn', { place })} · ${verdict}`}</span>
          {canPause && (
            <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid="bot-pause-toggle"
              onClick={() => run(() => botsService.setPaused(bot.id, !bot.paused))}>
              {bot.paused ? t('ui.BotsOverlay.resume') : t('ui.BotsOverlay.pause')}
            </button>
          )}
        </div>
        {runsAt && runsAt !== 'local' && (
          <span className={`text-small ${muted}`} data-testid="bot-runs-at">{t('ui.BotsOverlay.runsAt', { place: placeLabel(runsAt, t) })}</span>
        )}
        {homeReasons.map((r) => (
          <span key={r} className="text-small text-[var(--color-status-error)]" data-testid="bot-unmet-need">{r}</span>
        ))}
        {delegated.map(([step, places]) => (
          <span key={step} className={`text-small ${muted}`} data-testid={`bot-delegate-${step}`}>
            {t(`ui.BotsOverlay.delegate_${step}`, { places: places.map((pl) => placeLabel(pl, t)).join(', ') })}
          </span>
        ))}
        {/* what it published in the person's name, beside Pause (what stops it); folded:
            a busy Bot's list is long */}
        {review && (
          <details data-testid="bot-published-fold">
            <summary className={`cursor-pointer text-small ${muted}`}>{t('ui.BotSettings.publishedFold')}</summary>
            <div className="pt-2"><PublishedComments bot={bot} t={t} /></div>
          </details>
        )}
      </Row>

      <Row label={t('ui.BotSettings.mayDo')} hint={t('ui.BotSettings.mayDoHint')} testid="bot-policy">
        {editable ? (
          <>
            <div className="grid max-w-xl grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-2" data-testid="bot-acts">
              {act.map(([a, mode]) => (
                <div key={a} className="contents">
                  <span className="text-body">{t(`ui.BotSettings.act_${a}`, { defaultValue: a })}</span>
                  <ModeSwitch action={a} mode={mode} busy={busy} onSet={(m) => setMode(a, m)} t={t} />
                </div>
              ))}
            </div>
            {editable.escalate.length > 0 && (
              <span className={`text-small ${muted}`} data-testid="bot-escalate">{t('ui.BotSettings.alwaysAsks', {
                items: editable.escalate.map((e) => t(`ui.BotSettings.escalate_${e}`, { defaultValue: e })).join(t('ui.BotSettings.listSep')),
              })}</span>
            )}
          </>
        ) : <Hint>{t('ui.BotsOverlay.noPolicy')}</Hint>}
        <BotReplyClasses classes={bot.reply_classes} sends={bot.auto_sends} busy={busy}
          onDemote={(classId, why, send) => { void run(() => botsService.demoteClass(bot.id, classId, why, send)); }} />
      </Row>

      {review && (
        <Row label={t('ui.BotSettings.reviews')} testid="bot-settings-review">
          <span className="flex items-center gap-2 text-body">
            {t('ui.BotSettings.scopeCount', { count: scope.length })}
            {scope.length > 0 && (
              <button type="button" className="btn-sm btn-ghost" aria-expanded={showScope} data-testid="bot-scope-toggle"
                onClick={() => setShowScope((v) => !v)}>{showScope ? t('ui.BotSettings.fold') : t('ui.BotSettings.unfold')}</button>
            )}
          </span>
          {showScope && (
            <ul className="columns-2 gap-6 font-mono text-small @max-[640px]:columns-1" data-testid="bot-scope-list">
              {scope.map((p) => <li key={p}>{p}</li>)}
            </ul>
          )}
          {bot.review && <ReviewBarLine bar={bot.review} t={t} />}
        </Row>
      )}

      <Row label={t('ui.BotSettings.watches')} testid="bot-inputs-row">
        {/* the inputs the person accepted; their channels are on the Sources page */}
        <div className="flex flex-wrap items-center gap-1.5" data-testid="bot-inputs">
          {inputsHere.map((k) => (
            <span key={k} className={chip} data-testid={`bot-input-${k}`}>
              {inputName(k)}
              {removing !== k && !(isInbox && k === 'inbox') && (
                <button type="button" className={`${muted} hover:text-[var(--color-text)]`} disabled={busy || inputsHere.length < 2}
                  title={inputsHere.length < 2 ? t('ui.BotsOverlay.lastInput') : t('ui.BotsOverlay.removeInput')}
                  aria-label={t('ui.BotsOverlay.removeInput')} data-testid={`bot-input-remove-${k}`}
                  onClick={() => setRemoving(k)}>×</button>
              )}
            </span>
          ))}
          {notAccepted.map((k) => (
            <span key={k} className={`${chip} border-dashed ${muted}`} data-testid={`bot-input-unaccepted-${k}`}>
              {t('ui.BotsOverlay.inputNotAccepted', { input: inputName(k) })}
              {offers.includes(k) && (
                <button type="button" className="text-[var(--color-primary)]" disabled={busy} data-testid={`bot-add-${k}`}
                  onClick={() => run(() => botsService.addInput(bot.id, k))}>{t('ui.BotsOverlay.addInput', { input: inputName(k) })}</button>
              )}
            </span>
          ))}
          {offers.filter((k) => !notAccepted.includes(k)).map((k) => (
            <button key={k} type="button" className={`${chip} border-dashed ${muted}`} disabled={busy} data-testid={`bot-add-${k}`}
              title={t(`ui.BotsOverlay.addHint_${k}`, { defaultValue: '' }) || undefined}
              onClick={() => run(() => botsService.addInput(bot.id, k))}>+ {inputName(k)}</button>
          ))}
        </div>
        {removing && (
          <span className="flex flex-wrap items-center gap-2 text-small" data-testid={`bot-input-remove-ask-${removing}`}>
            <span>{t('ui.BotsOverlay.removeInputAsk', { input: inputName(removing) })}</span>
            <button type="button" className="btn-sm btn-danger" disabled={busy} data-testid={`bot-input-remove-confirm-${removing}`}
              onClick={() => { const k = removing; setRemoving(null); void run(() => botsService.removeInput(bot.id, k)); }}>
              {t('ui.BotsOverlay.removeInput')}</button>
            <button type="button" className="btn-sm btn-ghost" data-testid={`bot-input-remove-cancel-${removing}`}
              onClick={() => setRemoving(null)}>{t('ui.BotsOverlay.cancel')}</button>
          </span>
        )}
        {bot.definition.triggers.length > 0 && (
          <span className={`text-small ${muted}`} data-testid="bot-triggers">{triggerWords(bot.definition.triggers, inputName, t)}</span>
        )}
        {bot.definition.problems.map((p) => <span key={p} className="text-small text-[var(--color-status-error)]">{p}</span>)}
        <div className="mt-2 flex flex-col gap-1.5" data-testid="bot-watch">
          <span className={`text-small ${muted}`}>{t('ui.BotSettings.watchTitle')}</span>
          <WatchList kind="people" names={watch.people} busy={busy} onSave={(n) => saveWatch('people', n)} t={t} />
          <WatchList kind="projects" names={watch.projects} busy={busy} onSave={(n) => saveWatch('projects', n)} t={t} />
        </div>
      </Row>

      {bot.policy && (
        <Row label={t('ui.BotSettings.mayRead')} testid="bot-settings-read">
          <span className={`text-small ${muted}`}>{t('ui.BotSettings.brains')}</span>
          <div className="flex flex-wrap gap-1.5" data-testid="bot-read-brains">
            {brains === 'all' ? <span className={chip}>{t('ui.BotSettings.allBrains')}</span>
              : (brains ?? []).length ? (brains as string[]).map((b) => <span key={b} className={chip}>{b}</span>)
                : <span className={`text-small ${muted}`}>{t('ui.BotSettings.none')}</span>}
          </div>
          <span className={`text-small ${muted}`}>{t('ui.BotSettings.personal')}</span>
          <div className="flex flex-wrap gap-1.5" data-testid="bot-read-personal">
            {personal.length ? personal.map((p) => (
              <span key={p} className={chip}>{t(`ui.BotSettings.personal_${p}`, { defaultValue: p })}</span>
            )) : <span className={`text-small ${muted}`}>{t('ui.BotSettings.none')}</span>}
          </div>
        </Row>
      )}

      <Row label={t('ui.BotSettings.how')} hint={t('ui.BotSettings.howHint')} testid="bot-accepted">
        <span className="text-body">
          {bot.accepted.at ? t('ui.BotsOverlay.acceptedAt', { time: fmtTs(bot.accepted.at) }) : t('ui.BotsOverlay.notAccepted')}
        </span>
        {(sopDiffers || scriptsDiffer) && (
          <span className="text-small text-[var(--color-status-warning)]" data-testid="bot-sop-differs">{t('ui.BotsOverlay.sopDiffers')}</span>
        )}
        {needsAccept && acceptButton}
        {current && (
          <details data-testid="bot-sop-details">
            <summary className={`cursor-pointer text-small ${muted}`}>{t('ui.BotSettings.fullText')}</summary>
            <div className="flex flex-col gap-2 pt-2">
              <pre className={pre} data-testid="bot-current-sop">{current.sop.text ?? t('ui.BotsOverlay.sopUnreadable')}</pre>
              {current.scripts.map((s) => (
                <div key={s.measure} className="flex flex-col gap-1">
                  <span className="font-mono text-small">{s.measure}</span>
                  <pre className={pre} data-testid={`bot-current-script-${s.measure}`}>{s.code ?? t('ui.BotsOverlay.sopUnreadable')}</pre>
                </div>
              ))}
              {current.scripts.length > 0 && <SandboxNote sandbox={bot.measure_sandbox} t={t} />}
              {current.method && (
                <div className="flex flex-col gap-1">
                  <span className="font-mono text-small">{t('ui.BotDrafts.method', { name: current.method.name })}</span>
                  <pre className={pre} data-testid="bot-current-method">{current.method.text ?? current.method.why ?? t('ui.BotsOverlay.sopUnreadable')}</pre>
                </div>
              )}
              {!needsAccept && acceptButton}
            </div>
          </details>
        )}
      </Row>

      {wakes && <div className="border-b border-[var(--color-border)] py-4">{wakes}</div>}

      <Row label={t('ui.BotSettings.advanced')} testid="bot-advanced">
        <details data-testid="bot-policy-advanced">
          <summary className={`cursor-pointer text-small ${muted}`}>{t('ui.BotSettings.policyJson')}</summary>
          <div className="flex flex-col gap-2 pt-2">
            <textarea className={`${field} font-mono text-small`} rows={10} value={policyText}
              onChange={(e) => setPolicyText(e.target.value)} aria-label={t('ui.BotsOverlay.policy')} data-testid="bot-policy-input" />
            <button type="button" className="btn-sm btn-ghost self-start" disabled={busy || !policyText.trim()} data-testid="bot-policy-save"
              onClick={() => { void savePolicyText(); }}>{t('ui.BotsOverlay.savePolicy')}</button>
            {policyNote && ('error' in policyNote
              ? <span className="text-small text-[var(--color-status-error)]" data-testid="bot-policy-note">{policyNote.error}</span>
              : <span className={`text-small ${muted}`} data-testid="bot-policy-note">{t('ui.BotsOverlay.policySaved')}</span>)}
          </div>
        </details>
      </Row>
    </div>
  );
}
