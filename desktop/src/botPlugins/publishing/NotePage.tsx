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
import { clockTime } from '../../components/inbox/parts';
import { Act, Section, Tag } from '../../components/look';
import { socialService, type NoteRead, type NoteRow, type NumberName } from './social';
import { useArrive, useBots } from '../../components/bots/kit';
import { useNote, usePublish } from './api';
import { CommentRows } from './Comments';
import { FindingActs } from './Learned';
import { commentGroups, numberText, percentText, rateText, readAtUpload, readsOf } from './model';
import { Pictures } from './NoteCard';
import { noteChatPrompt } from './prompts';
import { ReadIn } from './ReadIn';
import { dateTime, dayText, formText, lineName } from './words';

const COLUMNS: NumberName[] = ['shown', 'cover_rate', 'views', 'likes', 'collects', 'comments', 'follows'];
const show = (r: NoteRead, c: NumberName, lang: string) => (c === 'cover_rate' ? percentText(r[c], lang) : numberText(r[c], lang));

export function NotePage({ note: row, onBack }: { note: NoteRow; onBack: () => void }) {
  const { t, i18n } = useTranslation();
  const { platform, name, page, run, busy } = usePublish();
  const { toChat, gone, hold } = useBots();
  const q = useNote(row);
  const title = useArrive<HTMLHeadingElement>(row.id);
  useEscape(true, onBack);
  const lang = i18n.language;
  const reads = readsOf([...(q.data?.reads ?? []), ...(row.last_read ? [row.last_read] : [])]);
  const last = reads[reads.length - 1];
  const unsaid = last?.how === 'page' ? COLUMNS.filter((c) => last[c] == null) : [];
  const how = last && (readAtUpload(last, page.window) ? 'upload' : last.how);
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
          <section data-testid="publish-numbers">
            <Section title={t('ui.Publish.numbers')} icon="monitoring" hue={4} />
            <div className="lk-card">
              {last ? (
                <div className="pb-scroll">
                  <table className="pb-table" data-testid="publish-by-day">
                    <thead><tr><th scope="col">{t('ui.Publish.col_day')}</th>{COLUMNS.map((c) => <th key={c} scope="col">{t(`ui.Publish.n_${c}`)}</th>)}</tr></thead>
                    <tbody>{reads.map((r) => (
                      <tr key={r.day} title={`${dateTime(r.at, lang)} · ${t(`ui.Publish.how_${r.how}`)}`}><th scope="row">{t('ui.Publish.dayN', { n: r.day })}</th>{COLUMNS.map((c) => <td key={c}>{show(r, c, lang)}</td>)}</tr>
                    ))}</tbody>
                  </table>
                </div>
              ) : (
                <div className="pb-empty">
                  <b>{t('ui.Publish.notRead')}</b>
                  <p className="bt-note">{t('ui.Publish.noDataWhy')}</p>
                  {q.data && <div className="bt-acts"><Act small icon="undo" disabled={!!busy} data-testid="publish-take-back"
                    onClick={() => { void run('back', () => socialService.setState(platform, row.id, 'ready', row.state)).then((ok) => { if (ok) hold('published', null); }); }}>{t('ui.Publish.takeBack')}</Act></div>}
                </div>
              )}
              {unsaid.length > 0 && <p className="bt-note pb-unsaid" data-testid="publish-unsaid">{t('ui.Publish.unsaid', { names: unsaid.map((c) => t(`ui.Publish.n_${c}`)).join(t('ui.Bots.listSep')) })}</p>}
              <ReadIn note={row} said={last && (
                <>
                  {t('ui.Publish.lastRead', { day: dayText(last.at, t, lang), time: clockTime(last.at) })}{t(`ui.Publish.readHow_${how}`)}
                  {!!last.views && last.collects != null && <><br />{t('ui.Publish.value_collects', { rate: rateText('collects', last.collects * 100 / last.views, lang) })}</>}
                </>
              )} />
            </div>
          </section>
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
