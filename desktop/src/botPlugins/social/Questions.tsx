/**
 * Questions: what only the person knows, asked where it is answered: a card a topic with at most
 * three questions, each with why it is asked. An answer is saved at once; once every question has
 * one, or the person says "write with this", Swarm writes. What is typed is kept until it is saved.
 *
 * @exports QuestionCard, Questions
 */
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useArrive, useBots } from '../../components/bots/kit';
import { Act, Icon } from '../../components/look';
import { useHeld } from './edit';
import { useSocial } from './api';
import { asking, dateOf, due, openFor } from './model';
import { BOT } from './queries';
import { social, type Topic } from './routes';
import { refusal } from './words';

/** The questions of a topic with their boxes. */
export function Questions({ topic: x, main }: { topic: Topic; main?: boolean }) {
  const { t } = useTranslation();
  const id = useId();
  const { bot, run, busy } = useSocial();
  const [typed, hold, now] = useHeld<Record<string, string>>(`${BOT}/answers/${x.id}`);
  const [problem, setProblem] = useState('');
  const open = asking(x);
  const said = Object.fromEntries(open.flatMap((q) => (typed?.[q.id]?.trim() ? [[q.id, typed[q.id].trim()]] : [])));
  const n = Object.keys(said).length;
  const all = n === open.length;
  // a platform that has its post today gets no second one: the topic then waits for its turn
  const today = due(bot, new Date()).some((c) => openFor(x, c.id));
  const had = x.questions.some((q) => q.answer);
  const send = async (write?: boolean) => {
    setProblem('');
    let no = '';
    const ok = await run('answer', async () => { try { await social.answers(x.id, said, write); } catch (e) { no = refusal(e, t); throw e; } },
      t(!all && !write ? 'ui.Social.answeredSome' : today ? 'ui.Social.answeredAll' : 'ui.Social.answeredLater'));
    if (!ok) { setProblem(no); return; }
    // what was typed while it was being saved stays
    const left = Object.fromEntries(Object.entries(now() ?? {}).filter(([k, v]) => v.trim() !== said[k]));
    hold(Object.keys(left).length ? left : null);
  };
  return (
    <form className="so-asks" onSubmit={(e) => { e.preventDefault(); if (n) void send(); }}>
      {x.questions.map((q) => (q.answer ? (
        <div key={q.id} className="so-ask" data-testid="social-answered"><b>{q.text}</b><p className="pb-claim">{q.answer}</p></div>
      ) : (
        <div key={q.id} className="so-ask" data-testid="social-question" data-item-id={q.id}>
          <label htmlFor={`${id}-${q.id}`}>{q.text}</label>
          {q.why && <small>{q.why}</small>}
          <textarea id={`${id}-${q.id}`} className="pb-input" rows={2} value={typed?.[q.id] ?? ''} placeholder={t('ui.Social.answerHint')} readOnly={busy === 'answer'}
            onChange={(e) => hold({ ...now(), [q.id]: e.target.value })} data-testid={`social-answer-${q.id}`} />
        </div>
      )))}
      <div className="lk-acts">
        <Act main={main} submit icon={all && today ? 'edit_note' : 'save'} disabled={!n || !!busy} data-testid="social-answer-save">{t(all && today ? 'ui.Social.answerWrite' : 'ui.Social.answerSave')}</Act>
        {!all && today && (n > 0 || had) && <Act icon="edit_note" disabled={!!busy} onClick={() => { void send(true); }} data-testid="social-answer-write">{t('ui.Social.writeWithThis')}</Act>}
        <span className="so-beside">{t(!all || !n ? 'ui.Social.answerNote' : today ? 'ui.Social.answerAllNote' : 'ui.Social.answerLaterNote')}</span>
      </div>
      {problem && <p className="bt-note" data-tone="error" role="alert" data-testid="social-answer-problem">{problem}</p>}
    </form>
  );
}

/** `first`: it stands open and is what the page begins with. */
export function QuestionCard({ topic: x, first, open, onToggle }: { topic: Topic; first: boolean; open: boolean; onToggle: () => void }) {
  const { t } = useTranslation();
  const { busy } = useSocial();
  const { putAway } = useBots();
  const head = useArrive<HTMLHeadingElement>(x.id);
  const n = asking(x).length;
  if (!open) {
    return (
      <button type="button" className="lk-card lk-row so-shut text-left" aria-expanded={false} onClick={onToggle} data-testid="social-asks-shut" data-item-id={x.id}>
        <span className="lk-mark" data-hue="soon"><Icon n="help" size="xs" /></span>
        <span className="lk-say"><b className="font-semibold">{x.title}</b><small>{t('ui.Social.asksOf', { count: n })}</small></span>
        <Icon n="expand_more" />
      </button>
    );
  }
  const tomorrow = new Date();
  tomorrow.setDate(tomorrow.getDate() + 1);
  const away = (said: string, change: Parameters<typeof social.topic>[1]) => putAway({ ids: [`ask-${x.id}`], bot: BOT, said, write: () => social.topic(x.id, change) });
  return (
    <article className={first ? 'lk-focus' : 'lk-card so-plain'} data-hue="soon" data-testid="social-asks" data-item-id={x.id}>
      <div className="so-head">
        <div className="min-w-0 flex-1">
          <p className="so-kicker"><Icon n="help" size="xs" />{t('ui.Social.needsYou')}</p>
          <h3 className="bt-ask" ref={head} tabIndex={-1}>{x.title}</h3>
          <p className="pb-claim">{x.claim}</p>
        </div>
        <div className="lk-acts">
          <Act small icon="event" disabled={!!busy} onClick={() => away(t('ui.Social.offTillTomorrow'), { not_before: dateOf(tomorrow) })} data-testid="social-ask-later">{t('ui.Social.notToday')}</Act>
          <Act small icon="close" disabled={!!busy} onClick={() => away(t('ui.Social.topicOut'), { out: true })} data-testid="social-ask-out">{t('ui.Social.notAtAll')}</Act>
        </div>
      </div>
      <Questions topic={x} main />
    </article>
  );
}
