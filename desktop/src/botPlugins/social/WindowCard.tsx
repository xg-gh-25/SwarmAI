/**
 * WindowCard: the note is in the platform's page and what is left is the person's: the steps
 * with the one they are at, a control the window leaves to them by the page's own word for it, the words to copy
 * for it, and the two ways it ends (it was published, or not now). `Steps` is also how a note
 * being written says where it is.
 *
 * @exports WindowCard, Steps, askOf, type Step
 */
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { copyToClipboard } from '../../utils/clipboard';
import { Act, Icon } from '../../components/look';
import { pictureUrl, social, type NoteRow, type WindowStep } from './routes';
import { useArrive, useBots } from '../../components/bots/kit';
import { useChannel, useSocial } from './api';
import { FIELDS, textOf, type Field } from './note';
import { formText } from './words';
import { noteQuery } from './queries';

export interface Step { id: string; label: string; state: 'todo' | 'now' | 'done' | 'person'; note?: string; yours?: boolean }
const MARK: Record<Step['state'], string> = { done: 'check_circle', now: 'pending', todo: 'radio_button_unchecked', person: 'touch_app' };

/** `tiles`: side by side; else one below the other. `yours`: the person's turn. */
export function Steps({ steps, tiles }: { steps: Step[]; tiles?: boolean }) {
  const { t } = useTranslation();
  return (
    <ol className={tiles ? 'pb-tiles' : 'pb-steps'} data-testid="publish-steps">
      {steps.map((s) => (
        <li key={s.id} data-state={s.state} data-yours={s.yours || undefined} aria-current={s.state === 'now' ? 'step' : undefined} data-testid={`publish-step-${s.id}`}>
          <Icon n={s.yours ? MARK.person : MARK[s.state]} /><span>{s.label}<span className="sr-only">{t('ui.Bots.colon')}{t(`ui.Social.state_${s.yours ? 'person' : s.state}`)}</span>{s.note && <small>{s.note}</small>}</span>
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
export function WindowCard({ note }: { note: NoteRow }) {
  const { t } = useTranslation();
  const { platform, name, window: shown_ } = useChannel();
  const { run, busy } = useSocial();
  const { notify } = useBots();
  const whole = useQuery(noteQuery(platform, note.id)).data;
  const title = useArrive<HTMLHeadingElement>(note.id);
  const steps = shown_?.steps ?? [];
  const now = steps.find((s) => s.state === 'now');
  const left = steps.filter((s) => s.state === 'person');
  const missing = FIELDS.filter((f) => left.some((s) => s.what?.split('、').some((x) => FIELD_OF[x] === f)));
  const film = note.kind === 'film';
  // a sign-in is a step only when it is asked for; a film has no tab to choose
  const shown = steps.filter((s) => (s.id === 'sign_in' || (s.id === 'choose' && film) ? s.state === 'now' || s.state === 'person' : true));
  const label = (s: WindowStep) => {
    const params = { name, count: film ? 1 : note.pages ?? 0, tags: note.tags.length };
    if (s.id === 'upload' && film) return t(`ui.Social.stepFilm_${s.state === 'done' ? 'done' : 'todo'}`);
    return t(`ui.Social.step_${s.id}_${s.state === 'done' ? 'done' : 'todo'}`, params);
  };
  const copy = async (f: typeof FIELDS[number]) => {
    if (whole) notify(t(await copyToClipboard(textOf(whole, f)) ? 'ui.Social.copied' : 'ui.Social.copyFailed'));
  };
  return (
    <article className="lk-focus" data-hue={4} data-testid="publish-window" data-item-id={note.id}>
      <div className="pb-window">
        <img className="pb-cover" src={pictureUrl(platform, note, 1)} alt="" />
        <div className="min-w-0">
          <h3 className="bt-ask" ref={title} tabIndex={-1}>{note.title}</h3>
          <p className="bt-note">{formText(note, t)}</p>
        </div>
      </div>
      <Steps tiles steps={shown.map((s) => ({ id: s.id, state: s.state, label: label(s), yours: s.state === 'person' || (s.state === 'now' && THEIRS.has(s.id)),
        note: s.state === 'person' ? t('ui.Social.leftToYou', { what: s.what ?? '' }) : undefined }))} />
      {(missing.length > 0 || (now?.id === 'publish' && !left.length)) && (
        <div className="pb-copy" data-loud={missing.length > 0 || undefined}>
          <span>{t(missing.length ? 'ui.Social.copyForLeft' : 'ui.Social.copyIfMissing')}</span>
          {(missing.length ? missing : FIELDS).map((f) => <Act key={f} small icon="content_copy" disabled={!whole} onClick={() => { void copy(f); }} data-testid={`publish-copy-${f}`}>{t(`ui.Social.field_${f}`)}</Act>)}
        </div>
      )}
      <div className="lk-acts mt-4">
        <Act main={!HANDS_OFF.has(askOf(steps))} icon="open_in_browser" disabled={!!busy} onClick={() => { void run('front', () => social.window(platform, 'front')); }} data-testid="publish-front">{t('ui.Social.toFront')}</Act>
        <Act icon="check" disabled={!!busy} onClick={() => { void run('published', () => social.setState(platform, note.id, 'published', note.state), t('ui.Social.markedPublished')); }} data-testid="publish-done">{t('ui.Social.alreadyOut')}</Act>
        <span className="lk-gap" />
        <Act icon="close" disabled={!!busy} onClick={() => { void run('later', () => social.setState(platform, note.id, 'ready', note.state)); }} data-testid="publish-later">{t('ui.Social.notNow')}</Act>
      </div>
      <p className="bt-note">{t('ui.Social.windowNote')}</p>
    </article>
  );
}
