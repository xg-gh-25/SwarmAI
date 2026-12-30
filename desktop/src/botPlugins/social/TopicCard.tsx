/**
 * TopicCard: one topic, a row a platform: what it is there ("10 pages", "a thread of 3", "left out:
 * why") and one button by the way it goes out. The row picked shows its post beside it, as readers
 * will see it. On the whole card one button is the main one: the next thing to do.
 *
 * @exports TopicCard
 */
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useArrive, useBots } from '../../components/bots/kit';
import { Act, Chevron, Icon, Tag } from '../../components/look';
import { OfChannel, useMake, useSocial } from './api';
import { dateOf, mainRow, nextPart, outOf, parts, running, type Card, type Row } from './model';
import { BOT } from './queries';
import { useGoing } from './going';
import { PostPanel } from './PostPanel';
import { ReadPost } from './PostView';
import { social } from './routes';
import { doingText, isForm, whyText, named, outTime } from './words';

const ICON = { pages: 'photo_library', posts: 'subject', film: 'movie' } as const;
const STATE_ICON: Record<Row['is'], string> = { window: 'pending', half: 'pending', ready: '', stopped: 'error', published: 'check_circle', writing: 'edit_note', left_out: 'block', not_written: 'error', said_no: 'block', sent_back: 'undo', open: 'radio_button_unchecked', written: 'task_alt' };

export function TopicCard({ card, first, open, onToggle }: { card: Card; first: boolean; open: boolean; onToggle?: () => void }) {
  const { t } = useTranslation();
  const { bot, busy, name } = useSocial();
  const { picked, hold, putAway } = useBots();
  const head = useArrive<HTMLHeadingElement>(card.key);
  const main = mainRow(card.rows);
  // the row picked (a link picks one), else the one with something to do, which then stays:
  // whatever is finished meanwhile, the post being read does not change under the person
  const zone = `social-row-${card.key}`;
  const last = useRef<string | undefined>(undefined);
  const of = (id: string | null | undefined) => card.rows.find((r) => r.channel.id === id);
  const shown = of(picked[zone]) ?? of(last.current) ?? main ?? card.rows.find((r) => r.post) ?? card.rows[0];
  last.current = open ? shown?.channel.id : undefined;
  // the row whose button was pressed: what it opens is opened by its post, once that is there (./PostPanel)
  const [pressed, setPressed] = useState<string | null>(null);
  const pickRow = (id: string, start = false) => { setPressed(start ? id : null); hold(zone, id); };
  // its steps are on the page: the next thing to do is one of them, else the button of the next row
  const [going] = useGoing(shown?.post?.id ?? '');
  const steps = !!going?.on && (shown?.is === 'ready' || shown?.is === 'half');
  const line = bot.settings?.lines.find((l) => l.id === card.line)?.name;
  if (!open) {
    const todo = card.rows.filter((r) => ['ready', 'half', 'stopped', 'window'].includes(r.is));
    return (
      <button type="button" className="lk-card lk-row so-shut text-left" aria-expanded={false} onClick={onToggle} data-testid="social-card-shut" data-item-id={card.key}>
        <span className="lk-mark" data-hue={4}><Icon n="article" size="xs" /></span>
        <span className="lk-say"><b className="font-semibold">{card.title}</b><small>{todo.map((r) => `${name(r.channel.id)}${t('ui.Bots.colon')}${r.post ? isForm(r.post, t) : ''}`).join(' · ')}</small></span>
        <Icon n="expand_more" />
      </button>
    );
  }
  const tomorrow = new Date();
  tomorrow.setDate(tomorrow.getDate() + 1);
  const ready = card.rows.flatMap((r) => (r.post && (r.is === 'ready' || r.is === 'stopped') ? [r.post.id] : []));
  const canWait = card.topic && ready.length > 0 && !card.rows.some((r) => r.is === 'half' || r.is === 'window');
  return (
    <article className={first ? 'lk-focus' : 'lk-card so-plain'} data-hue={4} data-testid="social-card" data-item-id={card.key}>
      <div className="so-head">
        <div className="min-w-0 flex-1">
          <h3 className="bt-ask" ref={head} tabIndex={-1}>{card.title}</h3>
          <p className="bt-note">{line && <Tag hue={4}>{line}</Tag>}{card.topic?.claim && card.topic.claim !== card.title && <span>{card.topic.claim}</span>}</p>
        </div>
        {canWait && <Act small icon="event" disabled={!!busy} data-testid="social-not-today"
          onClick={() => putAway({ ids: ready, bot: BOT, said: t('ui.Social.offTillTomorrow'), write: () => social.topic(card.topic!.id, { not_before: dateOf(tomorrow) }) })}>{t('ui.Social.notToday')}</Act>}
      </div>
      <div className="so-body">
        <ul className="so-rows" data-testid="social-rows">
          {card.rows.map((r) => <PlatformRow key={r.channel.id} card={card} row={r} lead={r === main && !steps} picked={r === shown} onPick={(start) => pickRow(r.channel.id, start)} />)}
        </ul>
        <div className="so-shown">
          {shown?.is === 'sent_back' ? <SentBack key={shown.post.id} row={shown} topic={card.topic?.id} />
            : shown?.post ? <OfChannel key={shown.post.id} id={shown.channel.id}><PostPanel card={card} row={shown as Row & { post: NonNullable<Row['post']> }} lead={steps} start={pressed === shown.channel.id} onStarted={() => setPressed(null)} /></OfChannel>
            : shown && <NoPost row={shown} />}
        </div>
      </div>
    </article>
  );
}

/** `lead`: its button is the main one of the card. */
function PlatformRow({ card, row: r, lead, picked, onPick }: { card: Card; row: Row; lead: boolean; picked: boolean; onPick: (start?: boolean) => void }) {
  const { t, i18n } = useTranslation();
  const { bot, run, busy, name, openPost } = useSocial();
  const make = useMake();
  const { pick } = useBots();
  const [going, setGoing] = useGoing(r.post?.id ?? '');
  const c = r.channel;
  const p = r.post;
  const off = !!busy || !bot.here;
  const write = (label: string, testid: string) => (
    <Act small icon="edit_note" disabled={off || !!bot.run && !bot.run.ended_at && !bot.run.result} data-testid={testid} onClick={() => { void make({ topic_id: card.topic?.id, channels: [c.id] }); }}>{label}</Act>);
  const start = () => { onPick(c.way !== 'by_hand'); if (c.way !== 'window') setGoing({ on: true }); };
  const act = () => {
    switch (r.is) {
      case 'ready': return <Act small main={lead} icon={c.way === 'intent' ? 'open_in_new' : 'publish'} disabled={off || (going?.on && picked)} onClick={start} data-testid={`social-go-${c.id}`}>{c.way === 'intent' ? named(t, 'ui.Social.openIn', { name: name(c.id) }) : t('ui.Social.publish')}</Act>;
      case 'half': return <Act small main={lead} icon="arrow_forward" disabled={off || (going?.on && picked)} onClick={() => { onPick(); setGoing({ on: true }); }} data-testid={`social-go-${c.id}`}>{t('ui.Social.goOn')}</Act>;
      case 'stopped': return <Act small main={lead} icon="build" onClick={() => { onPick(); pick('social-fix', `fix-${p!.id}`); }} data-testid={`social-fix-${c.id}`}>{t('ui.Social.fix', { count: p!.problems.length })}</Act>;
      case 'window': return !picked && <Act small icon="visibility" onClick={() => onPick()}>{t('ui.Social.look')}</Act>;
      case 'published': return <Act small icon="bar_chart" onClick={() => openPost(p!)} data-testid={`social-numbers-${c.id}`}>{t('ui.Social.itsNumbers')}</Act>;
      case 'left_out': return write(t('ui.Social.writeAnyway'), `social-anyway-${c.id}`);
      case 'sent_back': return !picked && <Act small icon="visibility" onClick={() => onPick()} data-testid={`social-look-${c.id}`}>{t('ui.Social.look')}</Act>;
      case 'not_written': return write(t('ui.Social.writeAgain'), `social-again-${c.id}`);
      case 'said_no': return <Act small icon="undo" disabled={off} onClick={() => { void run('back', () => social.topic(card.topic!.id, { at: { [c.id]: 'open' } })); }} data-testid={`social-back-${c.id}`}>{t('ui.Social.afterAll')}</Act>;
      case 'open': return write(t('ui.Social.writeIt'), `social-write-${c.id}`);
      default: return null;
    }
  };
  const say = rowText(r, t, i18n.language);
  const mark = r.step ? 'edit_note' : STATE_ICON[r.is] || ICON[p?.kind ?? 'posts'];
  return (
    <li className="so-row" data-picked={picked || undefined} data-is={r.is} data-testid={`social-row-${c.id}`}>
      <button type="button" className="so-row-what text-left" aria-pressed={picked} onClick={() => onPick()} title={say} data-testid={`social-pick-${c.id}`}>
        <Icon n={mark} /><span className="min-w-0 flex-1"><b>{name(c.id)}</b><small>{say}</small></span>{!picked && <Chevron />}
      </button>
      {act()}
    </li>
  );
}

/** What a platform's row says under its name. */
export function rowText(r: Row, t: ReturnType<typeof useTranslation>['t'], lang: string): string {
  const p = r.post;
  const again = r.step && p ? ` · ${t('ui.Social.againNow', { doing: doingText(r.step, t) })}` : '';
  switch (r.is) {
    case 'ready': return `${isForm(p!, t)}${again}`;
    case 'stopped': return `${isForm(p!, t)} · ${t('ui.Social.toFix', { count: p!.problems.length })}${again}`;
    case 'half': return nextPart(p!) === null ? isForm(p!, t) : t('ui.Social.halfOut', { n: outOf(p!).size, of: parts(p!) });
    case 'window': return t('ui.Social.inWindow');
    case 'published': return t('ui.Social.outAt', { what: isForm(p!, t), time: outTime(p!.published_at, lang) });
    case 'writing': return doingText(r.step, t);
    case 'left_out': return t('ui.Social.leftOut', { why: whyText(r.why, t) || t('ui.Social.noReason') });
    case 'not_written': return t('ui.Social.notWritten', { why: whyText(r.why, t) || t('ui.Social.noReason') });
    case 'sent_back': return t(r.why?.code === 'score_low' ? 'ui.Social.belowBar' : 'ui.Social.sentBack', { why: whyText(r.why, t) || t('ui.Social.noReason'), score: r.why?.params?.score, min: r.why?.params?.min });
    case 'said_no': return t('ui.Social.notFor');
    case 'written': return t('ui.Social.writtenBefore');
    default: return t('ui.Social.notYet');
  }
}

/** A post the review sent back: its score, what it says, and the post to be read. The person may take it all the same. */
function SentBack({ row: { channel: c, post: p, why }, topic }: { row: Row & { is: 'sent_back' }; topic?: string }) {
  const { t } = useTranslation();
  const { bot, busy, run } = useSocial();
  const make = useMake();
  const off = !!busy || !bot.here;
  return (
    <div data-testid="social-sent-back" data-item-id={p.id}>
      <div className="so-fix">
        <p className="pb-claim">{whyText(why, t) || t('ui.Social.noReason')}</p>
        <div className="lk-acts so-after">
          <Act small icon="publish" disabled={off} onClick={() => { void run('ready', () => social.setState(c.id, p.id, 'ready', p.state)); }} data-testid="social-take-anyway">{t('ui.Social.takeAnyway')}</Act>
          <Act small icon="edit_note" disabled={off || running(bot.run) || !topic} onClick={() => { void make({ topic_id: topic, channels: [c.id] }); }} data-testid={`social-again-${c.id}`}>{t('ui.Social.writeAgain')}</Act>
        </div>
      </div>
      <OfChannel id={c.id}><ReadPost channel={c} post={p} /></OfChannel>
    </div>
  );
}

/** The row picked has no post: why, whole. */
function NoPost({ row }: { row: Row }) {
  const { t, i18n } = useTranslation();
  const { name } = useSocial();
  return (
    <div className="so-none" data-testid="social-no-post">
      <Icon n={row.is === 'writing' ? 'edit_note' : 'block'} size="md" />
      <b>{named(t, row.is === 'writing' ? 'ui.Social.noPostWriting' : 'ui.Social.noPost', { name: name(row.channel.id) })}</b>
      <p>{rowText(row, t, i18n.language)}</p>
    </div>
  );
}
