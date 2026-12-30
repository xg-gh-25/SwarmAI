/**
 * Numbers: what is known of one published note, a row a day it was read, and the way to read new
 * ones in. What nobody knows is a dash; while nothing was read it can still be taken back.
 *
 * @exports Numbers
 */
import { useTranslation } from 'react-i18next';
import { clockTime } from '../../components/inbox/parts';
import { Act, Section } from '../../components/look';
import { useChannel, useSocial } from './api';
import { numberText, percentText, readAtUpload } from './note';
import { ReadIn } from './ReadIn';
import { social, type NoteRead, type NoteRow, type NumberName } from './routes';
import { dateTime, dayText } from './words';

const show = (r: NoteRead, c: NumberName, lang: string) => (c === 'cover_rate' ? percentText(r[c], lang) : numberText(r[c], lang));

/** `reads`: one a day, in their order. `readable`: the note is there whole. `onBack`: it was taken back. */
export function Numbers({ note, reads, readable, onBack }: { note: NoteRow; reads: NoteRead[]; readable: boolean; onBack: () => void }) {
  const { t, i18n } = useTranslation();
  const { platform, window: shown } = useChannel();
  const { run, busy, channel } = useSocial();
  const columns = channel(platform)?.numbers ?? [];
  const lang = i18n.language;
  const last = reads[reads.length - 1];
  const unsaid = last?.how === 'page' ? columns.filter((c) => last[c] == null) : [];
  const how = last && (readAtUpload(last, shown) ? 'upload' : last.how);
  return (
    <section data-testid="publish-numbers">
      <Section title={t('ui.Social.numbers')} icon="monitoring" hue={4} />
      <div className="lk-card">
        {last ? (
          <div className="pb-scroll">
            <table className="pb-table" data-testid="publish-by-day">
              <thead><tr><th scope="col">{t('ui.Social.col_day')}</th>{columns.map((c) => <th key={c} scope="col">{t(`ui.Social.n_${c}`)}</th>)}</tr></thead>
              <tbody>{reads.map((r) => (
                <tr key={r.day} title={`${dateTime(r.at, lang)} · ${t(`ui.Social.how_${r.how}`)}`}><th scope="row">{t('ui.Social.dayN', { n: r.day })}</th>{columns.map((c) => <td key={c}>{show(r, c, lang)}</td>)}</tr>
              ))}</tbody>
            </table>
          </div>
        ) : (
          <div className="pb-empty">
            <b>{t('ui.Social.notRead')}</b>
            <p className="bt-note">{t('ui.Social.noDataWhy')}</p>
            {readable && <div className="bt-acts"><Act small icon="undo" disabled={!!busy} data-testid="publish-take-back"
              onClick={() => { void run('back', () => social.setState(platform, note.id, 'ready', note.state)).then((ok) => { if (ok) onBack(); }); }}>{t('ui.Social.notOutYet')}</Act></div>}
          </div>
        )}
        {unsaid.length > 0 && <p className="bt-note pb-unsaid" data-testid="publish-unsaid">{t('ui.Social.unsaid', { names: unsaid.map((c) => t(`ui.Social.n_${c}`)).join(t('ui.Bots.listSep')) })}</p>}
        <ReadIn note={note} said={last && (
          <>
            {t('ui.Social.lastRead', { day: dayText(last.at, t, lang), time: clockTime(last.at) })}{t(`ui.Social.readHow_${how}`)}
            {!!last.views && last.collects != null && <><br />{t('ui.Social.value_collects', { rate: numberText(last.collects * 100 / last.views, lang, 1) })}</>}
          </>
        )} />
      </div>
    </section>
  );
}
