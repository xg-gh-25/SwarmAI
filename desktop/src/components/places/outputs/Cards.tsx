/**
 * Cards — one outcome: large at the top of the page (`Large`), or a card (`Card`), which is a
 * row of a list when the page is narrow (outputs.css). A single file found by the search is a
 * line (`FileLine`).
 *
 * @exports Card, Large, FileLine
 */
import { memo } from 'react';
import { useTranslation } from 'react-i18next';
import type { Product } from '../../../services/radar';
import { fileBadge } from '../../layout/outcomes';
import { Ic } from '../../bots/kit';
import { Marked, State } from '../kit';
import type { Maker } from './chat';
import { placeOf, type Made } from './model';
import { Picture } from './Picture';
import { amount, kindWord, stageOf, versionOf, whereFound } from './words';

function Star({ on, name, onClick }: { on: boolean; name: string; onClick: () => void }) {
  const { t } = useTranslation();
  const label = t(on ? 'ui.Outputs.unstar' : 'ui.Outputs.star', { name });
  return (
    <button type="button" className="ou-star" aria-pressed={on} aria-label={label} title={label} onClick={onClick} data-testid="outputs-star"><Ic n="star" /></button>
  );
}

/** The Brain it belongs to, and whether a Hive made it. */
function whose(o: Made, t: (k: string) => string): string {
  return [o.brain ?? t('ui.Outputs.general'), o.run && t('ui.Outputs.fromHive')].filter(Boolean).join(' · ');
}

export interface CardProps {
  o: Made;
  /** its file is open beside the page */
  open: boolean;
  /** when it was made, as this list says it */
  when: string;
  starred: boolean;
  /** absent: none of its files is in the list a star is kept in */
  onStar?: (o: Made) => void;
  onOpen: (o: Made) => void;
  /** unfolded under the card: a work with nothing to open yet */
  unfolded?: boolean;
  words?: string;
  /** it is also shown large: a card only where the large one is not */
  alsoLarge?: boolean;
}

export const Card = memo(function Card({ o, open, when, starred, onStar, onOpen, unfolded, words = '', alsoLarge }: CardProps) {
  const { t } = useTranslation();
  const stage = stageOf(o.work, t);
  const said = whose(o, t);
  const found = whereFound(placeOf(o), o.title, said, words);
  return (
    <article className="ou-card" data-row data-path={o.opens ?? undefined} data-open={open || undefined} data-stack={o.kind === 'screenshot' && o.files.length > 1 ? '' : undefined}
      data-also-large={alsoLarge ? '' : undefined} data-testid="outputs-card" data-kind={o.kind} data-key={o.key}>
      <button type="button" className="ou-open" title={o.opens ?? placeOf(o)} onClick={() => onOpen(o)} data-testid="outputs-open"
        {...(o.opens ? { 'aria-pressed': open } : { 'aria-expanded': !!unfolded })}>
        <Picture o={o} note={amount(o, t)} />
        <b className="ou-title"><Marked text={o.title} words={words} /></b>
        <small>{stage ? <State state="working">{stage}</State>
          : found ? <>{when && `${when} · `}<Marked text={found} words={words} /></> : [when, said].filter(Boolean).join(' · ')}</small>
      </button>
      {onStar && <Star on={starred} name={o.title} onClick={() => onStar(o)} />}
    </article>
  );
});

export function Large({ o, open, when, maker, going, starred, onStar, onOpen, onChat }: Pick<CardProps, 'o' | 'open' | 'when' | 'starred' | 'onStar' | 'onOpen'> & {
  maker: Maker; going: boolean; onChat: (o: Made) => void;
}) {
  const { t } = useTranslation();
  const stage = stageOf(o.work, t);
  const what = [kindWord(o, t), amount(o, t), versionOf(o.work, t), whose(o, t)].filter(Boolean).join(' · ');
  return (
    <section className="ou-large" aria-label={o.title} data-testid="outputs-large" data-key={o.key} data-open={open || undefined}>
      {/* the same as Open, for the pointer */}
      <button type="button" className="ou-large-pic" tabIndex={-1} aria-hidden onClick={() => onOpen(o)}><Picture o={o} /></button>
      <div className="ou-large-text">
        <State state={stage ? 'working' : 'done'}>{stage || t('ui.Outputs.madeAt', { when })}</State>
        <h3 title={o.title}>{o.title}</h3>
        <p className="ou-what">{what}</p>
        {maker.name && <p className="ou-chat pl-quiet" data-testid="outputs-large-chat">{t('ui.Outputs.fromChat', { name: maker.name })}</p>}
        <div className="bt-acts">
          <button type="button" className="btn-md btn-primary" aria-pressed={open} onClick={() => onOpen(o)} data-testid="outputs-large-open">{t('ui.Outputs.open')}</button>
          <button type="button" className="btn-md btn-secondary" disabled={going} onClick={() => onChat(o)} data-testid="outputs-large-chat-go">
            {t(maker.name || maker.asking ? 'ui.Outputs.toChat' : 'ui.Outputs.inChat')}</button>
          {onStar && <Star on={starred} name={o.title} onClick={() => onStar(o)} />}
        </div>
      </div>
    </section>
  );
}

export function FileLine({ p, name, when, open, onOpen, onStar, words }: {
  p: Product; name: string; when: string; open: boolean; onOpen: (p: Product) => void; onStar: (p: Product) => void; words: string;
}) {
  const { badge, color } = fileBadge(p.path);
  return (
    <div className="ou-line" data-row data-path={p.path} data-open={open || undefined} data-testid="outputs-file">
      <button type="button" aria-pressed={open} title={p.path} onClick={() => onOpen(p)} data-testid="outputs-file-open">
        <em style={{ '--ou-h': color } as React.CSSProperties}>{badge}</em>
        <span><b><Marked text={name} words={words} /></b><small dir="rtl"><bdi>{p.path.slice(0, Math.max(0, p.path.lastIndexOf('/')))}</bdi></small></span>
        <small>{when}</small>
      </button>
      <Star on={!!p.starred} name={name} onClick={() => onStar(p)} />
    </div>
  );
}
