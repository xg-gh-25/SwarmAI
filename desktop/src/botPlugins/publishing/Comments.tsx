/**
 * Comments: what readers wrote that is worth an answer. A comment is a stranger's text: shown
 * as text, never followed. The Bot drafts, the person changes and copies the reply and posts it
 * themselves, and only then says it is answered: a copy alone answers nobody. One that asks for
 * more becomes a topic by their click. The first one stands open.
 *
 * @exports Comments, CommentRows
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { copyToClipboard } from '../../utils/clipboard';
import { invalidateOverlay } from '../../components/layout/overlayQueries';
import { Act, Go, Open, Section, Tag } from '../../components/look';
import { socialService } from './social';
import { useBots } from '../../components/bots/kit';
import { useHeld, useMakeNext, usePublish } from './api';
import { openComments, type CommentGroup } from './model';
import { refusalText } from './words';

const ROWS = 3;
/** The longest reply the backend keeps. */
const DRAFT_CHARS = 120;

export function Comments() {
  const { t } = useTranslation();
  const { page } = usePublish();
  const { gone } = useBots();
  const groups = openComments(page.comments, gone);
  return groups.length > 0 && (
    <section className="bt-part" data-testid="publish-comments">
      <Section title={t('ui.Publish.comments')} icon="forum" hue={4} count={groups.length} />
      <CommentRows zone="comment" groups={groups} />
    </section>
  );
}

/** `ofNote`: on the note's own page, where each says its kind and whether it was answered. */
export function CommentRows({ zone, groups, ofNote }: { zone: string; groups: CommentGroup[]; ofNote?: boolean }) {
  const { t } = useTranslation();
  const { page } = usePublish();
  const { picked, hold } = useBots();
  const [more, setMore] = useState(false);
  // the first stands open until another is opened or it is closed, and again once that one is gone
  const chosen = picked[zone];
  const open = ofNote || chosen === null || groups.some((g) => g.first.id === chosen) ? chosen : groups[0]?.first.id;
  return (
    <div className="lk-card">
      <div className="lk-rows">
        {(more ? groups : groups.slice(0, ROWS)).map((g) => {
          const { first: c, all } = g;
          const under = [ofNote ? c.kind && t(`ui.Publish.kindOf_${c.kind}`) : page.notes.find((n) => n.id === c.note_id)?.title,
            all.length > 1 && t('ui.Publish.alike', { count: all.length - 1 })].filter(Boolean).join(' · ');
          return (
            <Open key={c.id} open={open === c.id} onToggle={() => hold(zone, open === c.id ? null : c.id)} data-testid="publish-comment" data-item-id={c.id}
              row={<><span className="lk-say"><span className={`${open === c.id ? 'whitespace-pre-line' : 'lk-cut2'}${ofNote ? '' : ' font-semibold'}`}>{c.text}</span><small className="lk-cut">{under}</small></span>
                {ofNote && <Tag hue={c.state === 'open' ? 'soon' : undefined}>{t(`ui.Publish.comment_is_${c.state}`)}</Tag>}</>}>
              <Answer group={g} />
            </Open>
          );
        })}
      </div>
      {groups.length > ROWS && <div className="bt-more"><Go down={!more} aria-expanded={more} onClick={() => setMore(!more)}>{more ? t('ui.Publish.fewer') : t('ui.Publish.moreComments', { count: groups.length - ROWS })}</Go></div>}
    </div>
  );
}

function Answer({ group: { first: c, all } }: { group: CommentGroup }) {
  const { t } = useTranslation();
  const { platform, name, page, run, busy } = usePublish();
  const { notify, putAway } = useBots();
  const qc = useQueryClient();
  const makeNext = useMakeNext();
  const [typed, hold, typedNow] = useHeld<string>(`${platform}/comment/${c.id}`);
  const [copied, setCopied] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const text = typed ?? c.draft;
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = 'auto';
    if (el.scrollHeight) el.style.height = `${el.scrollHeight}px`;
  }, [text]);
  // kept until it is stored; beside the page's one action at a time, so that the press which
  // leaves the box is still taken, and one save after the other, so that the last one stands
  const line = useRef(Promise.resolve());
  const stored = useRef(c.draft);
  useEffect(() => { stored.current = c.draft; }, [c.draft]);
  const save = () => { line.current = line.current.then(once); return line.current; };
  const once = async () => {
    const now = typedNow();
    if (now === null) return;
    if (now === stored.current) { hold(null); return; }
    try {
      await socialService.comment(platform, c.id, { draft: now });
      stored.current = now;
      await invalidateOverlay(qc, 'bots');
      if (typedNow() === now) hold(null);
    } catch (e) {
      notify(refusalText(e, t));
    }
  };
  const left = useRef(save);
  left.current = save;
  useLayoutEffect(() => () => { void left.current(); }, []);
  const copy = async () => {
    const ok = await copyToClipboard(text);
    notify(t(ok ? 'ui.Publish.replyCopied' : 'ui.Publish.copyFailed'));
    if (ok) setCopied(true);
  };
  const close = (state: 'answered' | 'ignored') => putAway({ ids: all.map((x) => x.id), bot: platform, said: t(`ui.Publish.comment_${state}`),
    write: () => Promise.all(all.map((x) => socialService.comment(platform, x.id, { state }))) });
  return (
    <>
      {all.length > 1 && <ul className="pb-alike">{all.filter((x) => x !== c).map((x) => <li key={x.id}>{x.text}</li>)}</ul>}
      {(c.state === 'open' || c.draft) && (
        <div className="bt-paper pb-field" data-hue={4}>
          <div className="bt-paper-head"><label htmlFor={`draft-${c.id}`}>{t('ui.Bots.draft')}</label><span className="lk-gap" /><span className="pb-count">{t('ui.Publish.youPost', { name })}</span></div>
          <textarea id={`draft-${c.id}`} ref={box} className="bt-draft" rows={2} maxLength={DRAFT_CHARS} readOnly={c.state !== 'open' || !page.here} value={text} onChange={(e) => hold(e.target.value)} onBlur={() => { void save(); }} data-testid="publish-comment-draft" />
        </div>
      )}
      {c.state === 'open' && (
        <div className="bt-acts">
          <Act small main icon="content_copy" disabled={!text.trim()} onClick={() => { void copy(); }} data-testid="publish-comment-copy">{t('ui.Publish.copyReply')}</Act>
          <Act small icon="post_add" disabled={!!busy} data-testid="publish-comment-topic"
            onClick={() => makeNext(c.id)}>{t('ui.Publish.makeTopic')}</Act>
          <Act small icon="check" disabled={!!busy} onClick={() => close('ignored')} data-testid="publish-comment-ignore">{t('ui.Publish.noAnswer')}</Act>
          {copied && <>
            <Act small icon="done_all" disabled={!!busy} onClick={() => close('answered')} data-testid="publish-comment-answered">{t('ui.Publish.answered')}</Act>
            <Act small icon="open_in_browser" disabled={!!busy || !page.here} onClick={() => { void run('open', () => socialService.window(platform, 'open')); }} data-testid="publish-comment-open">{t('ui.Publish.openHome')}</Act>
          </>}
        </div>
      )}
    </>
  );
}
