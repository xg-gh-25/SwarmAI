/**
 * ReadIn: new numbers from up to four screenshots, or typed in. Reading saves nothing: what was
 * read stands in the boxes, the person compares and corrects it, and their "save" stores it. An
 * empty box is "not known", never 0; what is no number is said and not saved.
 *
 * @exports ReadIn
 */
import { useId, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Act } from '../../components/look';
import { useChannel, useSocial } from './api';
import { useHeld } from './edit';
import { parseCount, parsePercent } from './note';
import { NUMBERS, social, type NoteRow, type NumberName, type Numbers } from './routes';
import { refusal } from './words';

const MAX_PICTURES = 4;
type Boxes = Record<NumberName, string>;
interface Read { how: 'screenshot' | 'person'; boxes: Boxes; comments: string[] }

const boxesOf = (n: Partial<Numbers>): Boxes => Object.fromEntries(NUMBERS.map((k) => {
  const v = n[k];
  return [k, v == null ? '' : String(k === 'cover_rate' ? Math.round(v * 10_000) / 100 : v)];
})) as Boxes;
const valueOf = (k: NumberName, text: string) => (k === 'cover_rate' ? parsePercent(text) : parseCount(text));

/** `said`: when the numbers above were read. */
export function ReadIn({ note, said }: { note: NoteRow; said?: ReactNode }) {
  const { t } = useTranslation();
  const { platform } = useChannel();
  const { bot, run, busy, channel } = useSocial();
  const pick = useRef<HTMLInputElement>(null);
  const id = useId();
  const [reading, setReading] = useState(false);
  const [read, setRead] = useHeld<Read>(`${platform}/${note.id}/read`);
  const [problem, setProblem] = useState('');

  const take = async (files: File[]) => {
    if (!files.length) return;
    setProblem('');
    if (files.length > MAX_PICTURES) { setProblem(t('ui.Social.tooManyPictures', { max: MAX_PICTURES })); return; }
    setReading(true);
    try {
      const { found, comments } = await social.readPictures(platform, note.id, files);
      setRead({ how: 'screenshot', boxes: boxesOf(found), comments });
    } catch (e) {
      setProblem(refusal(e, t));
    } finally {
      setReading(false);
    }
  };
  const values = read && Object.fromEntries(NUMBERS.map((k) => [k, valueOf(k, read.boxes[k])])) as Numbers;
  const wrong = values ? NUMBERS.filter((k) => Number.isNaN(values[k])) : [];
  const nothing = !!values && NUMBERS.every((k) => values[k] === null) && !read?.comments.length;
  const save = async () => {
    if (read && values && await run('save-read', () => social.saveRead(platform, note.id, { how: read.how, found: values, comments: read.comments }), t('ui.Social.numbersSaved'))) setRead(null);
  };

  return (
    <div className="pb-readin" data-testid="publish-read-in">
      <input ref={pick} type="file" accept="image/png,image/jpeg,image/webp" multiple hidden data-testid="publish-pictures"
        onChange={(e) => { const files = [...(e.target.files ?? [])]; e.target.value = ''; void take(files); }} />
      {!read ? (
 <>
        {said && <p className="bt-note mt-0 mb-2" data-testid="publish-last-read">{said}</p>}
        <div className="lk-acts">
          <Act small icon="add_photo_alternate" disabled={reading || !bot.here} onClick={() => pick.current?.click()} data-testid="publish-screenshot">{t(reading ? 'ui.Social.readingPictures' : 'ui.Social.fromScreenshot')}</Act>
          <Act small icon="edit" disabled={reading || !bot.here} onClick={() => setRead({ how: 'person', boxes: boxesOf({}), comments: [] })} data-testid="publish-type-in">{t('ui.Social.typeIn')}</Act>
          <span className="bt-note mt-0">{t('ui.Social.screenshotNote', { max: MAX_PICTURES })}</span>
        </div>
        </>
      ) : (
        <form onSubmit={(e) => { e.preventDefault(); void save(); }} data-testid="publish-confirm-read">
          <p className="text-body font-semibold">{t(read.how === 'screenshot' ? 'ui.Social.checkRead' : 'ui.Social.typeRead')}</p>
          <p className="bt-note">{t('ui.Social.emptyIsUnknown')}</p>
          {/* what is changed while it is being saved would not be in it */}
          <fieldset className="min-w-0" disabled={busy === 'save-read'}>
          <div className="pb-boxes">
            {/* the numbers this platform has, and any other a picture gave */}
            {NUMBERS.filter((k) => channel(platform)?.numbers.includes(k) || read.boxes[k]).map((k) => (
              <label key={k} htmlFor={`${id}-${k}`}>{t(`ui.Social.n_${k}`)}{k === 'cover_rate' && ' (%)'}
                <input id={`${id}-${k}`} className="pb-input" inputMode="decimal" autoComplete="off" value={read.boxes[k]} aria-invalid={wrong.includes(k) || undefined} data-testid={`publish-n-${k}`}
                  onChange={(e) => setRead({ ...read, boxes: { ...read.boxes, [k]: e.target.value } })} />
              </label>
            ))}
          </div>
          {read.comments.length > 0 && (
            <div className="pb-found"><p className="bt-note">{t('ui.Social.foundComments', { count: read.comments.length })}</p>
              <ul>{read.comments.map((c, i) => (
                <li key={i}><span>{c}</span><button type="button" className="icon-btn" aria-label={t('ui.Social.leaveOut')} title={t('ui.Social.leaveOut')}
                  onClick={() => setRead({ ...read, comments: read.comments.filter((_, n) => n !== i) })}><span className="material-symbols-outlined icon-sm" aria-hidden>close</span></button></li>
              ))}</ul></div>
          )}
          </fieldset>
          {wrong.length > 0 && <p className="bt-note" data-tone="error" role="alert">{t('ui.Social.notANumber', { names: wrong.map((k) => t(`ui.Social.n_${k}`)).join(t('ui.Bots.listSep')) })}</p>}
          <div className="lk-acts mt-3">
            <Act small main submit icon="save" disabled={!!busy || wrong.length > 0 || nothing} data-testid="publish-save-read">{t('ui.Social.saveNumbers')}</Act>
            <Act small icon="close" onClick={() => setRead(null)}>{t('ui.Social.cancel')}</Act>
          </div>
        </form>
      )}
      {problem && <p className="bt-note" data-tone="error" role="alert" data-testid="publish-read-problem">{problem}</p>}
    </div>
  );
}
