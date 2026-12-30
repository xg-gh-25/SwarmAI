/**
 * Learned: what the numbers and the readers say, a card each: what it is, both numbers and how
 * many notes they come from, and the notes themselves on demand. Used by itself until the
 * person withdraws it, proposed until they say yes, or not known yet and how much is missing.
 *
 * @exports Learned, FindingActs
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Act, Chevron, Go, Section, Tag, type Hue } from '../../components/look';
import { socialService, type Finding } from './social';
import { useBots } from '../../components/bots/kit';
import { useMakeNext, usePublish } from './api';
import { rateText } from './model';
import { findingHead, findingText } from './words';

const LOOK: Record<string, [Hue | undefined, string]> = { applied: ['good', 'check'], suggested: ['soon', 'help'], waiting: [undefined, 'hourglass_empty'] };
const RANK = ['suggested', 'applied', 'waiting'];
const CARDS = 3;

export function Learned() {
  const { t } = useTranslation();
  const { page } = usePublish();
  const { gone } = useBots();
  const [more, setMore] = useState(false);
  const all = page.findings.filter((f) => RANK.includes(f.state) && !gone.has(f.id)).sort((a, b) => RANK.indexOf(a.state) - RANK.indexOf(b.state));
  if (!all.length) return null;
  return (
    <section className="bt-part" data-testid="publish-learned">
      <Section title={t('ui.Publish.learned')} icon="lightbulb" hue={4} count={all.length} />
      <p className="bt-note">{t('ui.Publish.learnedNote')}</p>
      <div className="pb-cards">{(more ? all : all.slice(0, CARDS)).map((f) => <Card key={f.id} finding={f} />)}</div>
      {all.length > CARDS && <div className="mt-2"><Go down={!more} aria-expanded={more} onClick={() => setMore(!more)} data-testid="publish-findings-more">{more ? t('ui.Publish.fewer') : t('ui.Publish.moreComments', { count: all.length - CARDS })}</Go></div>}
    </section>
  );
}

function Card({ finding: f }: { finding: Finding }) {
  const { t, i18n } = useTranslation();
  const { page, openNote } = usePublish();
  const { picked, hold } = useBots();
  const [hue, icon] = LOOK[f.state];
  const open = picked.finding === f.id;
  const metric = String(f.params?.metric ?? '');
  const notes = f.evidence.flatMap((e) => { const note = page.notes.find((n) => n.id === e.note_id); return note ? [{ note, value: e.value }] : []; });
  // what readers asked rests on their comments
  const asked = page.comments.filter((c) => f.comment_ids.includes(c.id));
  return (
    <article className="lk-card pb-finding" data-testid="publish-finding" data-item-id={f.id}>
      <div><Tag hue={hue} icon={icon}>{t(`ui.Publish.finding_is_${f.state}`)}</Tag></div>
      {/* what a reader asked can be long; its comments are whole under it */}
      <h3 className={f.about === 'asked' ? 'lk-cut2' : undefined}>{findingHead(f, page, t)}</h3>
      <p>{findingText(f, t, i18n.language)}</p>
      {open && (
        <div className="pb-evidence">
          {asked.map((c) => <p key={c.id} className="pb-asked">{c.text}</p>)}
          {notes.map(({ note, value }) => (
            <button key={note.id} type="button" className="bt-src" onClick={() => openNote(note.id)} data-testid="publish-evidence">
              <span className="lk-cut min-w-0 flex-1">{note.title}</span>
              {metric && value != null && <small>{t(`ui.Publish.value_${metric}`, { rate: rateText(metric, value, i18n.language), defaultValue: '' })}</small>}<Chevron />
            </button>
          ))}
        </div>
      )}
      <div className="bt-acts">
        {notes.length + asked.length > 0 && <Act small icon={open ? 'expand_less' : 'fact_check'} aria-expanded={open} onClick={() => hold('finding', open ? null : f.id)} data-testid="publish-see-evidence">{t('ui.Publish.evidence')}</Act>}
        <FindingActs finding={f} />
      </div>
    </article>
  );
}

/** What the person says to it: take it back, or yes and no. */
export function FindingActs({ finding: f }: { finding: Finding }) {
  const { t } = useTranslation();
  const { platform, run, busy } = usePublish();
  const makeNext = useMakeNext();
  const { putAway } = useBots();
  const away = (state: 'withdrawn' | 'declined') => putAway({ ids: [f.id], bot: platform, write: () => socialService.finding(platform, f.id, state), said: t(`ui.Publish.finding_${state}`) });
  if (f.state === 'applied') return <Act small icon="undo" disabled={!!busy} onClick={() => away('withdrawn')} data-testid="publish-withdraw">{t('ui.Publish.withdraw')}</Act>;
  if (f.state !== 'suggested') return null;
  const asked = f.about === 'asked' && f.comment_ids[0];
  return (
    <>
      {asked
        ? <Act small icon="lightbulb" disabled={!!busy} onClick={() => makeNext(asked)} data-testid="publish-finding-topic">{t('ui.Publish.makeTopic')}</Act>
        : <Act small icon="check" disabled={!!busy} onClick={() => { void run('finding', () => socialService.finding(platform, f.id, 'applied'), t('ui.Publish.willUse')); }} data-testid="publish-finding-yes">{t('ui.Publish.useIt')}</Act>}
      <Act small icon="close" disabled={!!busy} onClick={() => away('declined')} data-testid="publish-finding-no">{t('ui.Publish.dontUse')}</Act>
    </>
  );
}
