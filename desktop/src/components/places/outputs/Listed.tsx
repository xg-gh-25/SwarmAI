/**
 * Listed — the outcomes of the Outputs page below the large one: by day, or the results of a
 * search with the single files under them. Kept apart from the page so that typing in the
 * search does not draw every card again.
 *
 * @exports Listed, Day
 */
import { Fragment, memo } from 'react';
import { useTranslation } from 'react-i18next';
import type { Product } from '../../../services/radar';
import { dayName } from '../../layout/outcomes';
import { Section } from '../../look';
import { Rows } from '../kit';
import { Card, FileLine } from './Cards';
import { starOf, type Made } from './model';
import { Unfolded } from './Unfolded';
import { clock, dateOf } from './words';

/** `key` is the local day (YYYY-MM-DD), '' without one */
export interface Day { key: string; items: Made[] }

export interface ListedProps {
  days: Day[];
  lines: Array<{ p: Product; name: string }>;
  /** the results of a search or the starred ones: no days */
  flat: boolean;
  large: Made | null;
  words: string;
  /** the file open beside the page */
  path: string | null;
  /** the outcome it is of */
  openKey: string | null;
  unfolded: string | null;
  /** the paths of the product list: a star is kept on one of them */
  listed: ReadonlySet<string>;
  now: number;
  onOpen: (o: Made) => void;
  onOpenFile: (p: Product) => void;
  onStar: (o: Made) => void;
  onStarFile: (p: Product) => void;
  /** a page or an output of an unfolded work */
  onPart: (o: Made, path: string) => void;
  onChat: (o: Made) => void;
  going: boolean;
}

export const Listed = memo(function Listed({ days, lines, flat, large, words, path, openKey, unfolded, listed, now, onOpen, onOpenFile, onStar, onStarFile, onPart, onChat, going }: ListedProps) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  return (
    <>
      {days.map((d, n) => (
        <section key={d.key || 'none'} className="ou-day" data-first={n === 0 && !large ? '' : undefined} data-testid="outputs-day" data-day={d.key} data-only-large={d.items.length === 1 && d.items[0] === large ? '' : undefined}>
          {!flat && <Section title={dayName(d.key, now, t, lang, true)} />}
          <div className="ou-grid">
            {d.items.map((o) => {
              const star = starOf(o, listed);
              return (
                <Fragment key={o.key}>
                  <Card o={o} open={o.key === openKey} when={flat ? dateOf(o.at, now, lang) : clock(o.at)} words={words} onOpen={onOpen}
                    starred={star.on} onStar={star.file ? onStar : undefined} unfolded={unfolded === o.key && !o.opens} alsoLarge={o === large} />
                  {unfolded === o.key && !o.opens && <Unfolded o={o} onPart={onPart} onChat={onChat} going={going} />}
                </Fragment>
              );
            })}
          </div>
        </section>
      ))}
      {lines.length > 0 && (
        <section className="ou-day" data-first={!days.length ? '' : undefined} data-testid="outputs-files">
          {days.length > 0 && <Section title={t('ui.Outputs.otherFiles')} />}
          <Rows>{lines.map(({ p, name }) => <FileLine key={p.path} p={p} name={name} words={words} when={dateOf(p.lastTouched, now, lang)}
            open={path === p.path} onOpen={onOpenFile} onStar={onStarFile} />)}</Rows>
        </section>
      )}
    </>
  );
});
