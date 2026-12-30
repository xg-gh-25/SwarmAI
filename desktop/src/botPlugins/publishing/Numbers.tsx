/**
 * Numbers: what is known of one published note, a row a day it was read, and the way to read new
 * ones in. What nobody knows is a dash; while nothing was read it can still be taken back.
 *
 * @exports Numbers
 */
import { useTranslation } from 'react-i18next';
import { clockTime } from '../../components/inbox/parts';
import { Act, Section } from '../../components/look';
import { usePublish } from './api';
import { numberText, percentText, rateText, readAtUpload } from './model';
import { ReadIn } from './ReadIn';
import { socialService, type NoteRead, type NoteRow, type NumberName } from './social';
import { dateTime, dayText } from './words';

const COLUMNS: NumberName[] = ['shown', 'cover_rate', 'views', 'likes', 'collects', 'comments', 'follows'];
const show = (r: NoteRead, c: NumberName, lang: string) => (c === 'cover_rate' ? percentText(r[c], lang) : numberText(r[c], lang));

/** `reads`: one a day, in their order. `readable`: the note is there whole. `onBack`: it was taken back. */
export function Numbers({ note, reads, readable, onBack }: { note: NoteRow; reads: NoteRead[]; readable: boolean; onBack: () => void }) {
  const { t, i18n } = useTranslation();
  const { platform, page, run, busy } = usePublish();
  const lang = i18n.language;
  const last = reads[reads.length - 1];
  const unsaid = last?.how === 'page' ? COLUMNS.filter((c) => last[c] == null) : [];
  const how = last && (readAtUpload(last, page.window) ? 'upload' : last.how);
  return (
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
            {readable && <div className="bt-acts"><Act small icon="undo" disabled={!!busy} data-testid="publish-take-back"
              onClick={() => { void run('back', () => socialService.setState(platform, note.id, 'ready', note.state)).then((ok) => { if (ok) onBack(); }); }}>{t('ui.Publish.takeBack')}</Act></div>}
          </div>
        )}
        {unsaid.length > 0 && <p className="bt-note pb-unsaid" data-testid="publish-unsaid">{t('ui.Publish.unsaid', { names: unsaid.map((c) => t(`ui.Publish.n_${c}`)).join(t('ui.Bots.listSep')) })}</p>}
        <ReadIn note={note} said={last && (
          <>
            {t('ui.Publish.lastRead', { day: dayText(last.at, t, lang), time: clockTime(last.at) })}{t(`ui.Publish.readHow_${how}`)}
            {!!last.views && last.collects != null && <><br />{t('ui.Publish.value_collects', { rate: rateText('collects', last.collects * 100 / last.views, lang) })}</>}
          </>
        )} />
      </div>
    </section>
  );
}
