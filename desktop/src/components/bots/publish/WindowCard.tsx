/**
 * WindowCard: the note is in the platform's page and what is left is the person's: the steps
 * with the one they are at, a control the window leaves to them by the page's own word for it, the words to copy
 * for it, and the two ways it ends (it was published, or not now). `Steps` is also how a note
 * being written says where it is.
 *
 * @exports WindowCard, WritingCard, Steps, askOf, askText, Step
 */
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { useQuery } from '@tanstack/react-query';
import { copyToClipboard } from '../../../utils/clipboard';
import { overlayQuery } from '../../layout/overlayQueries';
import { clockTime } from '../../inbox/parts';
import { Act, Icon } from '../../look';
import { RUN_STEPS, pictureUrl, socialService, type NoteRow, type SocialRun, type WindowStep } from '../../../services/social';
import { useArrive, useBots } from '../kit';
import { usePublish } from './api';
import { FIELDS, textOf, type Field } from './model';
import { formText, lineName } from './words';

export interface Step { id: string; label: string; state: 'todo' | 'now' | 'done' | 'person'; note?: string; yours?: boolean }
const MARK: Record<Step['state'], string> = { done: 'check_circle', now: 'pending', todo: 'radio_button_unchecked', person: 'touch_app' };

/** `tiles`: side by side; else one below the other. `yours`: the person's turn. */
export function Steps({ steps, tiles }: { steps: Step[]; tiles?: boolean }) {
  const { t } = useTranslation();
  return (
    <ol className={tiles ? 'pb-tiles' : 'pb-steps'} data-testid="publish-steps">
      {steps.map((s) => (
        <li key={s.id} data-state={s.state} data-yours={s.yours || undefined} aria-current={s.state === 'now' ? 'step' : undefined} data-testid={`publish-step-${s.id}`}>
          <Icon n={s.yours ? MARK.person : MARK[s.state]} /><span>{s.label}<span className="sr-only">{t('ui.Bots.colon')}{t(`ui.Publish.state_${s.yours ? 'person' : s.state}`)}</span>{s.note && <small>{s.note}</small>}</span>
        </li>
      ))}
    </ol>
  );
}

/** What is asked of the person now: something, or to leave the window alone while it is filled.
 *  A control left to them comes before "publish", or the post goes out without it. */
export function askOf(steps: WindowStep[]): 'opening' | 'filling' | 'files' | 'left' | 'sign_in' | 'choose' | 'publish' {
  const now = steps.find((s) => s.state === 'now')?.id;
  const left = steps.filter((s) => s.state === 'person');
  if (!now || now === 'publish') {
    if (left.some((s) => s.id === 'upload')) return 'files';
    return left.length ? 'left' : now ?? 'opening';
  }
  return now === 'sign_in' || now === 'choose' ? now : 'filling';
}
/** While these are so, nothing invites a click into the window. */
const HANDS_OFF = new Set(['opening', 'filling']);
/** Steps only the person can do. */
const THEIRS = new Set<WindowStep['id']>(['sign_in', 'choose', 'publish']);

/** The words the platform's page has over the fields a note has text for. */
const FIELD_OF: Record<string, Field | undefined> = { 标题: 'title', 正文: 'body', 话题: 'tags' };
/** The page's title while the window is open: what is to be done there now. */
export const askText = (steps: WindowStep[], name: string, t: TFunction) =>
  t(`ui.Publish.head_${askOf(steps)}`, { name, what: steps.filter((s) => s.state === 'person').map((s) => s.what).filter(Boolean).join(t('ui.Bots.listSep')) });

export function WindowCard({ note }: { note: NoteRow }) {
  const { t } = useTranslation();
  const { platform, name, page, run, busy } = usePublish();
  const { notify } = useBots();
  const whole = useQuery(overlayQuery.socialNote(platform, note.id)).data;
  const title = useArrive<HTMLHeadingElement>(note.id);
  const steps = page.window?.steps ?? [];
  const now = steps.find((s) => s.state === 'now');
  const left = steps.filter((s) => s.state === 'person');
  const missing = FIELDS.filter((f) => left.some((s) => s.what?.split('、').some((x) => FIELD_OF[x] === f)));
  const film = note.kind === 'film';
  // a sign-in is a step only when it is asked for; a film has no tab to choose
  const shown = steps.filter((s) => (s.id === 'sign_in' || (s.id === 'choose' && film) ? s.state === 'now' || s.state === 'person' : true));
  const label = (s: WindowStep) => {
    const params = { name, count: film ? 1 : note.pages ?? 0, tags: note.tags.length };
    if (s.id === 'upload' && film) return t(`ui.Publish.stepFilm_${s.state === 'done' ? 'done' : 'todo'}`);
    return t(`ui.Publish.step_${s.id}_${s.state === 'done' ? 'done' : 'todo'}`, params);
  };
  const copy = async (f: typeof FIELDS[number]) => {
    if (whole) notify(t(await copyToClipboard(textOf(whole, f)) ? 'ui.Publish.copied' : 'ui.Publish.copyFailed'));
  };
  return (
    <article className="lk-focus" data-hue={4} data-testid="publish-window" data-item-id={note.id}>
      <div className="pb-window">
        <img className="pb-cover" src={pictureUrl(platform, note, 1)} alt="" />
        <div className="min-w-0">
          <h3 className="bt-ask" ref={title} tabIndex={-1}>{note.title}</h3>
          <p className="bt-note">{[formText(note, t), lineName(page, note.line)].filter(Boolean).join(' · ')}</p>
        </div>
      </div>
      <Steps tiles steps={shown.map((s) => ({ id: s.id, state: s.state, label: label(s), yours: s.state === 'person' || (s.state === 'now' && THEIRS.has(s.id)),
        note: s.state === 'person' ? t('ui.Publish.leftToYou', { what: s.what ?? '' }) : undefined }))} />
      {(missing.length > 0 || (now?.id === 'publish' && !left.length)) && (
        <div className="pb-copy" data-loud={missing.length > 0 || undefined}>
          <span>{t(missing.length ? 'ui.Publish.copyForLeft' : 'ui.Publish.copyIfMissing')}</span>
          {(missing.length ? missing : FIELDS).map((f) => <Act key={f} small icon="content_copy" disabled={!whole} onClick={() => { void copy(f); }} data-testid={`publish-copy-${f}`}>{t(`ui.Publish.field_${f}`)}</Act>)}
        </div>
      )}
      <div className="lk-acts mt-4">
        <Act main={!HANDS_OFF.has(askOf(steps))} icon="open_in_browser" disabled={!!busy} onClick={() => { void run('front', () => socialService.window(platform, 'front')); }} data-testid="publish-front">{t('ui.Publish.toFront')}</Act>
        <Act icon="check" disabled={!!busy} onClick={() => { void run('published', () => socialService.setState(platform, note.id, 'published', note.state), t('ui.Publish.markedPublished')); }} data-testid="publish-done">{t('ui.Publish.alreadyOut')}</Act>
        <span className="lk-gap" />
        <Act icon="close" disabled={!!busy} onClick={() => { void run('later', () => socialService.setState(platform, note.id, 'ready', note.state)); }} data-testid="publish-later">{t('ui.Publish.notNow')}</Act>
      </div>
      <p className="bt-note">{t('ui.Publish.windowNote')}</p>
    </article>
  );
}

export function WritingCard({ run }: { run: SocialRun }) {
  const { t } = useTranslation();
  const { page } = usePublish();
  const topic = page.topics.find((x) => x.id === run.topic_id);
  const at = RUN_STEPS.indexOf(run.step as typeof RUN_STEPS[number]);
  return (
    <article className="lk-focus" data-hue={4} data-testid="publish-writing">
      <h3 className="bt-ask">{topic ? t('ui.Publish.writingTopic', { title: topic.title }) : t('ui.Publish.writingNow')}</h3>
      <Steps steps={RUN_STEPS.map((id, i) => ({ id, label: t(`ui.Publish.run_${id}`), state: at < 0 || i < at ? 'done' : i === at ? 'now' : 'todo' }))} />
      {run.installing && <p className="bt-note" data-testid="publish-installing">{t('ui.Publish.installing')}</p>}
      <p className="bt-note">{t('ui.Publish.writingSince', { time: clockTime(run.started_at) })}</p>
    </article>
  );
}
