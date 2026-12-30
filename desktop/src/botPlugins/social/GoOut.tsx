/**
 * GoOut: the way out of one post, by the person's own hands. By hand: its pictures' folder, each text
 * copied, the platform's page. Through the platform's own window: a text at a time, the next one of a
 * thread as an answer to the link they pasted, or copied when there is none. The one main button is
 * always the next of these; "it is out" is only ever theirs to say. What they have to tick there is
 * named in the platform's own words.
 *
 * @exports GoOut
 */
import { useId, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { copyToClipboard } from '../../utils/clipboard';
import { social, type Channel, type Post } from './routes';
import { useBots } from '../../components/bots/kit';
import { Act, Icon } from '../../components/look';
import type { NoteEditing } from './edit';
import { useSocial } from './api';
import { openNext, type Going } from './going';
import { nextPart, partField, parts } from './model';
import { inLanguage, named } from './words';

const FIELDS = ['title', 'body', 'tags'] as const;

export function GoOut({ post, channel: c, edit, going, setGoing, lead, stopped }: {
  post: Post; channel: Channel; edit: NoteEditing<string>; going: Going; setGoing: (g: Partial<Going> | null) => void; /** the card's next thing to do is here */ lead: boolean; /** something has to be put right first */ stopped: boolean;
}) {
  const { t, i18n } = useTranslation();
  const id = useId();
  const qc = useQueryClient();
  const { run, busy, name, bot } = useSocial();
  const { notify } = useBots();
  const at = nextPart(post) ?? 0;
  const of = parts(post);
  const platform = name(c.id);
  const off = !!busy || !bot.here || stopped;
  const copied = going.copied ?? [];
  const copy = async (f: string) => {
    const ok = await copyToClipboard(edit.text(f));
    notify(t(ok ? 'ui.Social.copied' : 'ui.Social.copyFailed'));
    if (ok) setGoing({ copied: [...new Set([...copied, f])] });
  };
  const open = () => { void openNext({ post, channel: c, n: at, qc, run, save: edit.save, set: setGoing }); };
  const opened = going.opened === at;
  const out = () => { void run('sent', async () => {
    if (!await edit.save()) return;
    await social.sent(c.id, post.id, at, going.url?.trim());
    setGoing(null);
    if (at + 1 < of) { setGoing({ on: true }); notify(t('ui.Social.oneIsOut', { n: at + 1 })); return; }
    // pressed by mistake: taken back at once
    notify(t('ui.Social.markedPublished'), () => { void run('back', () => social.setState(c.id, post.id, 'ready', 'published')); });
  }); };
  const label = c.ai_label?.must ? inLanguage(c.ai_label.say, i18n.language) : '';
  const tick = label && <p className="so-tick" data-testid="social-tick"><Icon n="label" size="xs" /><span>{label}</span></p>;
  const failed = going.failed && <p className="bt-note" data-tone="error" role="alert" data-testid="social-open-failed">{named(t, 'ui.Social.openFailed', { name: platform })}</p>;

  // the one before it is out without its link: the next one cannot be put under it by the window
  const before = at > 0 ? post.sent?.find((s) => s.n === at - 1) : undefined;
  const window_ = c.way === 'intent' && !(at > 0 && !before?.url);
  const steps: Array<{ key: string; done: boolean; title: string; note?: ReactNode; acts: (next: boolean) => ReactNode }> = [];
  if (c.way === 'intent') {
    const f = partField(at);
    if (window_) steps.push({ key: 'open', done: opened, title: of > 1 ? named(t, 'ui.Social.stepOpenN', { name: platform, n: at + 1, of }) : named(t, 'ui.Social.stepOpen', { name: platform }), note: at ? t('ui.Social.underLast') : named(t, 'ui.Social.pictureThere', { name: platform }),
        acts: (next) => <Act small main={next} icon="open_in_new" disabled={off} onClick={open} data-testid="social-open">{opened ? t('ui.Social.openAgain') : named(t, 'ui.Social.openIn', { name: platform })}</Act> });
    // where the window did not open it can be tried again, or the text goes there by hand
    if (!window_ || going.failed) steps.push({ key: 'copy', done: copied.includes(f), title: t('ui.Social.stepCopyN', { n: at + 1, of }), note: named(t, !at ? 'ui.Social.copyThere' : window_ ? 'ui.Social.copyAnswer' : 'ui.Social.copyUnder', { name: platform }),
        acts: (next) => <Act small main={next} icon="content_copy" disabled={off} onClick={() => { void copy(f); }} data-testid={`social-copy-${f}`}>{t('ui.Social.copyText')}</Act> });
  } else {
    if (post.kind !== 'posts') {
      steps.push({ key: 'folder', done: !!going.folder, title: t(post.kind === 'film' ? 'ui.Social.stepFilm' : 'ui.Social.stepFolder'), note: post.kind === 'film' ? undefined : t('ui.Social.folderNote', { count: post.pages ?? 0 }),
        acts: (next) => <Act small main={next} icon="folder_open" disabled={off} onClick={() => { void run('reveal', () => social.reveal(c.id, post.id)).then((ok) => { if (ok) setGoing({ folder: true }); }); }} data-testid="social-folder">{t('ui.Social.openFolder')}</Act> });
    }
    const fields = post.kind === 'posts' ? [partField(at)] : FIELDS.filter((f) => edit.text(f).trim());
    const all = fields.every((f) => copied.includes(f));
    // one copy at a time is on the clipboard: after the first the page is opened, then the others
    const nextCopy = copied.length && !opened ? undefined : fields.find((f) => !copied.includes(f));
    steps.push({ key: 'copy', done: all, title: t(fields.length > 1 ? 'ui.Social.stepCopy' : 'ui.Social.copyText'), note: fields.length > 1 ? t('ui.Social.copyNote') : undefined,
      acts: (next) => fields.map((f) => <Act key={f} small main={next && f === nextCopy} icon={copied.includes(f) ? 'check' : 'content_copy'} disabled={off} onClick={() => { void copy(f); }} data-testid={`social-copy-${f}`}>{f.startsWith('post-') ? t('ui.Social.copyText') : t(`ui.Social.field_${f}`)}</Act>) });
    steps.push({ key: 'open', done: opened, title: named(t, 'ui.Social.stepPage', { name: platform }), note: t('ui.Social.pageNote'),
      acts: (next) => <Act small main={next} icon="open_in_new" disabled={off} onClick={open} data-testid="social-open">{opened ? t('ui.Social.openAgain') : named(t, 'ui.Social.openIn', { name: platform })}</Act> });
  }
  // the first text is copied: now the page it goes into, before the other texts
  // with the page open and every text copied only the person's word is left, whether they needed the folder or not
  const over = c.way !== 'intent' && opened && steps.every((s) => s.done || s.key === 'folder');
  const next = over ? undefined : c.way !== 'intent' && copied.length > 0 && !opened && !going.failed && steps.slice(0, -2).every((s) => s.done) ? 'open' : steps.find((s) => !s.done && !(s.key === 'open' && going.failed))?.key;
  return (
    <section className="so-go" aria-label={named(t, 'ui.Social.goingTo', { name: platform })} data-testid="social-go">
      <header><h4>{named(t, 'ui.Social.goingTo', { name: platform })}</h4><Act small icon="close" aria-label={t('ui.Social.close')} title={t('ui.Social.close')} onClick={() => setGoing({ on: false })} data-testid="social-go-close" /></header>
      <ol className="so-steps">
        {steps.map((s, i) => (
          <li key={s.key} data-done={s.done || undefined} data-testid={`social-step-${s.key}`} aria-current={lead && next === s.key ? 'step' : undefined}>
            <i aria-hidden>{s.done ? <Icon n="check" size="xs" /> : i + 1}</i>
            <div className="min-w-0 flex-1"><b>{s.title}</b>{s.done && <span className="sr-only"> {t('ui.Social.state_done')}</span>}{s.note && <small>{s.note}</small>}{s.key === 'open' && !opened && tick}</div>
            <div className="lk-acts">{s.acts(lead && next === s.key)}</div>
          </li>
        ))}
        <li data-testid="social-step-out" aria-current={lead && !next ? 'step' : undefined}>
          <i aria-hidden>{steps.length + 1}</i>
          <div className="min-w-0 flex-1">
            <b>{t(at + 1 < of ? 'ui.Social.stepOutN' : 'ui.Social.stepOut', { n: at + 1 })}</b>
            {opened && tick}
            <label htmlFor={id}><small>{t(at + 1 < of && c.way === 'intent' ? 'ui.Social.linkForNext' : 'ui.Social.linkHint')}</small></label>
            <input id={id} className="pb-input" type="url" inputMode="url" autoComplete="off" spellCheck={false} value={going.url ?? ''} placeholder={t('ui.Social.linkPlace')} onChange={(e) => setGoing({ url: e.target.value })} data-testid="social-link" />
          </div>
          <div className="lk-acts"><Act small main={lead && !next} icon="check" disabled={off} onClick={out} data-testid="social-out">{t(at + 1 < of ? 'ui.Social.outN' : 'ui.Social.out', { n: at + 1 })}</Act></div>
        </li>
      </ol>
      {failed}
    </section>
  );
}
