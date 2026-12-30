/**
 * NotePage: one published note. At the left its numbers, a row a day they were read, the way to
 * read new ones from screenshots, and what Swarm makes of them with the one change it proposes;
 * at the right every comment on it. Its pages and its text come below. Escape or the button at
 * the top goes back to its row.
 *
 * @exports NotePage
 */
import { useTranslation } from 'react-i18next';
import { useEscape } from '../../hooks/useLayer';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { Act, Section, Tag } from '../../components/look';
import type { NoteRow } from './social';
import { useArrive, useBots } from '../../components/bots/kit';
import { useNote, usePublish } from './api';
import { CommentRows } from './Comments';
import { FindingActs } from './Learned';
import { commentGroups, readsOf } from './model';
import { Pictures } from './NoteCard';
import { noteChatPrompt } from './prompts';
import { Numbers } from './Numbers';
import { dateTime, formText, lineName } from './words';

export function NotePage({ note: row, onBack }: { note: NoteRow; onBack: () => void }) {
  const { t, i18n } = useTranslation();
  const { name, page } = usePublish();
  const { toChat, gone, hold } = useBots();
  const q = useNote(row);
  const title = useArrive<HTMLHeadingElement>(row.id);
  useEscape(true, onBack);
  const lang = i18n.language;
  const reads = readsOf([...(q.data?.reads ?? []), ...(row.last_read ? [row.last_read] : [])]);
  const next = page.findings.find((f) => f.about === 'note' && f.evidence.some((e) => e.note_id === row.id) && ['suggested', 'applied'].includes(f.state) && !gone.has(f.id));
  const comments = commentGroups((q.data?.comments ?? []).filter((c) => !gone.has(c.id)));
  return (
    <div data-testid="publish-note-page" data-item-id={row.id}>
      <header className="bt-head">
        <div>
          <h2 ref={title} tabIndex={-1} data-testid="bot-title">{row.title}</h2>
          <p>{[lineName(page, row.line), formText(row, t), t('ui.Publish.publishedOn', { day: dateTime(row.published_at, lang) })].filter(Boolean).join(' · ')}</p>
        </div>
        <Act icon="arrow_back" onClick={onBack} data-testid="publish-back">{t('ui.Publish.backTo', { name })}</Act>
      </header>
      <div className="pb-two">
        <div className="min-w-0">
          <Numbers note={row} reads={reads} readable={!!q.data} onBack={() => hold('published', null)} />
          <section className="bt-part" data-testid="publish-judgment">
            <Section title={t('ui.Publish.judgment')} icon="lightbulb" hue={4} />
            <div className="lk-card pb-next">
              <p>{row.judgment || t('ui.Publish.noJudgment')}</p>
              {next && <p data-testid="publish-next-change"><b>{t('ui.Publish.nextChange')}</b>{next.text}{next.state === 'applied' && <> <Tag hue="good" icon="check">{t('ui.Publish.finding_is_applied')}</Tag></>}</p>}
              <div className="bt-acts">
                {next && <FindingActs finding={next} />}
                <Act small icon="forum" onClick={() => toChat(noteChatPrompt(row, 'talk', t))} data-testid="publish-talk">{t('ui.Publish.talk')}</Act>
              </div>
            </div>
          </section>
        </div>
        <section data-testid="publish-note-comments">
          <Section title={t('ui.Publish.itsComments')} icon="forum" hue={4} count={q.data ? comments.length : undefined} />
          {comments.length > 0 ? <CommentRows zone={`comments-${row.id}`} groups={comments} ofNote /> : <p className="bt-note">{t('ui.Publish.noComments')}</p>}
        </section>
      </div>
      <section className="bt-part">
        <Section title={t('ui.Publish.itself')} icon="article" hue={4} />
        <div className="pb-one">
          <Pictures note={q.data ?? row} />
          {q.data ? <div className="pb-text"><p>{q.data.body}</p><p>{q.data.tags.map((x) => `#${x}`).join(' ')}</p></div>
            : q.isError ? <OverlayError compact message={t('ui.Publish.noteUnread')} onRetry={() => { void q.refetch(); }} /> : <OverlayLoading />}
        </div>
      </section>
    </div>
  );
}
