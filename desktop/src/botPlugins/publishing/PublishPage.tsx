/**
 * PublishPage: a publishing Bot (docs/design/2026-12-29-publishing-bot.md), for someone who
 * publishes one post a day. It answers: is there one worth publishing today, what is still mine
 * to do in the window, how did the last ones do, what is written next. One coloured card stands
 * for the state it is in (./model mainOf); then the last 30 days in numbers, comments, what was
 * learned, topics and the published notes, each once there is something; what is not for now last.
 *
 * The person publishes: the page fills the platform's window and never says "published" by
 * itself. Nothing here counts on the Bots key.
 *
 * @exports PublishPage
 */
import './publish.css';
import { useEffect, useMemo, useState } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { clockTime } from '../../components/inbox/parts';
import { Act, Open, Section } from '../../components/look';
import { pictureUrl, socialService, type NoteRow, type SocialRun, type Topic } from './social';
import { LineRow, Mark, OpenLink, PageHead, Quote, Rest, StopLine, useBots, type RestGroup } from '../../components/bots/kit';
import { ELSEWHERE, PublishContext, useDo, useMake, usePublish, type PublishApi } from './api';
import { Comments } from './Comments';
import { Learned } from './Learned';
import { isRunning, mainOf, needsWatching, nextWhen, openComments, openTopics, today, type Main } from './model';
import { NoteCard } from './NoteCard';
import { NotePage } from './NotePage';
import { Published, Totals } from './Published';
import { Topics, toTopics } from './Topics';
import { askText, WindowCard, WritingCard } from './WindowCard';
import { dayText, lineName, problemText, reasonText, windowErrorText } from './words';
import { noteQuery, pageQuery } from './queries';
import { nameOf } from './row';

const WATCH_MS = 3000;
/** The timer, a chat or the model coming back can start something while the page stands open. */
const LOOK_MS = 60_000;
const CHROME = 'https://www.google.com/chrome/';

export function PublishPage({ id: platform }: { id: string }) {
  const { t } = useTranslation();
  const { picked, pick, hold, gone } = useBots();
  const q = useQuery({ ...pageQuery(platform), refetchInterval: (x) => (needsWatching(x.state.data) ? WATCH_MS : LOOK_MS) });
  const { run, busy } = useDo();
  // what was just put away is in no list and on no card
  const page = useMemo(() => q.data && { ...q.data, notes: q.data.notes.filter((n) => !gone.has(n.id)) }, [q.data, gone]);
  const api = useMemo<PublishApi | null>(() => (page ? { platform, name: nameOf(platform, t), page, run, busy: busy ?? (page.here ? null : ELSEWHERE), openNote: (id) => pick('published', id) } : null),
    [platform, t, page, run, busy, pick]);
  if (!page || !api) {
    return q.isError ? <OverlayError testid="publish-load-error" message={t('ui.Publish.loadError')} onRetry={() => { void q.refetch(); }} /> : <OverlayLoading />;
  }
  const one = page.notes.find((n) => n.id === picked.published && n.state === 'published');
  return (
    <PublishContext.Provider value={api}>
      {one ? <NotePage key={one.id} note={one} onBack={() => { hold('published', null); pick('row', `row-${one.id}`); }} /> : <Overview />}
    </PublishContext.Provider>
  );
}

function Overview() {
  const { t } = useTranslation();
  const { platform, page, run, busy } = usePublish();
  const { picked, hold } = useBots();
  const main = mainOf(page, picked.ready);
  // the post being read stays, whatever is finished meanwhile, until the page is left
  const read = main.kind === 'note' ? main.note.id : null;
  useEffect(() => { if (read) hold('ready', read); }, [read, hold]);
  useEffect(() => () => hold('ready', null), [hold]);
  const make = useMake();
  const { title, sub } = useHead(main);
  const e = page.window?.error;
  // a page of numbers nobody understands is said where the numbers are; that a window went away
  // only while its note still waits, or when it held none
  const went = e?.code === 'closed_early' || e?.code === 'crashed';
  const alone = went && !page.window?.note_id;
  const said = e && e.code !== 'page_changed' && (!went || alone || page.notes.some((x) => x.id === page.window?.note_id && x.state === 'ready')) ? e : null;
  const opening = page.window?.open && page.window.busy && (page.window.for === 'read' || page.window.for === 'home') ? page.window.for : null;
  const signIn = page.window?.open && page.window.for !== 'upload' && page.window.steps.some((s) => s.id === 'sign_in' && s.state === 'now');
  // what today's review sent back stands right under the reason there is no post
  const sentBack = main.kind === 'nothing' ? page.notes.filter((x) => x.state === 'rejected' && main.run?.note_ids.includes(x.id)) : [];
  // beside another card a run of today that gave no note is said too: always when it broke or
  // waits, else when the person had asked for it
  const last = main.kind === 'nothing' || !today(page.run?.started_at) ? null : page.run;
  const failed = last && (last.result === 'waiting' || last.result === 'failed' || (last.by === 'person' && (last.result === 'nothing' || last.result === 'rejected'))) ? last : null;
  return (
    <>
      <PageHead title={title} sub={sub} />
      {!page.here && <StopLine testid="publish-not-here">{t('ui.Publish.window_not_here')}</StopLine>}
      {!!page.set_aside?.length && <StopLine testid="publish-set-aside">{t('ui.Publish.setAside', { count: page.set_aside.length, names: page.set_aside.join(t('ui.Bots.listSep')) })}</StopLine>}
      {said && said.code !== 'not_here' && (
        <div className="bt-stop" data-tone={said.code === 'closed_early' ? 'warning' : 'error'} role="status" data-testid="publish-window-error" data-code={said.code}>
          <span>{alone ? t(`ui.Publish.window_gone_${page.window?.for === 'read' ? 'read' : 'home'}`) : windowErrorText(said, t)}</span>{said.code === 'no_chrome' && <OpenLink small url={CHROME} label={t('ui.Publish.getChrome')} testid="publish-get-chrome" />}
        </div>
      )}
      {signIn && <StopLine testid="publish-sign-in" action={t('ui.Publish.toFront')} onAction={() => { void run('front', () => socialService.window(platform, 'front')); }}>{t('ui.Publish.signInWaits')}</StopLine>}
      {opening && !signIn && <p className="bt-note" role="status" data-testid="publish-window-busy">{t(`ui.Publish.window_busy_${opening}`)}</p>}
      {failed && <StopLine testid="publish-run-failed" action={failed.result === 'failed' && !busy ? t('ui.Bots.tryAgain') : undefined} onAction={() => make(failed.topic_id ?? undefined)}>
        {failed.result === 'waiting' ? t('ui.Publish.nothing_waiting') : reasonText(failed.reason, t)}</StopLine>}
      {main.kind === 'note' && isRunning(page.run) && <StopLine testid="publish-also-writing">{t('ui.Publish.alsoWriting')}</StopLine>}
      <MainCard main={main} />
      {sentBack.length > 0 && <SentBack notes={sentBack} />}
      <Totals />
      <Comments />
      <Learned />
      <Topics />
      <Published />
      <NotNow shown={['note' in main ? main.note.id : '', ...sentBack.map((x) => x.id)]} />
      {busy && page.here && <span className="sr-only" role="status">{t('ui.Publish.working')}</span>}
    </>
  );
}

/** The page's title and the line under it: what there is, or is to be done, now. */
function useHead(main: Main): { title: string; sub: string } {
  const { t, i18n } = useTranslation();
  const { name, page } = usePublish();
  const { gone } = useBots();
  const { totals, settings } = page;
  const at = settings?.at ?? '';
  const lately = totals.notes ? t('ui.Publish.total_notes', { count: totals.notes, days: totals.days }) : t('ui.Publish.noneYet');
  switch (main.kind) {
    case 'window': return { title: askText(page.window?.steps ?? [], name, t), sub: page.window?.open ? t('ui.Publish.windowStays', { name }) : lately };
    case 'note': {
      const ready = t('ui.Publish.head_ready', { count: page.notes.filter((x) => x.state === 'ready').length });
      const comments = openComments(page.comments, gone).length;
      if (comments) return { title: `${ready}${t('ui.Bots.comma')}${t('ui.Publish.head_comments', { count: comments })}`, sub: lately };
      const { made_at: made, score } = main.note;
      return { title: ready, sub: [t('ui.Publish.madeAt', { day: dayText(made, t, i18n.language), time: clockTime(made) }), score != null && t('ui.Publish.score', { n: score })].filter(Boolean).join(' · ') };
    }
    case 'published': return { title: t('ui.Publish.head_published'), sub: settings?.enabled ? t(`ui.Publish.nextOne_${nextWhen(page)}`, { at }) : t('ui.Publish.timerOff') };
    case 'nothing': {
      // before its hour a day is not a day without a post
      if (!main.run && settings?.enabled && nextWhen(page) === 'today') return { title: t('ui.Publish.head_early', { at }), sub: lately };
      return { title: t('ui.Publish.head_nothing'), sub: main.run?.result === 'rejected' ? t('ui.Publish.sentBackAt', { time: clockTime(main.run.ended_at) }) : lately };
    }
    default: return { title: t('ui.Publish.head_writing'), sub: lately };
  }
}

function MainCard({ main }: { main: Main }) {
  switch (main.kind) {
    case 'window': return <WindowCard note={main.note} />;
    case 'note': return <NoteCard key={main.note.id} note={main.note} />;
    case 'writing': return <WritingCard run={main.run} />;
    case 'published': return <JustPublished note={main.note} />;
    default: return <NothingToday last={main.run} />;
  }
}

/** What is written next, and when: said under a day that is done or has nothing. */
function NextUp() {
  const { t } = useTranslation();
  const { page } = usePublish();
  const topic = openTopics(page.topics)[0];
  const at = page.settings?.at ?? '';
  if (!page.settings?.enabled) return <p className="bt-note" data-testid="publish-next-up">{t('ui.Publish.timerOff')}</p>;
  return <p className="pb-claim" data-testid="publish-next-up">{t(`ui.Publish.up_${nextWhen(page)}`, { at })}{topic && <b> {topic.title}</b>}</p>;
}

function JustPublished({ note }: { note: NoteRow }) {
  const { t } = useTranslation();
  const { platform, page, run, busy, openNote } = usePublish();
  return (
    <article className="lk-focus pb-window" data-hue="good" data-testid="publish-just-published" data-item-id={note.id}>
      <img className="pb-cover" src={pictureUrl(platform, note, 1)} alt="" />
      <div className="min-w-0">
        <h3 className="bt-ask">{note.title}</h3>
        <p className="bt-note">{t(note.published_by === 'seen' ? 'ui.Publish.seenPublished' : 'ui.Publish.saidPublished', { time: clockTime(note.published_at) })}</p>
        <p className="bt-note">{t('ui.Publish.numbersLater')}</p>
        <NextUp />
        <div className="lk-acts mt-4">
          <Act icon="open_in_browser" disabled={!!busy || !page.here} onClick={() => { void run('open', () => socialService.window(platform, 'open')); }} data-testid="publish-open-home">{t('ui.Publish.openHome')}</Act>
          <Act icon="bar_chart" onClick={() => openNote(note.id)}>{t('ui.Publish.itsNumbers')}</Act>
          {!note.last_read && <Act icon="undo" disabled={!!busy} onClick={() => { void run('back', () => socialService.setState(platform, note.id, 'ready', note.state)); }} data-testid="publish-take-back">{t('ui.Publish.takeBack')}</Act>}
        </div>
      </div>
    </article>
  );
}

/** A day without a post, and why: a note that did not pass, nothing to write from, a run that
 *  broke, or its hour has not come. */
function NothingToday({ last }: { last: SocialRun | null }) {
  const { t } = useTranslation();
  const { page, busy } = usePublish();
  const make = useMake();
  const rejected = last?.result === 'rejected' ? page.notes.find((n) => last.note_ids.includes(n.id) && n.state === 'rejected') : undefined;
  const failed = last?.result === 'failed';
  const topics = openTopics(page.topics).length > 0;
  const { at = '', enabled } = page.settings ?? {};
  return (
    <article className="lk-focus pb-nothing" data-hue={failed ? 'error' : 4} data-testid="publish-nothing" data-why={last?.reason?.code}>
      <Mark icon={failed ? 'error' : rejected ? 'rate_review' : 'edit_note'} hue={4} />
      <div>
      <h3 className="bt-ask">{t(`ui.Publish.nothing_${last?.result ?? 'none'}`, { defaultValue: t('ui.Publish.nothing_none') })}</h3>
      {last?.reason && last.result !== 'rejected' && <p className="pb-claim" data-testid="publish-reason">{reasonText(last.reason, t)}</p>}
      <p className="pb-claim" data-testid="publish-next-up">{enabled ? t(`ui.Publish.again_${nextWhen(page)}`, { at }) : t('ui.Publish.timerOff')}{topics && t('ui.Publish.orPick')}</p>
      </div>
      <div className="lk-acts">
        {topics && <Act main={!failed} icon="lightbulb" onClick={toTopics} data-testid="publish-pick-topic">{t('ui.Publish.pickTopic')}</Act>}
        <Act main={failed || !topics} icon={failed || rejected ? 'refresh' : 'edit_note'} disabled={!!busy || !page.here} data-testid="publish-make"
          onClick={() => make((failed ? last?.topic_id : rejected?.topic_id) ?? undefined)}>
          {t(failed ? 'ui.Bots.tryAgain' : rejected ? 'ui.Publish.writeAgain' : 'ui.Publish.writeOne')}</Act>
      </div>
    </article>
  );
}

/** What the review sent back today, each with its score and why. */
function SentBack({ notes }: { notes: NoteRow[] }) {
  const { t } = useTranslation();
  const { picked, hold } = useBots();
  const { page, busy } = usePublish();
  const back = useBack();
  const [read, setRead] = useState<string | null>(null);
  return (
    <section className="bt-part" data-testid="publish-sent-back">
      <Section title={t('ui.Publish.restRejected')} icon="undo" hue={4} count={notes.length} />
      <div className="lk-card"><div className="lk-rows">
        {notes.map((n) => (
          <Open key={n.id} open={picked['sent-back'] === n.id} onToggle={() => hold('sent-back', picked['sent-back'] === n.id ? null : n.id)} data-item-id={n.id} data-testid="publish-sent-back-note"
            row={<span className="lk-say"><b className="font-semibold">{n.title}</b><small>{[n.score != null && t('ui.Publish.points', { n: n.score }), whyBack(n, t)].filter(Boolean).join(' · ')}</small></span>}>
            {read === n.id && <Read note={n} said />}
            <div className="bt-acts">
              <Act small icon="visibility" aria-expanded={read === n.id} onClick={() => setRead(read === n.id ? null : n.id)} data-testid="publish-read-it">{t('ui.Publish.lookAtIt')}</Act>
              <Act small icon="publish" disabled={!!busy || !page.here} onClick={() => back(n)} data-testid="publish-still">{t('ui.Publish.stillPublish')}</Act>
            </div>
          </Open>
        ))}
      </div></div>
    </section>
  );
}
/** A post taken back is the one shown then: what is said of it is so. */
function useBack(): (n: NoteRow) => void {
  const { t } = useTranslation();
  const { platform, run } = usePublish();
  const { pick } = useBots();
  return (n) => { void run('ready', () => socialService.setState(platform, n.id, 'ready', n.state), t('ui.Publish.backReady')).then((ok) => { if (ok) pick('ready', n.id); }); };
}
const whyBack = (n: NoteRow, t: TFunction) => n.review.reason || n.problems.map((p) => problemText(p, t)).join(t('ui.Publish.semicolon'));

/** What is not for now: the other finished notes, the ones that did not pass, what was put away. */
function NotNow({ shown }: { shown: string[] }) {
  const { t, i18n } = useTranslation();
  const { platform, page, run, busy } = usePublish();
  const { pick, gone } = useBots();
  const of = (state: NoteRow['state']) => page.notes.filter((n) => n.state === state && !shown.includes(n.id)).sort((a, b) => Date.parse(b.made_at) - Date.parse(a.made_at));
  const back = useBack();
  const make = useMake();
  const list = (rows: NoteRow[], acts: (n: NoteRow) => React.ReactNode) => () => rows.map((n) => (
    <LineRow key={n.id} zone="publish-low" id={n.id} who={lineName(page, n.line)} what={n.title} when={dayText(n.made_at, t, i18n.language)}>
      <Read note={n} /><div className="bt-acts">{acts(n)}</div>
    </LineRow>
  ));
  const topics = page.topics.filter((x: Topic) => x.state === 'dropped' && !gone.has(x.id));
  const ready = of('ready');
  const groups: RestGroup[] = [
    { key: 'ready', icon: 'inventory_2', label: t('ui.Publish.restReady'), count: ready.length,
      body: list(ready, (n) => <Act small main icon="visibility" onClick={() => pick('ready', n.id)} data-testid="publish-look">{t('ui.Publish.lookAtIt')}</Act>) },
    { key: 'rejected', icon: 'undo', label: t('ui.Publish.restRejected'), count: of('rejected').length,
      body: list(of('rejected'), (n) => (
        <>
          <Act small icon="publish" disabled={!!busy || !page.here} onClick={() => back(n)} data-testid="publish-still">{t('ui.Publish.stillPublish')}</Act>
          {n.topic_id && <Act small icon="edit_note" disabled={!!busy || !page.here || isRunning(page.run)} data-testid="publish-again"
            onClick={() => make(n.topic_id ?? undefined)}>{t('ui.Publish.writeAgain')}</Act>}
        </>
      )) },
    { key: 'dropped', icon: 'block', label: t('ui.Publish.restDropped'), count: of('dropped').length,
      body: list(of('dropped'), (n) => <Act small icon="undo" disabled={!!busy} onClick={() => back(n)} data-testid="publish-bring-back">{t('ui.Publish.bringBack')}</Act>) },
    { key: 'topics', icon: 'lightbulb', label: t('ui.Publish.restTopics'), count: topics.length, body: () => topics.map((x) => (
      <LineRow key={x.id} zone="publish-low" id={x.id} who={lineName(page, x.line)} what={x.title}>
        <p className="pb-claim">{x.question ?? x.claim}</p>
        {x.reason && <p className="bt-note" data-testid="publish-topic-why">{reasonText(x.reason, t)}</p>}
        <div className="bt-acts"><Act small icon="undo" disabled={!!busy} onClick={() => { void run('topic-back', () => socialService.topic(platform, x.id, { state: 'open' })); }} data-testid="publish-topic-back">{t('ui.Publish.bringBack')}</Act></div>
      </LineRow>
    )) },
  ];
  return <Rest zone="publish-rest" groups={groups} />;
}

/** A note read in a list: why it is there, and its text. */
function Read({ note, said }: { note: NoteRow; /** why stands over it already */ said?: boolean }) {
  const { t } = useTranslation();
  const { platform } = usePublish();
  const q = useQuery(noteQuery(platform, note.id));
  return (
    <>
      {!said && note.review.reason && <p className="pb-claim">{note.review.reason}</p>}
      {!said && note.problems.length > 0 && <ul className="pb-problems">{note.problems.map((p, i) => <li key={i}>{problemText(p, t)}</li>)}</ul>}
      {q.data ? <Quote small text={q.data.body} /> : q.isError ? <OverlayError compact message={t('ui.Publish.noteUnread')} onRetry={() => { void q.refetch(); }} /> : <OverlayLoading />}
    </>
  );
}

