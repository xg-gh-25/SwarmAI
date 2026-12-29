/**
 * Topics: what will be written, in that order; each row says all of it, nothing is folded. The
 * one that is written next has the day in place of a button and the Bot's own ground: the one
 * the person marked, or the first when they marked none. A press on another row makes that the
 * next one. What is put away has a way back. The person's own topic is worked out in a chat,
 * which adds it.
 *
 * @exports Topics, toTopics
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Act, Go, Section, Tag } from '../../look';
import { webUrl } from '../../inbox/parts';
import { socialService, type Topic } from '../../../services/social';
import { OpenLink, useBots } from '../kit';
import { usePublish } from './api';
import { isRunning, nextWhen, openTopics } from './model';
import { topicChatPrompt } from './prompts';
import { lineName } from './words';

/** Rows shown before "more". */
const ROWS = 4;
const TOPICS_ID = 'publish-topics';

export function Topics() {
  const { t } = useTranslation();
  const { page } = usePublish();
  const { gone, toChat } = useBots();
  const [line, setLine] = useState('');
  const [more, setMore] = useState(false);
  const all = openTopics(page.topics).filter((x) => !gone.has(x.id));
  const next = all.find((x) => x.state !== 'writing');
  const lines = (page.settings?.lines ?? []).filter((l) => all.some((x) => x.line === l.id));
  // the line shown had its last topic put away: all of them again
  const only = lines.some((l) => l.id === line) ? line : '';
  const shown = all.filter((x) => !only || x.line === only);
  const rows = more ? shown : shown.slice(0, ROWS);
  return (
    <section className="bt-part" id={TOPICS_ID} tabIndex={-1} data-testid="publish-topics">
      <Section title={t('ui.Publish.topics')} icon="lightbulb" hue={4} count={all.length || undefined}>
        <span className="lk-gap" />
        {lines.length > 1 && (
          <div className="lk-seg" role="group" aria-label={t('ui.Publish.topicsFilter')}>
            {[{ id: '', name: t('ui.Publish.allLines') }, ...lines].map((l) => (
              <button key={l.id} type="button" aria-pressed={only === l.id} onClick={() => setLine(l.id)} data-testid={`publish-line-${l.id || 'all'}`}>{l.name}</button>
            ))}
          </div>
        )}
        <Act small icon="add_comment" onClick={() => toChat(topicChatPrompt(t))} data-testid="publish-own-topic">{t('ui.Publish.ownTopic')}</Act>
      </Section>
      <p className="bt-note">{t(all.length ? 'ui.Publish.topicsNote' : 'ui.Publish.noTopics')}</p>
      {all.length > 0 && (
        <div className="lk-card mt-2">
          <div className="lk-rows">{rows.map((x, i) => <TopicRow key={x.id} topic={x} above={shown[i - 1]} next={x === next} />)}</div>
          {shown.length > ROWS && <div className="bt-more"><Go down={!more} onClick={() => setMore(!more)} aria-expanded={more} data-testid="publish-topics-more">
            {more ? t('ui.Publish.fewer') : t('ui.Publish.moreTopics', { count: shown.length - ROWS })}</Go></div>}
        </div>
      )}
    </section>
  );
}

function TopicRow({ topic: x, above, next }: { topic: Topic; above?: Topic; next: boolean }) {
  const { t } = useTranslation();
  const { platform, page, run, busy } = usePublish();
  const { putAway } = useBots();
  const when = nextWhen(page);
  const at = page.settings?.at ?? '';
  // the one that is next goes to the first place, which may be out of sight: said
  const change = (key: string, what: Parameters<typeof socialService.topic>[2]) => { void run(key, () => socialService.topic(platform, x.id, what), what.state ? t('ui.Publish.isFirst', { title: x.title }) : undefined); };
  const writing = x.state === 'writing';
  // the first place is the next one's: over one the person marked, going up is being marked
  const up = () => { if (above) change('up', above.state === 'next' ? { state: 'next' } : { before: above.id }); };
  return (
    <div className="pb-topic" data-hue={next ? 4 : undefined} data-next={next || undefined} data-testid="publish-topic" data-item-id={x.id}>
      <Act small icon="arrow_upward" disabled={!above || above.state === 'writing' || !!busy} aria-label={t('ui.Publish.moveUp', { title: x.title })} title={t('ui.Publish.up')} onClick={up} data-testid="publish-topic-up" />
      <div className="lk-say">
        <b className="font-semibold">{x.title}</b>
        <span className="text-[var(--color-text-secondary)]">{x.question ?? x.claim}</span>
        <small>{lineName(page, x.line) && `${lineName(page, x.line)} · `}<From topic={x} /></small>
      </div>
      {writing ? <Tag hue="run" icon="edit_note">{t('ui.Publish.beingWritten')}</Tag> : (
        <div className="pb-topic-acts">
          {next ? <Tag hue={4} icon="event" data-testid="publish-topic-is-next">{t(`ui.Publish.next_${when}`, { at })}</Tag>
            : <Act small icon="event" disabled={!!busy} onClick={() => change('next', { state: 'next' })} data-testid="publish-topic-next">{t(`ui.Publish.write_${when}`)}</Act>}
          <Act small icon="edit_note" disabled={!!busy || !page.here || isRunning(page.run)} data-testid="publish-topic-now"
            onClick={() => { void run('make', () => socialService.make(platform, x.id), t('ui.Publish.startedWriting')); }}>{t('ui.Publish.writeNow')}</Act>
          <Act small icon="close" disabled={!!busy} data-testid="publish-topic-drop" aria-label={t('ui.Publish.putAway', { title: x.title })} title={t('ui.Publish.topicDropped')}
            // the row below stands here at once: the second click of a double click is not for it
            onClick={(e) => { if (e.detail < 2) putAway({ ids: [x.id], bot: platform, write: () => socialService.topic(platform, x.id, { state: 'dropped' }), said: t('ui.Publish.topicDropped') }); }} />
        </div>
      )}
    </div>
  );
}

/** Where it comes from; its documents show on hover and on focus. */
function From({ topic: x }: { topic: Topic }) {
  const { t } = useTranslation();
  if (x.from === 'person') return <>{t('ui.Publish.from_person')}</>;
  const text = x.from === 'comments' ? t('ui.Publish.from_comments') : t('ui.Publish.from_sources', { count: x.sources.length });
  if (!x.sources.length) return <>{text}</>;
  return (
    <span className="pb-from" tabIndex={0} data-testid="publish-topic-from">{text}
      <span className="pb-pop">
        {x.sources.map((ref) => {
          const url = ref.startsWith('signal:') ? webUrl(ref.slice(7)) : null;
          return url ? <OpenLink key={ref} small url={url} label={new URL(url).host} /> : <span key={ref}>{ref.slice(ref.indexOf(':') + 1)}</span>;
        })}
      </span>
    </span>
  );
}

/** Goes to the topics, from the card of a day without a post. */
export function toTopics() {
  const at = document.getElementById(TOPICS_ID);
  at?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
  at?.focus({ preventScroll: true });
}
