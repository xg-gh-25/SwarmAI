/**
 * Settings: what a publishing Bot holds to, in rows: a name, what it is now in words, and
 * "change", which opens the field in that row. Four cards: what it writes about, how the
 * numbers come back into the next note, what never goes out, when and where. A change is saved
 * at once (./settingsStore).
 *
 * The sign-in is the browser's own and has no reset: this page never deletes it.
 *
 * @exports PublishSettings
 */
import './publish.css';
import { createContext, useContext, useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { socialService, type SocialLine, type SocialPage, type SocialSettings } from './social';
import { Act, Icon, Section, Switch } from '../../components/look';
import { PageHead, StopLine, useBots } from '../../components/bots/kit';
import { useDo, useHeld } from './api';
import { Banned, Bar, Box, HourBox, Language, Sources } from './fields';
import { newLineId } from './model';
import { useSettings } from './settingsStore';
import { pageQuery } from './queries';
import { nameOf } from './row';

const MAX_LINES = 8;
/** Where the Bot does not run its settings are only looked at. */
const Fixed = createContext(false);
/** How the numbers of one note come into the next, in five steps. */
const LOOP = [['publish', 'campaign'], ['read', 'monitoring'], ['comments', 'forum'], ['learn', 'lightbulb'], ['write', 'edit_note']] as const;

export function PublishSettings({ id: platform }: { id: string }) {
  const { t } = useTranslation();
  const q = useQuery(pageQuery(platform));
  if (!q.data?.settings) return q.isError ? <OverlayError message={t('ui.Publish.loadError')} onRetry={() => { void q.refetch(); }} /> : <OverlayLoading />;
  return <Rows platform={platform} page={q.data} stored={q.data.settings} />;
}

function Rows({ platform, page, stored }: { platform: string; page: SocialPage; stored: SocialSettings }) {
  const { t } = useTranslation();
  const { run, busy } = useDo();
  const { settings: s, now, refused, save, retry } = useSettings(platform, stored);
  const name = nameOf(platform, t);
  const id = useId();
  // new lines without a name yet: kept, and stored once they have one
  const [held, hold] = useHeld<SocialLine[]>(`${platform}/new-lines`);
  const added = (held ?? []).filter((x) => !s.lines.some((l) => l.id === x.id));
  const setAdded = (next: SocialLine[]) => hold(next.length ? next : null);
  const said = (...fields: Array<keyof SocialSettings>) => fields.some((f) => refused[f]) && fields.map((f) => {
    const again = retry(f);
    return refused[f] && (
      <p key={f} className="bt-note" data-tone="error" role="alert" data-testid="publish-refused">{refused[f]}
        {again && <> <button type="button" className="bt-link" onClick={again} data-testid="publish-retry">{t('ui.Bots.tryAgain')}</button></>}</p>
    );
  });
  const elsewhere = Object.entries(refused).find(([k]) => !(k in s));
  const { gone, putAway } = useBots();
  const lines = [...s.lines, ...added].filter((l) => !gone.has(l.id));
  // with a way back: old posts and topics belong to a subject by its id, which is never used again.
  // It is written later, maybe with this page closed: out of the subjects as they are then
  const remove = (l: SocialLine) => putAway({ ids: [l.id], bot: platform, said: t('ui.Publish.lineRemoved', { name: l.name }),
    write: () => save({ lines: now().lines.filter((x) => x.id !== l.id) }) });
  const change = (line: SocialLine, what: Partial<SocialLine>) => {
    const next = { ...line, ...what };
    if (s.lines.some((l) => l.id === line.id)) {
      if (next.name) save({ lines: s.lines.map((l) => (l.id === line.id ? next : l)) });
    } else {
      setAdded(next.name ? added.filter((l) => l.id !== line.id) : added.map((l) => (l.id === line.id ? next : l)));
      if (next.name) save({ lines: [...s.lines, next] });
    }
  };
  const daily = !s.enabled ? t('ui.Publish.nowOff') : `${t('ui.Publish.nowDaily', { at: s.at })}${s.notify ? t(page.can_notify === false ? 'ui.Publish.nowNoSlack' : 'ui.Publish.nowTold') : ''}`;
  const flag = (field: 'enabled' | 'notify' | 'use_signals', text: string) => (
    <div className="pb-flag"><Switch on={s[field]} aria-labelledby={`${id}-${field}`} onClick={() => save({ [field]: !s[field] })} data-testid={`publish-set-${field}`} /><span id={`${id}-${field}`}>{text}</span></div>);
  return (
    <Fixed value={!page.here}>
    <div className="pb-settings" data-testid="publish-settings">
      <PageHead title={t('ui.Publish.settingsOf', { name })} sub={t('ui.Publish.settingsNote')} />
      {!page.here && <StopLine testid="publish-not-here">{t('ui.Publish.window_not_here')}</StopLine>}
      {elsewhere && <StopLine tone="error" testid="publish-refused">{elsewhere[1]}</StopLine>}
      <Section title={t('ui.Publish.setAbout')} icon="route" hue={4} />
      <div className="lk-card lk-settings">
        {lines.map((l) => (
          <Row key={l.id} id={`line-${l.id}`} name={l.name || t('ui.Publish.newLine')} now={l.about} start={added.includes(l)} said={added.includes(l) && <p className="bt-note" data-testid="publish-needs-name">{t('ui.Publish.needsName')}</p>}>
            <div className="pb-line">
              <Box value={l.name} label={t('ui.Publish.lineName')} placeholder={t('ui.Publish.lineNameHint')} testid="publish-line-name" onDone={(v) => change(l, { name: v })} />
              <Box value={l.about} label={t('ui.Publish.lineAbout')} placeholder={t('ui.Publish.lineAboutHint')} testid="publish-line-about" onDone={(v) => change(l, { about: v })} />
              {(lines.length > 1) && <Act small icon="close" aria-label={t('ui.Publish.removeLine', { name: l.name })} title={t('ui.Publish.remove')} data-testid="publish-remove-line"
                onClick={() => { if (added.includes(l)) setAdded(added.filter((x) => x !== l)); else remove(l); }} />}
            </div>
          </Row>
        ))}
        <div className="pb-add-line">{said('lines')}
          {lines.length < MAX_LINES && page.here && <Act small icon="add" onClick={() => setAdded([...added, { id: newLineId(), name: '', about: '' }])} data-testid="publish-add-line">{t('ui.Publish.addLine')}</Act>}</div>
        <Row id="reader" name={t('ui.Publish.reader')} now={s.reader || t('ui.Publish.notSaid')} said={said('reader')}>
          <Box long value={s.reader} label={t('ui.Publish.reader')} placeholder={t('ui.Publish.readerHint')} testid="publish-set-reader" onDone={(reader) => save({ reader })} /></Row>
        <Row id="voice" name={t('ui.Publish.voice')} now={s.voice || t('ui.Publish.notSaid')} said={said('voice')}>
          <Box long value={s.voice} label={t('ui.Publish.voice')} placeholder={t('ui.Publish.voiceHint')} testid="publish-set-voice" onDone={(voice) => save({ voice })} /></Row>
        <Row id="language" name={t('ui.Publish.language')} now={t(`ui.Publish.language_${s.language === 'en' ? 'en' : 'zh'}`)} said={said('language')}>
          <Language of={s.language} onChange={(language) => save({ language })} /></Row>
        <Row id="sources" name={t('ui.Publish.folders')} said={said('sources', 'use_signals')}
          now={<>{s.sources.map((x) => <span key={x.path} className="block font-mono">{x.path}</span>)}{s.use_signals && <span className="block">{t('ui.Publish.andSignals')}</span>}<span className="block">{t('ui.Publish.foldersNote')}</span></>}>
          <Sources of={s.sources} onChange={(sources) => save({ sources })} />
          {flag('use_signals', t('ui.Publish.useSignals'))}
        </Row>
      </div>
      <Section title={t('ui.Publish.setLoop')} icon="sync" hue={4} />
      <ol className="pb-loop" data-testid="publish-loop">
        {LOOP.map(([k, icon]) => <li key={k} className="lk-card" data-hue={4}><b><Icon n={icon} size="xs" />{t(`ui.Publish.loop_${k}`)}</b><span>{t(`ui.Publish.loopNote_${k}`)}</span></li>)}
      </ol>
      <Section title={t('ui.Publish.setNever')} icon="fact_check" hue={4} />
      <div className="lk-card lk-settings">
        <Row id="banned" name={t('ui.Publish.banned')} now={s.banned.join(t('ui.Bots.listSep')) || t('ui.Publish.noWords')} said={said('banned')}>
          <Banned of={s.banned} onChange={(banned) => save({ banned })} /></Row>
        <Row id="bar" name={t('ui.Publish.bar')} now={t('ui.Publish.barNow', { n: s.min_score })} said={said('min_score')}>
          <Bar of={s.min_score} onChange={(min_score) => save({ min_score })} /></Row>
      </div>
      <Section title={t('ui.Publish.setWhen')} icon="schedule" hue={4} />
      <div className="lk-card lk-settings">
        <Row id="at" name={t('ui.Publish.at')} now={daily} said={said('at', 'enabled', 'notify')}>
          <HourBox of={s.at} onChange={(at) => save({ at })} />
          {flag('enabled', t('ui.Publish.enabled'))}
          {flag('notify', t('ui.Publish.notify'))}
        </Row>
        <Row id="account" name={t('ui.Publish.account', { name })} now={`${s.account ? t('ui.Publish.accountNow', { account: s.account }) : t('ui.Publish.accountNone')} · ${t('ui.Publish.signInKept')}`} said={said('account')}
          also={<Act small icon="open_in_browser" disabled={!!busy || !page.here} onClick={() => { void run('open', () => socialService.window(platform, 'open')); }} data-testid="publish-open-home">{t('ui.Publish.openStudio')}</Act>}>
          <Box value={s.account} label={t('ui.Publish.accountName')} placeholder={t('ui.Publish.accountHint')} testid="publish-set-account" onDone={(account) => save({ account })} /></Row>
        <Row id="read" name={t('ui.Publish.howRead')} now={t('ui.Publish.howReadNote')} />
        <Row id="who" name={t('ui.Publish.whoPublishes')} now={t('ui.Publish.whoPublishesNote', { name })} />
      </div>
    </div>
    </Fixed>
  );
}

/** One row: what it is, what it is now, and its field once "change" is pressed (without a field
 *  it only says how it is). `start`: open
 *  from the first, for one just added. `also`: another thing to do there. */
function Row({ id, name, now, said, also, start = false, children }: {
  id: string; name: string; now: ReactNode; said?: ReactNode; also?: ReactNode; start?: boolean; children?: ReactNode;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(start);
  const fixed = useContext(Fixed);
  const field = useRef<HTMLDivElement>(null);
  // to what is typed or chosen, never to a button that takes something away
  useEffect(() => { if (open) field.current?.querySelector<HTMLElement>('input, textarea, select, [aria-pressed="true"]')?.focus(); }, [open]);
  return (
    <div className="pb-set" data-row={id}>
      <b>{name}</b>
      <div className="pb-now">{now}</div>
      <div className="lk-acts">
        {also}
        {children && !fixed && <Act small icon={open ? 'check' : 'edit'} aria-expanded={open} aria-label={`${t(open ? 'ui.Publish.done' : 'ui.Publish.change')}${t('ui.Bots.colon')}${name}`} onClick={() => setOpen(!open)} data-testid={`publish-change-${id}`}>{t(open ? 'ui.Publish.done' : 'ui.Publish.change')}</Act>}
      </div>
      {(open || said) && <div className="pb-edit" ref={field}>{open && children}{said}</div>}
    </div>
  );
}
