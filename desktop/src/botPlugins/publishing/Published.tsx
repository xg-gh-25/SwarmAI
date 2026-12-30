/**
 * Published: what the notes of the last days came to, and each note, newest first: one row a
 * note with its last numbers and the day after publishing they are of. What nobody read is said
 * so and has a dash in every column, never 0. A row opens the note's page.
 *
 * @exports Totals, Published
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Act, Chevron, Go, Section } from '../../components/look';
import { pictureUrl, socialService, type NoteRow } from './social';
import { clockTime } from '../../components/inbox/parts';
import { StopLine, useArrive, useBots } from '../../components/bots/kit';
import { usePublish } from './api';
import { newestRead, numberText, UNKNOWN } from './model';
import { dateTime, dayText, formText, lineName, windowErrorText } from './words';

const ROWS = 5;
const COLUMNS = ['views', 'likes', 'collects', 'comments', 'follows'] as const;

/** The last 30 days in five numbers, once any note has one. */
export function Totals() {
  const { t, i18n } = useTranslation();
  const { page: { totals, ...page } } = usePublish();
  if (COLUMNS.every((c) => totals[c] == null)) return null;
  return (
    <section className="mt-5" data-testid="publish-totals">
      <dl className="pb-totals">
        {COLUMNS.map((c) => <div key={c} className="lk-card"><dt>{t(`ui.Publish.n_${c}`)}</dt><dd title={totals[c] == null ? t('ui.Publish.unknown') : undefined}>{numberText(totals[c], i18n.language)}</dd></div>)}
      </dl>
      <p className="bt-note">{[t('ui.Publish.lastDays', { days: totals.days }), t('ui.Publish.readAt', { day: dayText(newestRead(page), t, i18n.language) })].join(' · ')}</p>
    </section>
  );
}

export function Published() {
  const { t, i18n } = useTranslation();
  const { platform, page, run, busy } = usePublish();
  const { notify } = useBots();
  const [more, setMore] = useState(false);
  const notes = page.notes.filter((n) => n.state === 'published').sort((a, b) => Date.parse(b.published_at ?? '') - Date.parse(a.published_at ?? ''));
  if (!notes.length) return null;
  const read = newestRead(page);
  const unread = page.window?.error?.code === 'page_changed' ? page.window.error : null;
  return (
    <section className="bt-part" data-testid="publish-published">
      <Section title={t('ui.Publish.published')} icon="campaign" hue={4} count={notes.length}>
        <span className="lk-gap" />
        <span className="text-small text-[var(--color-text-muted)]">{read ? t('ui.Publish.readAt', { day: dayText(read, t, i18n.language) }) : t('ui.Publish.neverRead')}</span>
        <Act small icon="refresh" disabled={!!busy || !page.here || page.notes.some((n) => n.state === 'uploading')} title={t('ui.Publish.updateHint')} data-testid="publish-update"
          onClick={() => { void run('read', async () => {
            const w = await socialService.window(platform, 'read');
            // read a few minutes ago: the backend opens nothing, and a press is never left without an answer
            const begun = w.open && w.for === 'read' && w.steps.some((s) => s.state !== 'done');
            if (!begun && !w.error) notify(t('ui.Publish.readLately', { time: clockTime(w.last_read_at) }));
          }); }}>{t('ui.Publish.update')}</Act>
      </Section>
      {unread && <StopLine testid="publish-unread">{windowErrorText(unread, t)}</StopLine>}
      <div className="lk-card">
        <div className="pb-cols" aria-hidden>
          <span>{t('ui.Publish.col_note')}</span>
          {COLUMNS.map((c) => <span key={c} data-col={c}>{t(`ui.Publish.n_${c}`)}</span>)}
          <span />
        </div>
        <div className="lk-rows">{(more ? notes : notes.slice(0, ROWS)).map((n) => <Row key={n.id} note={n} />)}</div>
        {notes.length > ROWS && <div className="bt-more"><Go down={!more} aria-expanded={more} onClick={() => setMore(!more)} data-testid="publish-published-more">{more ? t('ui.Publish.fewer') : t('ui.Publish.moreNotes', { count: notes.length - ROWS })}</Go></div>}
      </div>
    </section>
  );
}

function Row({ note }: { note: NoteRow }) {
  const { t, i18n } = useTranslation();
  const { platform, page, openNote } = usePublish();
  const lang = i18n.language;
  const at = useArrive<HTMLButtonElement>(`row-${note.id}`);
  const r = note.last_read;
  // its own date only where it is not the one said above
  const date = r && dayText(r.at, t, lang) !== dayText(newestRead(page), t, lang) ? dayText(r.at, t, lang) : '';
  const under = r ? [lineName(page, note.line), t(`ui.Publish.kind_${note.kind}`), t('ui.Publish.dayN', { n: r.day }), date && t('ui.Publish.numbersOf', { day: date })]
    : [lineName(page, note.line), formText(note, t), dateTime(note.published_at, lang), t('ui.Publish.notRead')];
  return (
    <button ref={at} type="button" className="lk-row pb-row text-left" onClick={() => openNote(note.id)} data-testid="publish-row" data-item-id={note.id}>
      <span className="pb-row-note">
        <img src={pictureUrl(platform, note, 1)} alt="" loading="lazy" decoding="async" />
        <span className="lk-say"><b className="lk-cut2 font-semibold">{note.title}</b><small className="lk-cut2">{under.filter(Boolean).join(' · ')}</small></span>
      </span>
      {COLUMNS.map((c) => (
        <span key={c} className="pb-num" data-col={c} title={r?.[c] == null ? t('ui.Publish.unknown') : undefined}>
          <span className="sr-only">{t(`ui.Publish.n_${c}`)} </span>{r ? numberText(r[c], lang) : UNKNOWN}</span>
      ))}
      <Chevron />
    </button>
  );
}
