/**
 * PostView: a post as its readers will see it, and changed in place. One made of texts stands as on
 * its platform: the account, each text with its line breaks and its own count, a thread joined by its
 * line. One of pictures or a film has them large beside its title, text and hashtags. What is out is
 * marked and is no box any more.
 *
 * @exports PostView, ReadPost
 */
import { useId, useLayoutEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { OpenLink } from '../../components/bots/kit';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { Face, Tag } from '../../components/look';
import { isEnter, type NoteEditing } from './edit';
import { measure, type Field } from './note';
import { Pictures } from './Pictures';
import { count, limit, noteLimits, partField } from './model';
import { noteQuery } from './queries';
import type { Channel, Post, PostRow } from './routes';
import { outTime } from './words';

export function PostView({ post: p, channel: c, edit, held }: { post: Post; channel: Channel; edit?: NoteEditing<string>; held: boolean }) {
  const { t, i18n } = useTranslation();
  const text = (f: string, stored: string) => (edit ? edit.text(f) : stored);
  const box = (f: string, stored: string, label: string, n: { n: number; max: number; ok: boolean }, fixed = held) => (
    <Text f={f} label={label} value={text(f, stored)} n={n} fixed={fixed || !edit} onType={(v) => edit?.set(f, v)} onLeave={() => { void edit?.save(); }} />);
  if (p.kind === 'posts') {
    const posts = p.posts ?? [];
    const max = limit(c, 'text_max') ?? Infinity;
    const who = c.settings?.account || t('ui.Social.you');
    return (
      <ol className="so-thread" data-thread={posts.length > 1 || undefined} data-testid="social-thread">
        {posts.map((x, i) => {
          const f = partField(i);
          const n = count(c.count, text(f, x));
          const sent = p.sent?.find((s) => s.n === i);
          return (
            <li key={i} data-out={sent ? '' : undefined} data-testid={`social-text-${i}`}>
              <span className="so-face"><Face name={who} /></span>
              <div className="min-w-0">
                <div className="so-who"><b>{who}</b>{posts.length > 1 && <span>{i + 1}/{posts.length}</span>}
                  {sent && <Tag hue="good" icon="check">{t('ui.Social.isOutAt', { time: outTime(sent.at, i18n.language) })}</Tag>}
                  {sent?.url && <OpenLink small url={sent.url} label={t('ui.Social.seeIt')} />}</div>
                {box(f, x, t('ui.Social.textN', { n: i + 1 }), { n, max, ok: n > 0 && n <= max }, held || !!sent)}
              </div>
            </li>
          );
        })}
      </ol>
    );
  }
  const l = noteLimits(c);
  const of = (f: Field, stored: string) => box(f, stored, t(`ui.Social.field_${f}`), measure(f, text(f, stored), l));
  return (
    <div className="so-note">
      <Pictures note={p} />
      <div className="bt-paper pb-paper so-paper">{of('title', p.title)}{of('body', p.body)}{of('tags', p.tags.map((x) => `#${x}`).join(' '))}</div>
    </div>
  );
}

/** One text, as tall as it is, with how long it is; one that is out is not judged any more. */
function Text({ f, label, value, n, fixed, onType, onLeave }: { f: string; label: string; value: string; n: { n: number; max: number; ok: boolean }; fixed: boolean; onType: (v: string) => void; onLeave: () => void }) {
  const { t } = useTranslation();
  const id = useId();
  const box = useRef<HTMLTextAreaElement>(null);
  // its height follows the words (`field-sizing` is not in every web view), and the width of the page
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return undefined;
    const fit = () => { el.style.height = 'auto'; if (el.scrollHeight) el.style.height = `${el.scrollHeight}px`; };
    fit();
    if (typeof ResizeObserver === 'undefined') return undefined;
    let width = el.clientWidth;
    const ro = new ResizeObserver(() => { if (el.clientWidth !== width) { width = el.clientWidth; fit(); } });
    ro.observe(el);
    return () => ro.disconnect();
  }, [value]);
  const line = f === 'title' || f === 'tags';
  return (
    <div className="pb-part" data-field={f}>
      <label className="sr-only" htmlFor={id}>{label}</label>
      <textarea id={id} ref={box} className="bt-draft" rows={1} value={value} readOnly={fixed} data-testid={`social-${f}`} aria-describedby={`${id}-n`}
        // a title and the hashtags are one line
        onChange={(e) => onType(line ? e.target.value.replace(/\n/g, ' ') : e.target.value)}
        onKeyDown={(e) => { if (line && isEnter(e)) { e.preventDefault(); e.currentTarget.blur(); } }} onBlur={onLeave} />
      <span id={`${id}-n`} className="pb-count" data-over={(!n.ok && !fixed) || undefined} data-testid={`social-count-${f}`}>{Number.isFinite(n.max) ? `${n.n}/${n.max}` : n.n}{!n.ok && !fixed && <span className="sr-only"> {t('ui.Social.tooLong')}</span>}</span>
    </div>
  );
}

/** A post that is only read, as it would look. */
export function ReadPost({ channel: c, post: p }: { channel: Channel; post: PostRow }) {
  const { t } = useTranslation();
  const q = useQuery(noteQuery(c.id, p.id));
  if (!q.data) return q.isError ? <OverlayError compact message={t('ui.Social.postUnread')} onRetry={() => { void q.refetch(); }} /> : <OverlayLoading />;
  return <PostView post={{ ...p, ...q.data } as Post} channel={c} held />;
}
