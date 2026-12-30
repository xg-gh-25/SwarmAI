/**
 * Topics: the pool, in the order it is written in, one line a topic so that twenty stay readable:
 * what is written next, what waits for the person's answer, the others, and at the end what is written
 * everywhere or put away. A topic opened shows its claim, its evidence with where it comes from, the
 * platforms it is written for, where it was written already, and "Write now".
 *
 * @exports Topics
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Rest, useBots, OpenLink, type RestGroup } from '../../components/bots/kit';
import { Act, Icon, Open, Section, Tag } from '../../components/look';
import { useMake, useSocial } from './api';
import { Evidence } from './Evidence';
import { asking, nextTurn, onChannels, openFor, pool, rowsOf, running, wants, type Row } from './model';
import { topicChatPrompt } from './prompts';
import { Questions } from './Questions';
import { BOT } from './queries';
import { social, type Topic, type TopicChange } from './routes';
import { Head } from './Head';
import { rowText } from './TopicCard';
import { sourceName, turnText, nameOf } from './words';

const ZONE = 'social-topic';

export function Topics() {
  const { t, i18n } = useTranslation();
  const { bot, busy, run } = useSocial();
  const { gone, toChat } = useBots();
  const [line, setLine] = useState('');
  const all = pool(bot, gone);
  const lines = (bot.settings?.lines ?? []).filter((l) => [...all.next, ...all.waits, ...all.open].some((x) => x.line === l.id));
  // the subject shown had its last topic put away: all of them again
  const only = lines.some((l) => l.id === line) ? line : '';
  const of = (rows: Topic[]) => rows.filter((x) => !only || x.line === only);
  const n = all.next.length + all.waits.length + all.open.length;
  const turn = nextTurn(bot);
  const order = [...all.next, ...all.open];
  const place = (x: Topic) => order.indexOf(x) + 1;
  const list = (key: string, title: string, rows: Topic[], note?: string) => rows.length > 0 && (
    <section className="bt-part" data-testid={`social-topics-${key}`}>
      <Section title={title} icon={key === 'waits' ? 'help' : key === 'next' ? 'event' : 'format_list_numbered'} hue={key === 'waits' ? 'soon' : 4} count={key === 'next' ? undefined : rows.length} />
      {note && <p className="bt-note so-under">{note}</p>}
      <div className="lk-card"><div className="lk-rows">{rows.map((x) => <TopicRow key={x.id} topic={x} above={order[order.indexOf(x) - 1]} nth={key === 'waits' ? undefined : place(x)} />)}</div></div>
    </section>
  );
  const quiet = (x: Topic, act: React.ReactNode, note?: string) => (
    <div key={x.id} className="lk-row" data-testid="social-topic-low" data-item-id={x.id}><span className="lk-say"><b className="font-semibold">{x.title}</b><small>{note}</small></span>{act}</div>);
  const rest: RestGroup[] = [
    { key: 'written', icon: 'task_alt', label: t('ui.Social.restWritten'), count: all.done.length, body: () => all.done.map((x) => <TopicRow key={x.id} topic={x} />) },
    { key: 'out', icon: 'block', label: t('ui.Publish.restTopics'), count: all.out.length, body: () => all.out.map((x) => quiet(x,
      <Act small icon="undo" disabled={!!busy} onClick={() => { void run('back', () => social.topic(x.id, { out: false })); }} data-testid="social-topic-back">{t('ui.Publish.bringBack')}</Act>, x.claim)) },
  ];
  return (
    <>
      <Head view="topics" title={n ? t('ui.Social.head_topics', { count: n }) : t('ui.Social.head_noTopics')} sub={turnText(turn, bot.settings?.at ?? '', t, i18n.language)} />
      <div className="so-tools">
        {lines.length > 1 && (
          <div className="lk-seg" role="group" aria-label={t('ui.Publish.topicsFilter')}>
            {[{ id: '', name: t('ui.Publish.allLines') }, ...lines].map((l) => <button key={l.id} type="button" aria-pressed={only === l.id} onClick={() => setLine(l.id)} data-testid={`social-line-${l.id || 'all'}`}>{l.name}</button>)}
          </div>
        )}
        <span className="lk-gap" />
        <Act icon="add" disabled={!bot.here} onClick={() => toChat(topicChatPrompt(t))} data-testid="social-own-topic">{t('ui.Publish.ownTopic')}</Act>
      </div>
      {!n && <p className="pb-claim" data-testid="social-no-topics">{t('ui.Social.noTopicsNote')}</p>}
      {list('next', t('ui.Social.isNext'), of(all.next))}
      {list('waits', t('ui.Social.waitForYou'), of(all.waits), t('ui.Social.waitNote'))}
      {list('open', t('ui.Social.then'), of(all.open), t('ui.Social.thenNote'))}
      <Rest zone="social-topics-rest" groups={rest} />
    </>
  );
}

const DOT: Record<Row['is'], string> = { ready: 'check', half: 'pending', window: 'pending', stopped: 'error', published: 'check_circle', writing: 'edit_note', left_out: 'block', not_written: 'error', said_no: 'block', sent_back: 'undo', open: '', written: 'task_alt' };
/** One line: its place, its title, where it stands on each platform. */
function TopicRow({ topic: x, above, nth }: { topic: Topic; above?: Topic; nth?: number }) {
  const { t, i18n } = useTranslation();
  const { bot, name } = useSocial();
  const { picked, hold } = useBots();
  const open = picked[ZONE] === x.id;
  const line = bot.settings?.lines.find((l) => l.id === x.line)?.name;
  const rows = rowsOf(bot, x.id, x);
  const being = running(bot.run) && bot.run.topic_id === x.id;
  const asks = asking(x).length;
  // named only where it is not for every platform, or was somewhere already
  const only = x.channels && rows.length < onChannels(bot).length && rows.every((r) => r.is === 'open') ? rows.map((r) => name(r.channel.id)).join(t('ui.Bots.listSep')) : '';
  const from = x.from === 'person' ? t('ui.Publish.from_person') : x.from === 'comments' ? t('ui.Publish.from_comments') : t('ui.Publish.from_sources', { count: x.sources.length });
  return (
    <Open open={open} onToggle={() => hold(ZONE, open ? null : x.id)} data-testid="social-topic" data-item-id={x.id}
      row={<>
        {nth !== undefined && <span className="so-nth" aria-hidden>{nth}</span>}
        <span className="lk-say"><b className={`font-semibold${open ? '' : ' lk-cut'}`}>{x.title}</b><small className="lk-cut">{[line, from].filter(Boolean).join(' · ')}</small></span>
        <span className="so-chips">
          {being ? <Tag hue="run" icon="edit_note">{t('ui.Publish.beingWritten')}</Tag>
            : x.waits && asks > 0 ? <Tag hue="soon" icon="help">{t('ui.Social.asksOf', { count: asks })}</Tag>
              : only ? <span className="so-chip" data-is="open">{t('ui.Social.onlyFor', { names: only })}</span>
              : rows.filter((r) => r.is !== 'open' || rows.length < onChannels(bot).length || rows.some((y) => y.is !== 'open')).map((r) => <span key={r.channel.id} className="so-chip" data-is={r.is} title={rowText(r, t, i18n.language)}>{DOT[r.is] && <Icon n={DOT[r.is]} size="xs" />}{name(r.channel.id)}</span>)}
        </span>
      </>}>
      <Detail topic={x} above={above} rows={rows} />
    </Open>
  );
}

function Detail({ topic: x, above, rows }: { topic: Topic; above?: Topic; rows: Row[] }) {
  const { t, i18n } = useTranslation();
  const { bot, run, busy, name } = useSocial();
  const { putAway } = useBots();
  const make = useMake();
  const change = (key: string, what: TopicChange, said?: string) => { void run(key, () => social.topic(x.id, what), said); };
  const on = onChannels(bot);
  const off = !!busy || !bot.here;
  const chosen = on.filter((c) => wants(x, c.id));
  const todo = chosen.filter((c) => openFor(x, c.id));
  const tick = (id: string) => {
    // a pick of a platform that is off now stays as it was made; every one again is no pick
    const to = bot.channels.filter((c) => (c.id === id ? !wants(x, id) : wants(x, c.id))).map((c) => c.id);
    change('channels', { channels: to.length === bot.channels.length ? null : to });
  };
  const past = rows.filter((r) => r.is !== 'open');
  const written = todo.length === 0;
  return (
    <div className="so-topic" data-testid="social-topic-open">
      {x.question && <p className="bt-said">{x.question}</p>}
      <p className="so-claim">{x.claim}</p>
      {asking(x).length > 0 && !written && <div className="so-box"><h5>{t('ui.Social.onlyYou')}</h5><Questions topic={x} main={!!x.waits} /></div>}
      <Evidence topic={x} />
      {!x.core && x.sources.length > 0 && (
        <ul className="so-from" aria-label={t('ui.Social.readFrom')}>{x.sources.map((s) => { const n = sourceName(s, t); return <li key={s}>{n.url ? <OpenLink small url={n.url} label={n.text} /> : <span className="font-mono">{n.text}</span>}</li>; })}</ul>
      )}
      <h5>{t('ui.Social.writeFor')}</h5>
      <div className="so-ticks" role="group" aria-label={t('ui.Social.writeFor')}>
        {on.map((c) => {
          const yes = wants(x, c.id);
          const row = past.find((r) => r.channel.id === c.id);
          // the last one stays: a topic for no platform is one to put away
          const lastOne = yes && chosen.length === 1;
          return (
            <div key={c.id} className="so-tickrow">
              <label><input type="checkbox" checked={yes} disabled={off || lastOne || !!row} onChange={() => tick(c.id)} data-testid={`social-for-${c.id}`} />{nameOf(c, i18n.language)}</label>
              {row && <span className="so-beside">{rowText(row, t, i18n.language)}</span>}
              {row && ['left_out', 'not_written', 'sent_back'].includes(row.is) && <Act small icon="edit_note" disabled={off || running(bot.run)} onClick={() => { void make({ topic_id: x.id, channels: [c.id] }); }} data-testid={`social-topic-anyway-${c.id}`}>{t(row.is === 'left_out' ? 'ui.Social.writeAnyway' : 'ui.Social.writeAgain')}</Act>}
              {row && row.is === 'said_no' && <Act small icon="undo" disabled={off} onClick={() => change('back', { at: { [c.id]: 'open' } })}>{t('ui.Social.afterAll')}</Act>}
            </div>
          );
        })}
        {!on.length && <p className="bt-note">{t('ui.Social.noPlatformOn')}</p>}
      </div>
      <div className="lk-acts so-after">
        {!written && <Act small main={!x.waits} icon="edit_note" disabled={off || running(bot.run) || !!x.waits} title={x.waits ? t('ui.Social.waitNote') : undefined} data-testid="social-topic-now"
          onClick={() => { void make({ topic_id: x.id, channels: todo.map((c) => c.id) }); }}>{t('ui.Social.writeNowFor', { names: todo.map((c) => name(c.id)).join(t('ui.Bots.listSep')) })}</Act>}
        {!written && !x.next && !x.waits && <Act small icon="event" disabled={off} onClick={() => change('next', { next: true }, t('ui.Publish.isFirst', { title: x.title }))} data-testid="social-topic-next">{t('ui.Publish.write_later')}</Act>}
        {!written && above && <Act small icon="arrow_upward" disabled={off} onClick={() => change('up', above.next ? { next: true } : { before: above.id })} data-testid="social-topic-up">{t('ui.Publish.up')}</Act>}
        <Act small icon="close" disabled={off} onClick={(e) => { if (e.detail < 2) putAway({ ids: [x.id], bot: BOT, said: t('ui.Social.topicOut'), write: () => social.topic(x.id, { out: true }) }); }} data-testid="social-topic-out">{t('ui.Social.dontWrite')}</Act>
      </div>
    </div>
  );
}
