/**
 * BotReviewSources — the "Code review" sources, in a review Bot's settings and on the Add page (design
 * docs/design/2026-12-08-bots-review.md §4): the sources a review Bot reads its changes from.
 *
 * The group answers "does each review source work, and what do I do?": one row per
 * registered source (GET /bots/review-sources), in the channel rows' shape (ChannelSettings):
 * its name, what it reads as, and one short state on the right: ready (its last read
 * worked), not read yet (set up, no read since the app started: "set up" for GitHub is only
 * an installed gh, never a checked login), not set up, or "needs you" with the fix its last
 * failed read named and why on the lines under the name. GitHub uses the person's gh
 * login, so its row has nothing to set. The internal review system's row (source `crux`)
 * has a small form behind its button: alias, review host and one checkbox, "Also review my
 * own changes" (own_changes: the person's own queue is read too; it starts as the list says
 * it is saved), sent together with PUT /bots/review-sources/crux; the backend saves them
 * only after one read of the review queue with them works (their own queue too when ticked), and the row says what was saved or the reason it was refused (kept
 * by the row, so closing the form or a failed re-read of the list never loses it; the
 * button is off while the check runs, the fields only read-only, so the focus stays on
 * them; a "saved" line goes once the row says a later read failed). Escape closes the form,
 * not the overlay, and does nothing while a check runs. The list does not carry the saved alias and host
 * (the reads of this page are any caller's), so the form starts empty and says the saved
 * pair is kept until a new one checks out.
 *
 * @exports ReviewSourcesGroup
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { overlayQuery } from './overlayQueries';
import { useEscape } from '../../hooks/useLayer';
import { OverlayError, OverlayLoading } from './OverlayState';
import { Avatar, channelIcon, channelVar } from '../inbox/parts';
import { isApiError } from '../../services/api';
import { botsService, type ReviewSource } from '../../services/bots';

const CRUX = 'crux';
const GITHUB = 'github';

/** The backend's reason for a refusal (a 4xx says why), else *fallback*. */
const reasonOf = (e: unknown, fallback: string) =>
  (isApiError(e) && e.statusCode < 500 && e.message.trim() ? e.message : fallback);

type Tone = 'ok' | 'muted' | 'warn' | 'error';
const TONE_VAR: Record<Tone, string> = {
  ok: '--color-status-success', muted: '--color-text-muted', warn: '--color-status-warning', error: '--color-status-error',
};

export function ReviewSourcesGroup() {
  const { t } = useTranslation();
  const q = useQuery(overlayQuery.botReviewSources());
  return (
    <div className="mt-9" data-testid="bots-review-sources">
      <h2 className="mb-1 text-heading font-semibold text-[var(--color-text)]">{t('ui.BotReviewSources.title')}</h2>
      <p className="mb-3 text-small text-[var(--color-text-dim)]">{t('ui.BotReviewSources.sub')}</p>
      {q.isPending ? <OverlayLoading /> : !q.data ? (
        <OverlayError testid="bots-review-sources-error" message={t('ui.BotReviewSources.loadError')}
          onRetry={() => { void q.refetch(); }} />
      ) : (
        <>
          {/* a re-read that failed keeps the rows (and a form's result) on screen */}
          {q.isError && (
            <p className="mb-2 text-small text-[var(--color-text-muted)]" data-testid="bots-review-sources-stale">
              {t('ui.BotReviewSources.stale')}
            </p>
          )}
          {q.data.length === 0 ? (
            <p className="text-small text-[var(--color-text-muted)]">{t('ui.BotReviewSources.none')}</p>
          ) : (
            <ul className="flex flex-col gap-1">
              {q.data.map((s) => <SourceRow key={s.source} source={s} />)}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

/** A save's outcome, kept by the row: what was saved, or the reason it was refused. */
type Outcome = { saved: string } | { error: string } | null;

function SourceRow({ source: s }: { source: ReviewSource }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<Outcome>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const failing = s.configured && s.health != null && !s.health.ok;
  const ready = s.configured && s.health?.ok === true;
  const name = s.source === CRUX ? t('ui.BotReviewSources.cruxName')
    : s.source === GITHUB ? t('ui.BotReviewSources.githubName') : s.source;
  const sub = s.source === GITHUB ? t('ui.BotReviewSources.githubSub')
    : s.source === CRUX ? t('ui.BotReviewSources.cruxSub') : '';
  const [tone, state]: [Tone, string] = failing ? ['error', t('ui.BotReviewSources.needsYou')]
    : ready ? ['ok', t('ui.BotReviewSources.ready')]
      : s.configured ? ['muted', t('ui.BotReviewSources.notRead')]
        : ['warn', s.source === GITHUB ? t('ui.BotReviewSources.noGh') : t('ui.BotReviewSources.notSetUp')];
  const formId = `bots-review-form-${s.source}`;
  return (
    <li data-testid={`bots-review-source-${s.source}`}
      data-state={failing ? 'failing' : ready ? 'ready' : s.configured ? 'not_read' : 'not_set_up'}>
      <div className="flex items-center gap-3.5 rounded-xl p-3 hover:bg-[var(--color-hover)]">
        <Avatar name={name} size="sm" icon={s.source === GITHUB ? channelIcon(GITHUB) : 'rate_review'}
          colorVar={s.source === GITHUB ? channelVar(GITHUB) : undefined} />
        <span className="min-w-0 flex-1">
          <span className="block text-body font-semibold text-[var(--color-text)]">{name}</span>
          {sub && <span className="mt-0.5 block truncate text-small text-[var(--color-text-dim)]">{sub}</span>}
          {failing && s.health?.fix && (
            <span className="mt-0.5 block break-words font-mono text-small text-[var(--color-text-muted)]"
              data-testid="bots-review-source-fix">{s.health.fix}</span>
          )}
          {failing && s.health?.why && (
            <span className="mt-0.5 block break-words text-small text-[var(--color-text-muted)]"
              data-testid="bots-review-source-why">{s.health.why}</span>
          )}
          {failing && !s.health?.fix && !s.health?.why && (
            <span className="mt-0.5 block text-small text-[var(--color-text-muted)]" data-testid="bots-review-source-why">
              {s.source === CRUX ? t('ui.BotReviewSources.failedCrux') : t('ui.BotReviewSources.failedLater')}
            </span>
          )}
        </span>
        <span className="whitespace-nowrap text-small" style={{ color: `var(${TONE_VAR[tone]})` }}
          data-testid="bots-review-source-state">{state}</span>
        {s.source === CRUX && (
          <button ref={toggle} type="button" className="btn-md btn-ghost" aria-expanded={open} aria-controls={formId} disabled={busy}
            onClick={() => setOpen((o) => !o)} data-testid="bots-crux-toggle">
            {s.configured ? t('ui.BotReviewSources.change') : t('ui.BotReviewSources.setUp')}
          </button>
        )}
      </div>
      {s.source === CRUX && open && (
        <CruxForm id={formId} busy={busy} setBusy={setBusy} setOutcome={setOutcome} configured={s.configured}
          savedOwn={s.own_changes === true} onClose={() => { setOpen(false); toggle.current?.focus(); }} />
      )}
      {/* a "saved" line is over once a later read says the source fails */}
      {s.source === CRUX && outcome && !('saved' in outcome && failing) && (
        <div className="px-3 pb-3 pl-[54px]">
          {'saved' in outcome
            ? <p role="status" className="text-small text-[var(--color-status-success)]" data-testid="bots-crux-saved">{outcome.saved}</p>
            : <p role="alert" className="text-small text-[var(--color-status-error)]" data-testid="bots-crux-error">{outcome.error}</p>}
        </div>
      )}
    </li>
  );
}

/** The internal review system's alias and host, and whether the person's own changes are
 *  reviewed too, checked by the backend with one read. */
function CruxForm({ id, busy, setBusy, setOutcome, configured, savedOwn, onClose }: {
  id: string; busy: boolean; setBusy: (b: boolean) => void; setOutcome: (o: Outcome) => void;
  configured: boolean; savedOwn: boolean; onClose: () => void;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [alias, setAlias] = useState('');
  const [host, setHost] = useState('');
  const [own, setOwn] = useState(savedOwn);
  const first = useRef<HTMLInputElement>(null);
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => { first.current?.focus(); }, []);
  // Escape closes the form, not the overlay; while a check runs it does nothing (the
  // overlay stays open too, so the check's answer is not lost)
  useEscape(true, () => { if (!busy) onClose(); }, form);

  const save = async () => {
    if (busy || !alias.trim() || !host.trim()) return;
    setBusy(true);
    setOutcome(null);
    try {
      const got = await botsService.setCrux(alias.trim(), host.trim(), own);
      setOutcome({ saved: t(got.own_changes ? 'ui.BotReviewSources.savedOwn' : 'ui.BotReviewSources.saved',
        { alias: got.alias, host: got.host }) });
    } catch (e) {
      setOutcome({ error: reasonOf(e, t('ui.BotReviewSources.saveFailed')) });
    } finally {
      setBusy(false);
      void qc.invalidateQueries({ queryKey: overlayQuery.botReviewSources().queryKey });
    }
  };

  const input = 'mt-1 block w-full max-w-[460px] rounded-md border border-[var(--color-border)] bg-transparent px-2 py-1.5 font-mono text-small text-[var(--color-text)]';
  return (
    <form ref={form} id={id} className="flex flex-col gap-4 px-3 pb-3 pl-[54px]" data-testid="bots-crux-form"
      aria-busy={busy} onSubmit={(e) => { e.preventDefault(); void save(); }}>
      {configured && (
        <p className="text-small text-[var(--color-text-muted)]" data-testid="bots-crux-kept">{t('ui.BotReviewSources.kept')}</p>
      )}
      <label className="block text-small text-[var(--color-text-muted)]">
        {t('ui.BotReviewSources.alias')}
        <input ref={first} value={alias} readOnly={busy} autoComplete="off" spellCheck={false}
          onChange={(e) => setAlias(e.target.value)} data-testid="bots-crux-alias" className={input} />
      </label>
      <label className="block text-small text-[var(--color-text-muted)]">
        {t('ui.BotReviewSources.host')}
        <span className="ml-2 text-meta text-[var(--color-text-faint)]">{t('ui.BotReviewSources.hostHint')}</span>
        <input value={host} readOnly={busy} autoComplete="off" spellCheck={false}
          onChange={(e) => setHost(e.target.value)} data-testid="bots-crux-host" className={input} />
      </label>
      <label className="flex items-center gap-2 text-small text-[var(--color-text-muted)]">
        {/* read-only while the check runs, like the fields: a click then changes nothing */}
        <input type="checkbox" checked={own} aria-readonly={busy}
          onChange={(e) => { if (!busy) setOwn(e.target.checked); }} data-testid="bots-crux-own" />
        {t('ui.BotReviewSources.ownChanges')}
      </label>
      <div>
        {/* not disabled while it checks: the focus stays on it; save() ignores a second press */}
        <button type="submit" className="btn-sm btn-secondary" disabled={!alias.trim() || !host.trim()}
          aria-disabled={busy} data-testid="bots-crux-save">
          {busy ? t('ui.BotReviewSources.checking') : t('ui.BotReviewSources.save')}
        </button>
      </div>
    </form>
  );
}
