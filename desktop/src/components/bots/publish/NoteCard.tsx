/**
 * NoteCard: a finished note, to be read as its readers will: the pages (or the film) at the
 * left, the words at the right, changed in place. One main button: fill the platform's page in
 * a window. While something stops that, the button says how many things and each is named.
 *
 * @exports NoteCard, Pictures
 */
import { useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { useDialogLayer } from '../../../hooks/useLayer';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { Act, Icon, Tag } from '../../look';
import { filmUrl, pictureUrl, socialService, type Note, type NoteRow } from '../../../services/social';
import { webUrl } from '../../inbox/parts';
import { OpenLink, useArrive, useBots } from '../kit';
import { isEnter, useNote, useNoteEdit, usePublish, type NoteEditing } from './api';
import { measure, problemsNow, type Field } from './model';
import { noteChatPrompt } from './prompts';
import { formText, lineName, problemText } from './words';

/** The pages of a note, one large and all of them below; a film plays in place. */
export function Pictures({ note }: { note: NoteRow | Note }) {
  const { t } = useTranslation();
  const { platform } = usePublish();
  const [at, setAt] = useState(1);
  const [broken, setBroken] = useState<ReadonlySet<string>>(new Set());
  const [large, setLarge] = useState(false);
  if (note.kind === 'film') {
    return <div className="pb-pics" data-hue={4}><video className="pb-page" controls preload="metadata" poster={pictureUrl(platform, note, 1)} src={filmUrl(platform, note)} aria-label={note.title} data-testid="publish-film" /></div>;
  }
  const n = note.pages ?? 0;
  const now = Math.min(at, n);
  if (!n) return <div className="pb-pics" data-hue={4}><div className="pb-page pb-none"><Icon n="image" size="md" /><span>{t('ui.Publish.noPages')}</span></div></div>;
  const src = pictureUrl(platform, note, now);
  const go = (to: number) => setAt(Math.min(n, Math.max(1, to)));
  return (
    <div className="pb-pics" data-hue={4} data-testid="publish-pages" onKeyDown={(e) => {
      const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
      if (step) { e.preventDefault(); go(now + step); }
    }}>
      <div className="pb-stage">
      {broken.has(src) ? <div className="pb-page pb-none"><Icon n="broken_image" size="md" /><span>{t('ui.Publish.pageUnread', { n: now })}</span></div>
        : (
          <button type="button" className="pb-open" aria-label={t('ui.Publish.enlarge')} title={t('ui.Publish.enlarge')} onClick={() => setLarge(true)} data-testid="publish-enlarge">
            <img className="pb-page" src={src} alt={t('ui.Publish.pageOf', { n: now, of: n })} data-testid="publish-page" onError={() => setBroken((b) => new Set([...b, src]))} />
            <span className="pb-zoom"><Icon n="zoom_in" /></span>
          </button>
        )}
        {n > 1 && <>
          <button type="button" className="pb-turn text-left" data-to="previous" aria-disabled={now === 1} aria-label={t('ui.Publish.previous')} title={t('ui.Publish.previous')} onClick={() => go(now - 1)} data-testid="publish-previous"><Icon n="chevron_left" size="md" /></button>
          <button type="button" className="pb-turn text-left" data-to="next" aria-disabled={now === n} aria-label={t('ui.Publish.next')} title={t('ui.Publish.next')} onClick={() => go(now + 1)} data-testid="publish-next"><Icon n="chevron_right" size="md" /></button>
        </>}
      </div>
      <div className="pb-thumbs">
        {Array.from({ length: n }, (_, i) => i + 1).map((i) => (
          <button key={i} type="button" className="pb-thumb" aria-current={i === now || undefined} aria-label={t('ui.Publish.pageOf', { n: i, of: n })} onClick={() => go(i)}>
            <img src={pictureUrl(platform, note, i)} alt="" loading="lazy" decoding="async" />
          </button>
        ))}
      </div>
      {large && <Large src={src} n={now} of={n} go={go} onClose={() => setLarge(false)} />}
    </div>
  );
}

/** One page as large as the window: its small words are to be proofread. */
function Large({ src, n, of, go, onClose }: { src: string; n: number; of: number; go: (to: number) => void; onClose: () => void }) {
  const { t } = useTranslation();
  const box = useRef<HTMLDivElement>(null);
  useDialogLayer(true, box, onClose);
  // outside the page: its scroll area would keep a fixed box inside itself
  return createPortal(
    <div ref={box} className="pb-large" role="dialog" aria-modal tabIndex={-1} aria-label={t('ui.Publish.pageOf', { n, of })} data-testid="publish-large" onClick={onClose}>
      <img src={src} alt="" />
      <div className="lk-acts" onClick={(e) => e.stopPropagation()}>
        <Act icon="chevron_left" disabled={n === 1} aria-label={t('ui.Publish.previous')} onClick={() => go(n - 1)} />
        <span>{n}/{of}</span>
        <Act icon="chevron_right" disabled={n === of} aria-label={t('ui.Publish.next')} onClick={() => go(n + 1)} data-testid="publish-large-next" />
        <Act icon="close" aria-label={t('ui.Publish.close')} onClick={onClose} data-testid="publish-large-close" />
      </div>
    </div>, document.body);
}

/** The words wait for the whole note; its pictures do not. */
export function NoteCard({ note: row }: { note: NoteRow }) {
  const { t } = useTranslation();
  const q = useNote(row);
  return (
    <article className="lk-focus pb-note" data-hue={4} data-testid="publish-note" data-item-id={row.id}>
      <Pictures note={q.data ?? row} />
      <div className="pb-words">
        {q.data ? <Words note={q.data} /> : q.isError
          ? <OverlayError compact message={t('ui.Publish.noteUnread')} onRetry={() => { void q.refetch(); }} /> : <OverlayLoading />}
      </div>
    </article>
  );
}

function Words({ note }: { note: Note }) {
  const { t } = useTranslation();
  const { platform, name, page, run, busy } = usePublish();
  const { toChat, putAway, notify } = useBots();
  const qc = useQueryClient();
  const edit = useNoteEdit(platform, note);
  const head = useArrive<HTMLHeadingElement>(note.id);
  const why = useId();
  const problems = problemsNow(note.problems, edit.edited, page.platform.limits);
  const clash = Object.keys(edit.conflict).length > 0;
  const [reworded, setReworded] = useState(false);
  // what is typed goes along, or nothing goes; what stops it is asked of the text as stored now
  const upload = () => run('upload', async () => {
    if (!await edit.save()) return;
    if ((await qc.fetchQuery({ ...overlayQuery.socialNote(platform, note.id), staleTime: 0 })).problems.length) return;
    await socialService.upload(platform, note.id);
  });
  const published = () => run('published', async () => {
    if (!await edit.save()) return;
    await socialService.setState(platform, note.id, 'published', note.state);
    notify(t('ui.Publish.markedPublished'));
  });
  const drop = () => putAway({ ids: [note.id], bot: platform, at: { zone: 'ready', id: note.id }, write: () => socialService.setState(platform, note.id, 'dropped', note.state), said: t('ui.Publish.droppedNote') });
  const field = (f: Field) => <Box f={f} edit={edit} m={measure(f, edit.text(f), page.platform.limits)} held={busy === 'upload' || busy === 'published' || !page.here} onType={() => setReworded(reworded || f !== 'tags')} />;
  const { changes } = note.review;
  const [shown, setShown] = useState<'sources' | 'review' | null>(null);
  const show = (what: 'sources' | 'review', icon: string, text: string) => (
    <Act small icon={icon} aria-expanded={shown === what} onClick={() => setShown(shown === what ? null : what)} data-testid={`publish-see-${what}`}>{text}</Act>);
  return (
    <>
      <div className="pb-kicker">
        <h3 ref={head} tabIndex={-1}><span className="sr-only">{note.title}</span>{lineName(page, note.line) && <Tag hue={4}>{lineName(page, note.line)}</Tag>}<Tag>{formText(note, t)}</Tag></h3>
        <div className="pb-right">
        {note.sources.length > 0 && show('sources', 'fact_check', t('ui.Publish.sources', { count: note.sources.length }))}
        {changes.length > 0 && show('review', 'rate_review', t('ui.Publish.reviewed', { count: changes.length }))}
        </div>
      </div>
      {shown && (
        <ul className="pb-review" data-testid={`publish-${shown}`}>
          {shown === 'sources' ? note.sources.map((x) => {
            const url = x.ref.startsWith('signal:') ? webUrl(x.ref.slice(7)) : null;
            return <li key={x.ref}><b>{x.title || x.ref}</b>{url ? <OpenLink small url={url} label={new URL(url).host} /> : <span className="font-mono">{x.ref.slice(x.ref.indexOf(':') + 1)}</span>}</li>;
          })
            : changes.map((c, i) => <li key={i}><b>{c.what}</b>{c.why && <span>{c.why}</span>}</li>)}
        </ul>
      )}
      <div className="bt-paper pb-paper">{field('title')}{field('body')}{field('tags')}</div>
      {reworded && note.kind === 'pages' && <p className="bt-note" role="status" data-testid="publish-pages-old">{t('ui.Publish.pagesKeepWords')}</p>}
      {clash && (
        <div className="pb-clash" role="alert" data-testid="publish-conflict">
          <p>{t('ui.Publish.conflict')}</p>
          {Object.entries(edit.conflict).map(([f, text]) => <div key={f}><b>{t(`ui.Publish.field_${f}`)}</b><blockquote>{text}</blockquote></div>)}
          <div className="lk-acts">
            <Act small main icon="edit_note" onClick={() => edit.settle('mine')} data-testid="publish-keep-mine">{t('ui.Publish.keepMine')}</Act>
            <Act small icon="sync" onClick={() => edit.settle('theirs')} data-testid="publish-take-theirs">{t('ui.Publish.takeTheirs')}</Act>
          </div>
        </div>
      )}
      {edit.problem && !clash && (
        <p className="bt-note" data-tone="error" role="alert" data-testid="publish-unsaved">{t('ui.Publish.unsaved')} {edit.problem}{' '}
          <button type="button" className="bt-link" onClick={() => { void edit.save(); }}>{t('ui.Bots.tryAgain')}</button></p>
      )}
      {problems.length > 0 && (
        <ul className="pb-problems" id={why} data-testid="publish-problems">
          {problems.map((p, i) => <li key={i}><Icon n="error" size="xs" />{problemText(p, t)}</li>)}
        </ul>
      )}
      <div className="lk-acts mt-4">
        <Act main icon={problems.length ? 'block' : 'upload'} disabled={problems.length > 0 || clash || !page.here || !!busy} aria-describedby={problems.length ? why : undefined}
          onClick={() => { void upload(); }} data-testid="publish-upload">
          {problems.length ? t('ui.Publish.uploadStopped', { count: problems.length }) : busy === 'upload' ? t('ui.Publish.uploadOpening') : t('ui.Publish.upload', { name })}</Act>
        {/* the next note stands here at once: the second click of a double click is not for it */}
        <Act icon="close" disabled={!!busy} onClick={(e) => { if (e.detail < 2) drop(); }} data-testid="publish-drop">{t('ui.Publish.drop')}</Act>
        <div className="pb-right">
        <Act icon="forum" disabled={!page.here} onClick={() => { void edit.save(); toChat(noteChatPrompt(note, 'change', t)); }} data-testid="publish-chat">{t('ui.Publish.changeInChat')}</Act>
        <Act small icon="check" disabled={!!busy || clash} title={t('ui.Publish.iPublishedHint')} data-testid="publish-done" onClick={() => { void published(); }}>{t('ui.Publish.iPublished')}</Act>
        </div>
      </div>
      <p className="bt-note">{edit.saving ? t('ui.Publish.saving') : t(`ui.Publish.uploadNote_${note.kind}`)}</p>
    </>
  );
}

/** `held`: what is in it is on its way to the window; nothing is typed that would not go along. */
function Box({ f, edit, m, held, onType }: { f: Field; edit: NoteEditing; m: ReturnType<typeof measure>; held: boolean; onType: () => void }) {
  const { t } = useTranslation();
  const box = useRef<HTMLTextAreaElement>(null);
  const text = edit.text(f);
  // one line and more as it needs (`field-sizing` is not in every web view); the text takes the
  // room beside the pages and scrolls
  useLayoutEffect(() => {
    const el = box.current;
    if (!el || f === 'body') return;
    el.style.height = 'auto';
    if (el.scrollHeight) el.style.height = `${el.scrollHeight}px`;
  }, [text, f]);
  const id = useId();
  return (
    <div className="pb-part" data-field={f}>
      <label className="sr-only" htmlFor={id}>{t(`ui.Publish.field_${f}`)}</label>
      <textarea id={id} ref={box} className="bt-draft" rows={f === 'body' ? 6 : 1} value={text} data-testid={`publish-${f}`}
        // a title and the topics are one line
        readOnly={held}
        onChange={(e) => { edit.set(f, f === 'body' ? e.target.value : e.target.value.replace(/\n/g, ' ')); onType(); }}
        onKeyDown={(e) => { if (isEnter(e) && f !== 'body') { e.preventDefault(); e.currentTarget.blur(); } }}
        onBlur={() => { void edit.save(); }} />
      <span className="pb-count" data-over={!m.ok || undefined} data-testid={`publish-count-${f}`}>{m.n}/{m.max}</span>
    </div>
  );
}
