/**
 * forms: what the set-up and the settings of the Social Bot share: the days of the week, an empty
 * form, and how a platform's posts go out and by which rules, in words.
 *
 * @exports Days, emptyShared, emptyChannel, WayNote, Rules
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { OpenLink } from '../../components/bots/kit';
import { Act } from '../../components/look';
import { newLineId } from '../publishing/model';
import type { Channel, ChannelSettings, Shared } from './routes';
import { dayName, dayNames, inLanguage, nameOf, named } from './words';

const WEEK = [0, 1, 2, 3, 4, 5, 6];
const uiLanguage = (l: string) => (l.startsWith('zh') ? 'zh' : 'en');
/** Nothing is filled in for the person but the hour and the bar. */
export const emptyShared = (language: string): Shared => ({ lines: [{ id: newLineId(), name: '', about: '' }], sources: [], use_signals: true, banned: [], stance: '', links: [], at: '12:00', enabled: true, notify: true, min_score: 8, language: uiLanguage(language) });
/** In the language of its handbook, where it names one the page can offer. */
export const emptyChannel = (language: string, c?: Pick<Channel, 'language'>): ChannelSettings => ({ on: true, days: WEEK, reader: '', voice: '', language: uiLanguage(c?.language ?? language), account: '', window: false });

export function Days({ of, onChange, name }: { of: number[]; onChange: (days: number[]) => void; /** whose days */ name: string }) {
  const { t, i18n } = useTranslation();
  return (
    <div className="so-days" role="group" aria-label={named(t, 'ui.Social.daysOf', { name })}>
      {WEEK.map((d) => <button key={d} type="button" aria-pressed={of.includes(d)} aria-label={dayName(d, i18n.language, 'long')} onClick={() => onChange(WEEK.filter((x) => (x === d ? !of.includes(d) : of.includes(x))))} data-testid={`social-day-${d}`}>{dayName(d, i18n.language)}</button>)}
      <span className="so-beside">{dayNames(of, t, i18n.language)}</span>
    </div>
  );
}

/** How its posts leave: always by the person's own press. */
export function WayNote({ channel: c }: { channel: Channel }) {
  const { t, i18n } = useTranslation();
  return <>{named(t, `ui.Social.way_${c.way}`, { name: nameOf(c, i18n.language) })}</>;
}

/** What the platform asks and forbids, each with where it says so and the day that was read. They are
 *  many and long: how many there are is said, and they are read on demand. */
export function Rules({ channel: c }: { channel: Channel }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const all = [...(c.ai_label ? [{ text: c.ai_label.say, source: c.ai_label.source, checked: c.ai_label.checked }] : []), ...c.red_lines];
  return (
    <>
      <p className="so-rules-n"><span>{t('ui.Social.rulesN', { count: all.length, day: c.checked })}</span><Act small icon={open ? 'expand_less' : 'expand_more'} aria-expanded={open} onClick={() => setOpen(!open)} data-testid={`social-rules-open-${c.id}`}>{t(open ? 'ui.Publish.fewer' : 'ui.Social.readRules')}</Act></p>
      {open && <ul className="so-rules" data-testid={`social-rules-${c.id}`}>
        {all.map((r, i) => <li key={i}><p>{inLanguage(r.text, i18n.language)}</p><small>{t('ui.Social.checkedOn', { day: r.checked })} <OpenLink small url={r.source} label={t('ui.Social.source')} /></small></li>)}
      </ul>}
    </>
  );
}
