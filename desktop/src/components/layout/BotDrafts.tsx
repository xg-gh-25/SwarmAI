/**
 * BotDrafts — adding a Bot from a template and enabling a draft, in the Bots overlay
 * (design docs/design/2026-12-01-bots-entry.md §4, §4A.3).
 *
 * - `BotTemplatesPane`: the left list's "＋ Add a Bot": first "build one in chat" (design
 *   2026-12-01-bots-entry-closeout §5.5: a fixed request, in the UI language, put into the
 *   chat's input with `onDispatch(prompt, {autoSend: false})`, never sent; the overlay
 *   closes once it landed; with no chat to take it the button is off and says why; it is the
 *   page's main action once every template is added), then each shipped template with what
 *   it does, its inputs (ready on this machine or not), its measures and whether it is
 *   added. Add copies the template
 *   (POST /bots/templates/{id}): the Bot is a draft, nothing runs.
 * - `BotDraftPage`: a draft's page is its enable form, no tabs, everything shown whole (GET
 *   /bots/{id}/draft): the goal in your words (a chat draft's sentence is offered, said to
 *   be checked, only when it is whole sentences of a message you wrote in that chat; else
 *   you type it, and why is shown; left empty, the Bot works to its default goal, its
 *   definition's keeps line), the inputs and triggers, bot.yaml itself, whole, the SOP and
 *   every measure script (and whether they run sandboxed here, `SandboxNote`). Enable sends
 *   the form's goal with the hashes of bot.yaml, the SOP and the scripts shown; the backend
 *   refuses when a file changed since. The form's goal is the person's from the first read
 *   on: a read again (Reload, after such a refusal) shows the files as they are now and
 *   keeps what they typed; Discard puts the draft's own goal back. A draft with problems
 *   lists them and offers no Enable.
 *   A review draft (design 2026-12-08-bots-review §3.9) also shows what it reviews and the
 *   method it runs by (BotsReview.ReviewScope); a reply draft's form is unchanged.
 *
 * @exports BotTemplatesPane, BotDraftPage, SandboxNote
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { AxiosError } from 'axios';
import { overlayQuery, invalidateOverlay } from './overlayQueries';
import { OverlayError, OverlayLoading } from './OverlayState';
import { SectionLabel, StatusBadge, Hint } from '../overlay';
import { parseApiError } from '../../services/api';
import { botsService, type BotCard, type MeasureSandbox } from '../../services/bots';
import type { DispatchPrompt } from './overlayRegistry';
import { botsLoadError, type T } from './botsText';
import { ReviewScope, isReviewDraft } from './BotsReview';

const muted = 'text-[var(--color-text-muted)]';
const pre = 'font-mono text-small whitespace-pre-wrap rounded-md border border-[var(--color-border)] p-2 max-h-64 overflow-y-auto';

function errorText(e: unknown): string {
  const axiosLike = (e as { isAxiosError?: boolean })?.isAxiosError;
  return axiosLike ? parseApiError(e as AxiosError).message : String((e as Error)?.message ?? e);
}

/** Whether measure scripts run sandboxed here, beside the scripts a form accepts (backend
 *  core/bots/executor.measure_sandbox). */
export function SandboxNote({ sandbox, t }: { sandbox?: MeasureSandbox | null; t: T }) {
  if (!sandbox) return null;
  return (
    <span className={`text-small ${sandbox.sandboxed ? muted : 'text-[var(--color-status-warning)]'}`} data-testid="bot-measure-sandbox"
      data-sandboxed={sandbox.sandboxed ? 'true' : 'false'}>
      {sandbox.sandboxed ? t('ui.BotsOverlay.sandboxOn') : t('ui.BotsOverlay.sandboxOff', { why: sandbox.why })}
    </span>
  );
}

/** "Build one in chat" (closeout §5.5): a fixed request in the UI language (zh for zh-*,
 *  else English; t() falls back to English), never anything a Bot or model wrote. */
function BuildInChat({ onDispatch, close, primary }: { onDispatch?: DispatchPrompt; close?: () => void; primary: boolean }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const start = () => {
    if (!onDispatch) return;
    if (onDispatch(t('ui.BotDrafts.buildInChatPrompt'), { autoSend: false })) close?.();
    else setBusy(true);
  };
  return (
    <section className="flex flex-col gap-2 rounded-lg border border-[var(--color-border)] p-4" data-testid="bot-build-in-chat">
      <span className="text-heading font-semibold">{t('ui.BotDrafts.buildInChatTitle')}</span>
      <p className="text-body">{t('ui.BotDrafts.buildInChatHint')}</p>
      <button type="button" className={`btn-sm ${primary ? 'btn-primary' : 'btn-ghost'} self-start`} disabled={!onDispatch}
        data-testid="bot-build-in-chat-start" onClick={start}>{t('ui.BotDrafts.buildInChat')}</button>
      {!onDispatch && <span className={`text-small ${muted}`} data-testid="bot-build-in-chat-no-chat">{t('ui.BotDrafts.buildInChatNoChat')}</span>}
      {busy && onDispatch && <span className="text-small text-[var(--color-status-warning)]" role="alert"
        data-testid="bot-build-in-chat-busy">{t('ui.BotDrafts.buildInChatBusy')}</span>}
    </section>
  );
}

export function BotTemplatesPane({ onAdded, onDispatch, close }: {
  onAdded: (id: string) => void;
  /** Puts a prompt into the chat's input; absent when no chat can take one. */
  onDispatch?: DispatchPrompt;
  /** Closes the Bots overlay (after the request landed in the chat). */
  close?: () => void;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery(overlayQuery.botTemplates());
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const add = async (id: string) => {
    setBusy(id);
    setError(null);
    try {
      const made = await botsService.addFromTemplate(id);
      await invalidateOverlay(qc, 'bots');
      onAdded(made);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  };
  if (q.isError && !q.data) {
    return <div className="px-6 py-5"><OverlayError testid="bots-templates-error" message={botsLoadError(q.error, 'templates', t)}
      onRetry={() => { void q.refetch(); }} /></div>;
  }
  if (!q.data) return <OverlayLoading />;
  // every template added already: building one in chat is what is left to do
  const allAdded = q.data.every((tpl) => tpl.added);
  return (
    <div className="flex-1 min-h-0 overflow-y-auto px-6 py-5" data-testid="bots-templates">
      <div className="flex flex-col gap-4 max-w-3xl">
        <BuildInChat onDispatch={onDispatch} close={close} primary={allAdded} />
        <SectionLabel>{t('ui.BotDrafts.templatesTitle')}</SectionLabel>
        <Hint>{t('ui.BotDrafts.templatesHint')}</Hint>
        {error && <div className="text-small text-[var(--color-status-error)]" role="alert">{error}</div>}
        {q.data.map((tpl) => (
          <section key={tpl.id} className="flex flex-col gap-2 rounded-lg border border-[var(--color-border)] p-4" data-testid={`bot-template-${tpl.id}`}>
            <div className="flex items-center gap-3">
              <span className="text-heading font-semibold flex-1 min-w-0 truncate">{tpl.name}</span>
              {tpl.added ? <StatusBadge tone="neutral">{t('ui.BotDrafts.added')}</StatusBadge> : (
                <button type="button" className="btn-sm btn-primary" disabled={busy !== null} data-testid={`bot-template-add-${tpl.id}`}
                  onClick={() => { void add(tpl.id); }}>{t('ui.BotDrafts.add')}</button>
              )}
            </div>
            <p className="text-body">{tpl.keeps}</p>
            <div className="flex flex-wrap items-center gap-2 text-small">
              {tpl.inputs.map((i) => (
                <span key={i.kind} data-testid={`bot-template-input-${i.kind}`} data-ready={i.ready ? 'true' : 'false'}
                  className={i.ready ? 'text-[var(--color-status-success)]' : 'text-[var(--color-status-error)]'}>
                  {t(`ui.BotsOverlay.input_${i.kind}`, { defaultValue: i.kind })} {i.ready ? '✓' : t('ui.BotDrafts.notConnected')}
                </span>
              ))}
              {tpl.measures.length > 0 && <span className={muted}>{t('ui.BotDrafts.measures', { measures: tpl.measures.join(', ') })}</span>}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}

export function BotDraftPage({ bot }: { bot: BotCard }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery(overlayQuery.botDraft(bot.id));
  const [goal, setGoal] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const view = q.data;
  // a chat draft's goal is offered only when it checked against the person's message;
  // otherwise the box starts empty and the person types the goal
  const goalCheck = view?.goal_check ?? null;
  const said = goalCheck?.ok === true && typeof view?.draft?.goal_said === 'string' ? view.draft.goal_said : '';
  // the goal box starts from the draft's value once per draft; a read again (Reload, or a
  // refetch) never wipes what the person typed
  const [startedFor, setStartedFor] = useState<string | null>(null);
  useEffect(() => {
    if (!view || startedFor === bot.id) return;
    setGoal(said);
    setStartedFor(bot.id);
  }, [view, bot.id, startedFor, said]);
  const discard = () => { setGoal(said); setError(null); };
  const [reloading, setReloading] = useState(false);
  const reload = async () => {
    setReloading(true);
    try {
      await q.refetch();
      setError(null);
    } finally {
      setReloading(false);
    }
  };

  if (q.isError && !view) {
    return <div className="px-6 py-5"><OverlayError testid="bot-draft-error" message={botsLoadError(q.error, 'draft', t)}
      onRetry={() => { void q.refetch(); }} /></div>;
  }
  if (!view) return <OverlayLoading />;

  const enable = async () => {
    setBusy(true);
    setError(null);
    try {
      await botsService.enable(bot.id, {
        goal, sop_sha: view.sop.sha ?? '',
        scripts: Object.fromEntries(view.scripts.map((s) => [s.measure, s.sha ?? ''])),
        goal_from: said && goal.trim() === said.trim() ? 'chat' : 'typed',
        definition_sha: view.definition_sha ?? '',
        // a review Bot's method is enabled only as the text this form shows
        ...(view.method ? { method_sha: view.method.sha } : {}),
      });
      await invalidateOverlay(qc, 'bots');
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  const editedForm = goal.trim() !== said.trim();

  return (
    <div className="flex-1 min-h-0 overflow-y-auto px-6 py-5" data-testid={`bot-draft-${bot.id}`}>
      <div className="flex flex-col gap-6 max-w-3xl">
        <header className="flex flex-col gap-1.5">
          <h3 className="text-title font-semibold truncate">{bot.name}</h3>
          <div className="flex items-center gap-2"><StatusBadge tone="warning">{t('ui.BotDrafts.draft')}</StatusBadge>
            <span className="text-body">{t('ui.BotDrafts.draftHint')}</span></div>
        </header>
        {error && (
          <div className="flex flex-col gap-2" data-testid="bot-draft-enable-failed">
            <div className="text-small text-[var(--color-status-error)]" role="alert" data-testid="bot-draft-enable-error">{error}</div>
            {/* a file changed after the form was opened: read it again, keeping the edits */}
            <button type="button" className="btn-sm btn-ghost self-start" disabled={reloading} data-testid="bot-draft-reload"
              onClick={() => { void reload(); }}>{t('ui.BotDrafts.reload')}</button>
          </div>
        )}
        {view.problems.length > 0 && (
          <section className="flex flex-col gap-1" data-testid="bot-draft-problems">
            <SectionLabel>{t('ui.BotDrafts.problems')}</SectionLabel>
            {view.problems.map((p) => <span key={p} className="text-small text-[var(--color-status-error)]">{p}</span>)}
          </section>
        )}
        <section className="flex flex-col gap-2">
          <SectionLabel>{t('ui.BotsOverlay.goal')}</SectionLabel>
          <Hint>{t('ui.BotDrafts.goalHint')} {t('ui.BotDrafts.goalOptional')}</Hint>
          <textarea className="rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] p-2 text-body" rows={2}
            value={goal} onChange={(e) => setGoal(e.target.value)} aria-label={t('ui.BotsOverlay.goal')} data-testid="bot-draft-goal" />
          {goalCheck?.ok === true && (
            <span className={`text-small ${muted}`} data-testid="bot-draft-goal-checked">
              {goal.trim() === said.trim() ? t('ui.BotDrafts.goalChecked') : t('ui.BotDrafts.goalEdited')}
            </span>
          )}
          {goalCheck?.ok === false && (
            <span className="text-small text-[var(--color-status-warning)]" data-testid="bot-draft-goal-unchecked">
              {t('ui.BotDrafts.goalUnchecked', { reason: goalCheck.reason ?? '' })}
            </span>
          )}
        </section>
        <section className="flex flex-col gap-1" data-testid="bot-draft-inputs">
          <SectionLabel>{t('ui.BotsOverlay.runtime')}</SectionLabel>
          <span className="text-small">{t('ui.BotDrafts.inputs', { inputs: view.inputs.map((k) => t(`ui.BotsOverlay.input_${k}`, { defaultValue: k })).join(', ') })}</span>
          <span className={`text-small ${muted}`}>{t('ui.BotsOverlay.triggers', {
            triggers: view.triggers.map((x) => (x.kind === 'timer' ? x.value : `${x.value} ↯`)).join(', '),
          })}</span>
          {/* bot.yaml whole: what is enabled is what is shown (its hash goes with Enable) */}
          <span className="font-mono text-small pt-1">{t('ui.BotDrafts.definitionFile')}</span>
          <pre className={pre} data-testid="bot-draft-definition">{view.definition}</pre>
        </section>
        {isReviewDraft(view) && <ReviewScope view={view} t={t} />}
        <section className="flex flex-col gap-2">
          <SectionLabel>{t('ui.BotsOverlay.sop')}</SectionLabel>
          <pre className={pre} data-testid="bot-draft-sop">{view.sop.text}</pre>
          {view.scripts.map((s) => (
            <div key={s.measure} className="flex flex-col gap-1">
              <span className="font-mono text-small">{s.measure}</span>
              <pre className={pre} data-testid={`bot-draft-script-${s.measure}`}>{s.code}</pre>
            </div>
          ))}
          {view.scripts.length > 0 && <SandboxNote sandbox={view.measure_sandbox} t={t} />}
        </section>
        <div className="flex items-center gap-2">
          {view.problems.length === 0 && (
            <button type="button" className="btn-md btn-primary" disabled={busy || reloading}
              data-testid="bot-draft-enable" onClick={() => { void enable(); }}>{t('ui.BotDrafts.enable')}</button>
          )}
          {editedForm && (
            <button type="button" className="btn-md btn-ghost" disabled={busy} data-testid="bot-draft-discard"
              onClick={discard}>{t('ui.BotDrafts.discard')}</button>
          )}
        </div>
      </div>
    </div>
  );
}
