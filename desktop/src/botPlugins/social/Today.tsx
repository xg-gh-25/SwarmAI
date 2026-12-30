/**
 * Today: what can I publish now, and what does Swarm need from me. The questions come first,
 * answered here; then a card for each topic that is ready, the first one open; a run says which
 * platform is at which step; what went out today; and on a day with nothing, why, and what comes next.
 *
 * @exports Today
 */
import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { clockTime } from '../../components/inbox/parts';
import { Mark, Rest, StopLine, useBots, type RestGroup } from '../../components/bots/kit';
import { Act, Icon, Section, Tag } from '../../components/look';
import { today } from './note';
import { Steps } from './WindowCard';
import { dayText, doingText, endedText, turnText, whyText } from './words';
import { useMake, useSocial } from './api';
import { asksNow, cards, doneToday, nextTopic, nextTurn, onChannels, openFor, putOff, rowsOf, running, type Card } from './model';
import { BOT } from './queries';
import { QuestionCard } from './Questions';
import { social, STEPS, type Run } from './routes';
import { ByHandNow, Head } from './Head';
import { ToComments } from './Comments';
import { rowText, TopicCard } from './TopicCard';
import { WindowSays } from './WindowSays';

export function Today() {
  const { t, i18n } = useTranslation();
  const { bot, busy, run } = useSocial();
  const { picked, hold, gone, editOf } = useBots();
  const make = useMake();
  const asks = asksNow(bot, gone);
  const ready = cards(bot, gone);
  const done = doneToday(bot, ready);
  const now = running(bot.run) ? bot.run : null;
  // the topic that is being written is one card with what is ready of it already
  const apart = now && !ready.some((c) => c.key === now.topic_id) ? now : null;
  const last = !now && bot.run && today(bot.run.started_at) ? bot.run : null;
  const posts = ready.reduce((n, c) => n + c.rows.filter((r) => ['ready', 'half', 'stopped', 'window'].includes(r.is)).length, 0);
  const turn = nextTurn(bot);
  const at = bot.settings?.at ?? '';
  const nothing = !ready.length && !now && !done.length;
  // beside other cards a run of today that gave less than was asked is said too
  const trouble = last && !nothing && (['failed', 'waiting'].includes(last.result ?? '') || last.reason?.code === 'yours_stands') ? last : null;
  const ended = now ? null : bot.run;       // a post that was sent back waits for the person whatever the day is
  const of = ended?.topic_id && Object.keys(ended.channels).length > 0 && !ready.some((c) => c.key === ended.topic_id) ? bot.topics.find((x) => x.id === ended.topic_id) : undefined;
  const triedRows = of ? rowsOf(bot, of.id, of) : [];
  const sentBack = triedRows.some((r) => r.is === 'sent_back');
  const back = triedRows.filter((r) => r.is === 'sent_back').length + ready.reduce((n, c) => n + c.rows.filter((r) => r.is === 'sent_back').length, 0);
  const title = [posts > 0 && t('ui.Social.head_ready', { count: posts }), back > 0 && t('ui.Social.head_back', { count: back }), asks.length > 0 && t(posts || back ? 'ui.Social.head_asksToo' : 'ui.Social.head_asks', { count: asks.length })].filter(Boolean).join(t('ui.Bots.comma'))
    || t(now ? 'ui.Social.head_writing' : done.length ? 'ui.Social.head_done' : 'ui.Social.head_nothing');
  const made = ready[0]?.rows.find((r) => r.post)?.post;
  const zone = 'social-card';
  // a link picks the first card with a post for its platform, and that row of it: once
  const linked = picked['social-linked'];
  const asked = linked ? ready.find((c) => c.rows.some((r) => r.channel.id === linked && r.post && r.is !== 'published')) : undefined;
  useEffect(() => {
    if (!linked) return;
    if (asked) { hold(zone, asked.key); hold(`social-row-${asked.key}`, linked); }
    hold('social-linked', null);
  }, [linked, asked, hold]);
  // the open card stays, also when another topic is ready meanwhile
  const kept = useRef<string | undefined>(undefined);
  const shown = asked ?? ready.find((c) => c.key === picked[zone]) ?? ready.find((c) => c.key === kept.current) ?? ready[0];
  kept.current = shown?.key;
  const askOpen = asks.find((x) => x.id === picked['social-ask'])?.id ?? asks[0]?.id;
  // nothing came of it, or the review sent a post of it back: the topic stands with the reason of each platform
  const tried = of && (nothing && last || sentBack) ? of : undefined;
  /** Again what failed, and only that: its platforms, with what the person had asked for. */
  const again = (r: Run) => {
    // what is ready is not written once more, nor what the plan left out
    const each = Object.entries(r.channels).filter(([, c]) => !c.result || c.result === 'failed').map(([id]) => id);
    const channels = each.length ? each : r.asked?.channels ?? [];     // it ended before any platform's turn
    const post = channels.length === 1 ? bot.posts.find((p) => p.topic_id === r.topic_id && p.channel === channels[0] && p.state === 'ready') : undefined;
    const kept = post && editOf(`${BOT}/remark/${post.id}`)?.text;
    const said = (kept && (JSON.parse(kept) as string).trim()) || (channels.length === 1 && r.asked?.remark) || undefined;
    void make({ ...(r.topic_id && { topic_id: r.topic_id }), ...(channels.length > 0 && { channels }), ...(said && { remark: said }) });
  };
  const off = putOff(bot);
  const rest: RestGroup[] = [{ key: 'later', icon: 'event', label: t('ui.Social.putOff'), count: off.length, body: () => off.map((c) => (
    <div key={c.key} className="lk-row" data-testid="social-later">
      <span className="lk-say"><b className="font-semibold">{c.title}</b><small>{t('ui.Social.until', { day: dayText(`${c.topic?.not_before}T12:00:00`, t, i18n.language) })}</small></span>
      <Act small icon="undo" disabled={!!busy} onClick={() => { void run('back', () => social.topic(c.topic!.id, { not_before: null })); }} data-testid="social-today-after-all">{t('ui.Social.todayAfterAll')}</Act>
    </div>)) }];
  const next = turnText(turn, at, t, i18n.language);
  const out = bot.posts.filter((p) => p.state === 'published').length;
  const sub = made ? `${t('ui.Social.writtenAt', { day: dayText(made.made_at, t, i18n.language), time: clockTime(made.made_at) })} · ${next}`
    // a day with nothing says on its card when it goes on
    : nothing || now ? t(out ? 'ui.Social.head_published' : 'ui.Social.nonePublished', { count: out }) : next;
  return (
    <>
      <Head view="today" title={title} sub={sub} />
      <ByHandNow />
      {trouble && <StopLine testid="social-trouble" action={trouble.result === 'failed' && !busy ? t('ui.Bots.tryAgain') : undefined} onAction={() => again(trouble)}>{endedText(trouble, t)} {whyText(trouble.reason, t)}</StopLine>}
      <WindowSays />
      <div className="so-list">
        {asks.map((x, i) => <QuestionCard key={x.id} topic={x} first={!i} open={askOpen === x.id} onToggle={() => hold('social-ask', x.id)} />)}
        {ready.map((c, i) => <TopicCard key={c.key} card={c} first={!i && !asks.length} open={c === shown} onToggle={() => hold(zone, c.key)} />)}
        {apart && <RunCard run={apart} first={!ready.length && !asks.length} />}
      </div>
      {nothing && <Nothing last={last} quiet={asks.length > 0} sentBack={sentBack} again={again} />}
      {tried && <div className="mt-3"><TopicCard card={{ key: tried.id, topic: tried, title: tried.title, line: tried.line, rows: triedRows }} first={false} open /></div>}
      <ToComments />
      {done.length > 0 && <Done cards={done} />}
      <Rest zone="social-rest" groups={rest} />
    </>
  );

}

/** A day with nothing: why, when it goes on and with what. `quiet`: a question is asked over it. `sentBack`: what
 *  was written stands under it, with why. */
function Nothing({ last, quiet, sentBack, again }: { last: Run | null; quiet: boolean; sentBack: boolean; again: (r: Run) => void }) {
  const { t, i18n } = useTranslation();
  const { bot, busy, show } = useSocial();
  const make = useMake();
  const turn = nextTurn(bot);
  const topic = nextTopic(bot);
  const failed = last?.result === 'failed';
  const on = onChannels(bot);
  const why = last && !sentBack && whyText(last.reason, t);
  const what = topic ? { topic_id: topic.id, channels: on.filter((c) => openFor(topic, c.id)).map((c) => c.id) } : {};
  return (
    <article className={quiet ? 'lk-card so-plain pb-nothing mt-3' : 'lk-focus pb-nothing'} data-hue={failed ? 'error' : 4} data-testid="social-nothing" data-why={last?.reason?.code}>
      <Mark icon={failed ? 'error' : 'edit_note'} hue={4} />
      <div>
        <h3 className="bt-ask">{sentBack ? t('ui.Social.ended_sent_back') : last ? endedText(last, t) : t(turn.is === 'today' ? 'ui.Social.early' : 'ui.Social.noneToday')}</h3>
        {why && <p className="pb-claim" data-testid="social-reason">{why}</p>}
        <p className="pb-claim" data-testid="social-next-up">{turnText(turn, bot.settings?.at ?? '', t, i18n.language)}{topic && <> {t('ui.Social.nextTopic')} <b>{topic.title}</b></>}</p>
      </div>
      <div className="lk-acts">
        <Act main={!quiet && on.length > 0} icon={failed ? 'refresh' : 'edit_note'} disabled={!!busy || !bot.here || !on.length} onClick={() => { if (failed) again(last); else void make(what); }} data-testid="social-make">{t(failed ? 'ui.Bots.tryAgain' : 'ui.Social.writeNow')}</Act>
        {bot.topics.some((x) => !x.out) && <Act icon="lightbulb" onClick={() => show('topics')} data-testid="social-pick-topic">{t('ui.Social.pickTopic')}</Act>}
      </div>
    </article>
  );
}

function Done({ cards: all }: { cards: Card[] }) {
  const { t, i18n } = useTranslation();
  const { name, openPost } = useSocial();
  return (
    <section className="bt-part" data-testid="social-done">
      <Section title={t('ui.Social.outToday')} icon="task_alt" hue="good" />
      <div className="lk-card"><div className="lk-rows">
        {all.flatMap((c) => c.rows.filter((r) => r.is === 'published').map((r) => (
          <div key={`${c.key}/${r.channel.id}`} className="lk-row" data-testid="social-done-row">
            <Icon n="check_circle" />
            <span className="lk-say"><b className="font-semibold">{c.title}</b><small>{name(r.channel.id)} · {rowText(r, t, i18n.language)}</small></span>
            {r.post && <Act small icon="bar_chart" onClick={() => openPost(r.post!)}>{t('ui.Social.itsNumbers')}</Act>}
          </div>
        )))}
      </div></div>
    </section>
  );
}

/** The day's work: its steps, and each platform by itself once they are written. */
function RunCard({ run, first }: { run: Run; first: boolean }) {
  const { t } = useTranslation();
  const { bot, name } = useSocial();
  const topic = bot.topics.find((x) => x.id === run.topic_id);
  const at = STEPS.indexOf(run.step as typeof STEPS[number]);
  const each = Object.entries(run.channels);
  return (
    <article className={first ? 'lk-focus' : 'lk-card so-plain'} data-hue={4} data-testid="social-run">
      <h3 className="bt-ask">{topic ? t('ui.Social.writingTopic', { title: topic.title }) : t('ui.Social.writingNow')}</h3>
      <Steps steps={STEPS.map((id, i) => ({ id, label: t(`ui.Social.step_${id}`), state: at < 0 || i < at ? 'done' : i === at ? 'now' : 'todo' }))} />
      {each.length > 0 && (
        <ul className="so-run" data-testid="social-run-platforms">
          {each.map(([id, c]) => (
            <li key={id} data-testid={`social-run-${id}`} data-step={c.step}><b>{name(id)}</b>
              {c.step === 'done' ? <Tag hue={c.result === 'ready' ? 'good' : undefined} icon={c.result === 'ready' ? 'check' : 'block'}>{t(`ui.Social.result_${c.result ?? 'failed'}`)}</Tag> : <Tag hue="run" icon="edit_note">{doingText(c.step, t)}</Tag>}
              {c.reason && <span>{whyText(c.reason, t)}</span>}</li>
          ))}
        </ul>
      )}
      {run.installing && <p className="bt-note" data-testid="social-installing">{t('ui.Social.installing')}</p>}
      <p className="bt-note">{t('ui.Social.since', { time: clockTime(run.started_at) })}</p>
    </article>
  );
}
