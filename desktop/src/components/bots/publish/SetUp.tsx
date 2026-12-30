/**
 * SetUp: a publishing Bot on the "Add a Bot" page: what it does, then one form (what to write
 * about, for whom, from which folders, when), then one sign-in in a visible window. Nothing is
 * filled in for the person but the hour and the bar.
 *
 * @exports PublisherCards
 */
import './publish.css';
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../../layout/overlayQueries';
import { PUBLISH_PLATFORMS, socialService, type SocialSettings } from '../../../services/social';
import { Act, Section, Setting, Switch, Tag } from '../../look';
import { Mark } from '../kit';
import { markOf } from '../roster';
import { useDo, useHeld } from './api';
import { emptySettings, newLineId } from './model';
import { Banned, Bar, Box, HourBox, Language, Live, Sources, refusedOf, type Refused } from './fields';

/** `onAdded` opens the Bot. */
export function PublisherCards({ onAdded }: { onAdded: (id: string) => void }) {
  return <>{PUBLISH_PLATFORMS.map((p) => <PublisherCard key={p} platform={p} onAdded={() => onAdded(p)} />)}</>;
}

function PublisherCard({ platform, onAdded }: { platform: string; onAdded: () => void }) {
  const { t, i18n } = useTranslation();
  const q = useQuery(overlayQuery.socialPage(platform));
  const { run, busy } = useDo();
  const [form, setForm] = useHeld<SocialSettings>(`${platform}/setup`);
  const latest = useRef(form);
  latest.current = form;
  const [refused, setRefused] = useState<Refused>({});
  const [saved, setSaved] = useState(false);
  // closed, not thrown away: what was filled in is there again
  const [shut, setShut] = useState(false);
  const name = t(`ui.Bots.name_${platform}`);
  const [icon, hue] = markOf(platform, {});
  // the backend may not have it (an older one): then there is nothing to offer
  if (!q.data) return null;
  const missing = form && [!form.lines.some((l) => l.name) && 'ui.Publish.needLine', !form.sources.length && 'ui.Publish.needFolder'].filter((x): x is string => !!x);
  const submit = async () => {
    const form = latest.current;
    if (!form || missing?.length) return;
    setRefused({});
    let no: Refused | null = null;
    const ok = await run('setup', async () => {
      try { await socialService.setUp(platform, { ...form, lines: form.lines.filter((l) => l.name) }); } catch (e) { no = refusedOf(e, t); }
    });
    if (no) setRefused(no); else if (ok) { setSaved(true); setForm(null); }
  };
  const signIn = async () => { if (await run('open', () => socialService.window(platform, 'open'))) onAdded(); };
  const elsewhere = Object.entries(refused).find(([k]) => !form || !(k in form));
  return (
    <section className="mt-9 pb-settings" data-testid={`publish-add-${platform}`}>
      <div className="lk-card pb-add">
        <Mark icon={icon} hue={hue} />
        <div className="min-w-0 flex-1">
          <h3 className="text-heading font-semibold">{name}</h3>
          <p className="text-body text-[var(--color-text-secondary)]">{t('ui.Publish.addWhat', { name })}</p>
        </div>
        {saved ? null : q.data.set_up ? <><Tag icon="check" hue="good">{t('ui.BotDrafts.added')}</Tag><Act small icon="arrow_forward" onClick={onAdded}>{t('ui.Bots.goTo', { name })}</Act></>
          : !q.data.here ? <span className="bt-note">{t('ui.Publish.window_not_here')}</span>
            : (!form || shut) && <Act small main icon="add" onClick={() => { setShut(false); if (!form) setForm(emptySettings(i18n.language)); }} data-testid="publish-set-up">{t('ui.Publish.setUp')}</Act>}
      </div>
      {form && !shut && (
        <div data-testid="publish-set-up-form">
          {/* what is typed while it is being sent would not be in it */}
          <fieldset className="min-w-0" disabled={busy === 'setup'}><Form value={form} set={(change) => { if (latest.current) setForm(latest.current = { ...latest.current, ...change }); }} refused={refused} /></fieldset>
          {elsewhere && <p className="bt-note" data-tone="error" role="alert" data-testid="publish-refused">{elsewhere[1]}</p>}
          <div className="lk-acts mt-4">
            <Act main icon="check" disabled={!!busy || !!missing?.length} onClick={() => { void submit(); }} data-testid="publish-set-up-save">{t('ui.Publish.setUpSave')}</Act>
            <Act icon="close" onClick={() => setShut(true)} data-testid="publish-set-up-close">{t('ui.Publish.cancel')}</Act>
            {missing?.length ? <span className="bt-note mt-0" data-testid="publish-missing">{missing.map((k) => t(k)).join(t('ui.Bots.comma'))}</span> : null}
          </div>
        </div>
      )}
      {saved && (
        <article className="lk-focus mt-3" data-hue={hue} data-testid="publish-sign-in-once">
          <h3 className="bt-ask">{t('ui.Publish.signInOnce', { name })}</h3>
          <p className="pb-claim">{t('ui.Publish.signInOnceNote', { name })}</p>
          <div className="lk-acts mt-4">
            <Act main icon="open_in_browser" disabled={!!busy} onClick={() => { void signIn(); }} data-testid="publish-sign-in-open">{t('ui.Publish.signInOpen')}</Act>
            <Act icon="schedule" onClick={onAdded} data-testid="publish-sign-in-later">{t('ui.Publish.signInLater')}</Act>
          </div>
        </article>
      )}
    </section>
  );
}

/** The settings in one form, sent as a whole. */
function Form({ value: s, set, refused }: { value: SocialSettings; set: (change: Partial<SocialSettings>) => void; refused: Refused }) {
  const { t } = useTranslation();
  const said = (field: keyof SocialSettings) => refused[field] && <p className="bt-note" data-tone="error" role="alert" data-testid="publish-refused">{refused[field]}</p>;
  return (
    <Live value>
      <Section title={t('ui.Publish.setAbout')} icon="route" hue={4} />
      <div className="lk-card lk-settings">
        <Setting name={t('ui.Publish.lines')} note={t('ui.Publish.linesNote')} below={<><Lines of={s.lines} onChange={(lines) => set({ lines })} />{said('lines')}</>} />
        <Setting name={t('ui.Publish.reader')} below={<><Box long value={s.reader} label={t('ui.Publish.reader')} placeholder={t('ui.Publish.readerHint')} testid="publish-set-reader" onDone={(reader) => set({ reader })} />{said('reader')}</>} />
        <Setting name={t('ui.Publish.voice')} below={<><Box long value={s.voice} label={t('ui.Publish.voice')} placeholder={t('ui.Publish.voiceHint')} testid="publish-set-voice" onDone={(voice) => set({ voice })} />{said('voice')}</>} />
        <Setting name={t('ui.Publish.folders')} note={t('ui.Publish.foldersNote')} below={<><Sources of={s.sources} onChange={(sources) => set({ sources })} />{said('sources')}</>} />
        <Setting name={t('ui.Publish.useSignals')} below={said('use_signals')}>
          <Switch on={s.use_signals} aria-label={t('ui.Publish.useSignals')} onClick={() => set({ use_signals: !s.use_signals })} data-testid="publish-set-use_signals" /></Setting>
        <Setting name={t('ui.Publish.language')} below={said('language')}><Language of={s.language} onChange={(language) => set({ language })} /></Setting>
      </div>
      <Section title={t('ui.Publish.setNever')} icon="fact_check" hue={4} />
      <div className="lk-card lk-settings">
        <Setting name={t('ui.Publish.banned')} below={<><Banned of={s.banned} onChange={(banned) => set({ banned })} />{said('banned')}</>} />
        <Setting name={t('ui.Publish.bar')} note={t('ui.Publish.barNow', { n: s.min_score })} below={said('min_score')}><Bar of={s.min_score} onChange={(min_score) => set({ min_score })} /></Setting>
      </div>
      <Section title={t('ui.Publish.setWhen')} icon="schedule" hue={4} />
      <div className="lk-card lk-settings">
        <Setting name={t('ui.Publish.at')} note={t('ui.Publish.atNote')} below={said('at')}><HourBox of={s.at} onChange={(at) => set({ at })} /></Setting>
        <Setting name={t('ui.Publish.accountName')} note={t('ui.Publish.accountHint')} below={<><Box value={s.account} label={t('ui.Publish.accountName')} testid="publish-set-account" onDone={(account) => set({ account })} />{said('account')}</>} />
      </div>
    </Live>
  );
}

const MAX_LINES = 8;
function Lines({ of, onChange }: { of: SocialSettings['lines']; onChange: (lines: SocialSettings['lines']) => void }) {
  const { t } = useTranslation();
  const change = (id: string, what: Partial<SocialSettings['lines'][number]>) => onChange(of.map((r) => (r.id === id ? { ...r, ...what } : r)));
  return (
    <div className="pb-list" data-testid="publish-set-lines">
      {of.map((r, i) => (
        <div key={r.id} className="pb-line">
          <Box value={r.name} label={t('ui.Publish.lineName')} placeholder={t('ui.Publish.lineNameHint')} testid={`publish-line-name-${i}`} onDone={(name) => change(r.id, { name })} />
          <Box value={r.about} label={t('ui.Publish.lineAbout')} placeholder={t('ui.Publish.lineAboutHint')} testid={`publish-line-about-${i}`} onDone={(about) => change(r.id, { about })} />
          {of.length > 1 && <Act small icon="close" aria-label={t('ui.Publish.removeLine', { name: r.name || i + 1 })} title={t('ui.Publish.remove')} onClick={() => onChange(of.filter((x) => x.id !== r.id))} />}
        </div>
      ))}
      {of.length < MAX_LINES && <div><Act small icon="add" onClick={() => onChange([...of, { id: newLineId(), name: '', about: '' }])} data-testid="publish-add-line">{t('ui.Publish.addLine')}</Act></div>}
    </div>
  );
}
