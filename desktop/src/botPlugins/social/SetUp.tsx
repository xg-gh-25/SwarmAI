/**
 * SetUp: the Social Bot from nothing, in two steps: what all platforms share (what to write about,
 * from which folders, what holds, when), then the first platform. Others are turned on in the
 * settings. What is typed is kept while the page looks elsewhere.
 *
 * @exports SetUp, SocialCard
 */
import './social.css';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { Mark, PageHead } from '../../components/bots/kit';
import { Act, Icon, Section, Setting, Switch, Tag } from '../../components/look';
import { useDo, useHeld } from './edit';
import { Banned, Box, HourBox, Language, Lines, Live, Sources, type Refused } from './fields';
import { fieldOf, nameOf, refusal, named } from './words';
import { Days, emptyChannel, emptyShared, WayNote } from './forms';
import { BOT, botQuery } from './queries';
import { MARK } from './row';
import { social, type Channel, type ChannelSettings, type Shared } from './routes';

interface Filled { step: 1 | 2; shared: Shared; first: string; own: Record<string, ChannelSettings> }

/** The page of a Bot nobody set up yet. */
export function SetUp() {
  const { t } = useTranslation();
  const q = useQuery(botQuery());
  return (
    <div data-testid="social-set-up">
      <PageHead title={t('ui.Social.setUpTitle')} sub={t('ui.Social.what')} />
      {q.data && (q.data.here ? <Form channels={q.data.channels} /> : <p className="pb-claim">{t('ui.Social.refused_not_here')}</p>)}
    </div>
  );
}

/** Its card where a Bot is added. `onAdded` opens it. */
export function SocialCard({ onAdded }: { onAdded: (id: string) => void }) {
  const { t } = useTranslation();
  const q = useQuery(botQuery());
  const [open, setOpen] = useState(false);
  // the backend may not have it (an older one): then there is nothing to offer
  if (!q.data) return null;
  const { set_up, moved, here, channels } = q.data;
  const there = set_up || !!moved;
  return (
    <section className="mt-9 pb-settings" data-testid="social-add">
      <div className="lk-card pb-add">
        <Mark icon={MARK.icon} hue={MARK.hue} />
        <div className="min-w-0 flex-1"><h3 className="text-heading font-semibold">{t('ui.Social.name')}</h3><p className="text-body text-[var(--color-text-secondary)]">{t('ui.Social.what')}</p></div>
        {there ? <>{set_up && <Tag icon="check" hue="good">{t('ui.BotDrafts.added')}</Tag>}<Act small icon="arrow_forward" onClick={() => onAdded(BOT)}>{t('ui.Bots.goTo', { name: t('ui.Social.name') })}</Act></>
          : !here ? <span className="bt-note">{t('ui.Social.refused_not_here')}</span> : !open && <Act small main icon="add" onClick={() => setOpen(true)} data-testid="social-add-open">{t('ui.Social.setUp')}</Act>}
      </div>
      {open && !there && <Form channels={channels} onDone={() => onAdded(BOT)} />}
    </section>
  );
}

function Form({ channels, onDone }: { channels: Channel[]; onDone?: () => void }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { run, busy } = useDo();
  const [held, hold, now] = useHeld<Filled>(`${BOT}/setup`);
  const [refused, setRefused] = useState<Refused>({});
  const form: Filled = held ?? { step: 1, shared: emptyShared(lang), first: channels.length === 1 ? channels[0].id : '', own: {} };
  const put = (change: Partial<Filled>) => hold({ ...(now() ?? form), ...change });
  const set = (change: Partial<Shared>) => { const f = now() ?? form; put({ shared: { ...f.shared, ...change } }); };
  const ownOf = (f: Filled, id: string) => f.own[id] ?? emptyChannel(lang, channels.find((x) => x.id === id));
  const setOwn = (change: Partial<ChannelSettings>) => { const f = now() ?? form; put({ own: { ...f.own, [f.first]: { ...ownOf(f, f.first), ...change } } }); };
  const s = form.shared;
  const c = channels.find((x) => x.id === form.first);
  const own = ownOf(form, form.first);
  const missing = [!s.lines.some((l) => l.name) && t('ui.Social.needLine'), !s.sources.length && t('ui.Social.needFolder')].filter(Boolean).join(t('ui.Bots.comma'));
  const submit = async () => {
    const f = now() ?? form;
    setRefused({});
    let no: Refused | null = null;
    const ok = await run('setup', async () => {
      try { await social.setUp({ ...f.shared, lines: f.shared.lines.filter((l) => l.name) }, { [f.first]: ownOf(f, f.first) }); } catch (e) { no = { [fieldOf(e)]: refusal(e, t) }; throw e; }
    });
    if (ok) { hold(null); onDone?.(); return; }
    if (!no) return;
    setRefused(no);
    // it is said where it was typed
    if (Object.keys(no).some((k) => k in f.shared && k !== 'language')) put({ step: 1 });
  };
  const said = (field: string) => refused[field] && <p className="bt-note" data-tone="error" role="alert" data-testid="social-refused">{refused[field]}</p>;
  const elsewhere = Object.entries(refused).find(([k]) => !(k in s) && !(k in own));
  // the other step begins at its top, for the eye and the keyboard
  const top = useRef<HTMLOListElement>(null);
  const shown = useRef(form.step);
  useEffect(() => {
    if (shown.current === form.step) return;
    shown.current = form.step;
    top.current?.scrollIntoView?.({ block: 'start' });
    top.current?.focus({ preventScroll: true });
  }, [form.step]);
  return (
    <div className="pb-settings so-setup" data-testid="social-set-up-form" data-step={form.step}>
      <ol ref={top} tabIndex={-1} className="so-two outline-none" aria-label={t('ui.Social.twoSteps')}>
        {([1, 2] as const).map((n) => <li key={n} aria-current={form.step === n ? 'step' : undefined}><i>{form.step > n ? <Icon n="check" size="xs" /> : n}</i>{t(`ui.Social.setUp_${n}`)}</li>)}
      </ol>
      <fieldset className="min-w-0" disabled={busy === 'setup'}>
        <Live value>
          {form.step === 1 ? (
            <>
              <div className="lk-card lk-settings">
                <Setting name={t('ui.Social.lines')} note={t('ui.Social.linesNote')} below={<><Lines of={s.lines} onChange={(lines) => set({ lines })} />{said('lines')}</>} />
                <Setting name={t('ui.Social.folders')} note={t('ui.Social.foldersNote')} below={<><Sources of={s.sources} onChange={(sources) => set({ sources })} />{said('sources')}</>} />
                <Setting name={t('ui.Social.useSignals')}><Switch on={s.use_signals} aria-label={t('ui.Social.useSignals')} onClick={() => set({ use_signals: !s.use_signals })} data-testid="social-set-use_signals" /></Setting>
                <Setting name={t('ui.Social.stance')} note={t('ui.Social.mayBeEmpty')} below={<><Box long value={s.stance} label={t('ui.Social.stance')} placeholder={t('ui.Social.stanceHint')} testid="social-set-stance" onDone={(stance) => set({ stance })} />{said('stance')}</>} />
                <Setting name={t('ui.Social.banned')} note={t('ui.Social.mayBeEmpty')} below={<><Banned of={s.banned} onChange={(banned) => set({ banned })} />{said('banned')}</>} />
                <Setting name={t('ui.Social.at')} note={t('ui.Social.atNote')} below={said('at')}><HourBox of={s.at} onChange={(at) => set({ at })} /></Setting>
              </div>
              <div className="lk-acts mt-4"><Act main icon="arrow_forward" disabled={!!missing} onClick={() => put({ step: 2 })} data-testid="social-set-up-next">{t('ui.Social.setUpNext')}</Act>{missing && <span className="so-beside" data-testid="social-missing">{missing}</span>}</div>
            </>
          ) : (
            <>
              <div className="so-pick" role="radiogroup" aria-label={t('ui.Social.firstPlatform')}>
                {channels.map((x) => <button key={x.id} type="button" role="radio" aria-checked={x.id === form.first} className="lk-card text-left" onClick={() => put({ first: x.id })} data-testid={`social-first-${x.id}`}><b>{nameOf(x, lang)}</b><small>{t(`ui.Social.makes_${x.kinds[0]}`)}</small></button>)}
              </div>
              {c && <><Section title={named(t, 'ui.Social.onIt', { name: nameOf(c, lang) })} icon="tune" hue={4} />
              <div className="lk-card lk-settings" key={form.first}>
                <Setting name={t('ui.Social.language')} below={said('language')}><Language of={own.language} onChange={(language) => setOwn({ language })} /></Setting>
                <Setting name={t('ui.Social.days')}><Days of={own.days} name={nameOf(c, lang)} onChange={(days) => setOwn({ days })} /></Setting>
                <Setting name={named(t, 'ui.Social.readerOn', { name: nameOf(c, lang) })} note={t('ui.Social.mayBeEmpty')} below={<><Box long value={own.reader} label={t('ui.Social.reader')} placeholder={t('ui.Social.readerHint')} testid="social-set-reader" onDone={(reader) => setOwn({ reader })} />{said('reader')}</>} />
                <Setting name={t('ui.Social.voice')} note={t('ui.Social.mayBeEmpty')} below={<><Box long value={own.voice} label={t('ui.Social.voice')} placeholder={t('ui.Social.voiceHint')} testid="social-set-voice" onDone={(voice) => setOwn({ voice })} />{said('voice')}</>} />
                <Setting name={t('ui.Social.account')} note={t('ui.Social.mayBeEmpty')} below={<><Box value={own.account} label={t('ui.Social.account')} placeholder={t('ui.Social.accountHint')} testid="social-set-account" onDone={(account) => setOwn({ account })} />{said('account')}</>} />
                <Setting name={t('ui.Social.howOut')} note={<WayNote channel={c} />} />
              </div></>}
              {elsewhere && <p className="bt-note" data-tone="error" role="alert" data-testid="social-refused">{elsewhere[1]}</p>}
              <div className="lk-acts mt-4">
                <Act main icon="check" disabled={!!busy || !c} onClick={() => { void submit(); }} data-testid="social-set-up-save">{t('ui.Social.setUpSave')}</Act>
                <Act icon="arrow_back" onClick={() => put({ step: 1 })} data-testid="social-set-up-back">{t('ui.Social.setUpBack')}</Act>
                {channels.length > 1 && <span className="so-beside">{t(c ? 'ui.Social.othersLater' : 'ui.Social.pickFirst')}</span>}
              </div>
            </>
          )}
        </Live>
      </fieldset>
    </div>
  );
}
