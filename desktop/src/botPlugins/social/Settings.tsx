/**
 * Settings: what all platforms share (what it writes about, what holds everywhere, what never goes
 * out, when), then a row a platform: on or off, its days, its language, who reads there, how it is
 * said, the account, how its posts go out, and its rules with where they stand. A change is saved at
 * once (../publishing/settingsStore).
 *
 * @exports SocialSettings
 */
import '../publishing/publish.css';
import './social.css';
import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { PageHead, StopLine, useBots } from '../../components/bots/kit';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { Open, Section, Switch, Tag } from '../../components/look';
import { useHeld } from '../publishing/api';
import { Banned, Bar, Box, Fixed, HourBox, Language, Lines, Row, Sources, type Refused } from '../publishing/fields';
import { useSaved } from '../publishing/settingsStore';
import type { SocialLine } from '../publishing/social';
import { Days, emptyChannel, Rules, WayNote } from './forms';
import { canWindow } from './model';
import { BOT, botQuery } from './queries';
import { social, type Channel, type ChannelSettings, type Shared, type SocialBot } from './routes';
import { dayNames, nameOf, refusal, named } from './words';

export function SocialSettings(_: { id: string }) {
  const { t } = useTranslation();
  const q = useQuery(botQuery());
  if (!q.data?.settings) return q.isError ? <OverlayError message={t('ui.Social.loadError')} onRetry={() => { void q.refetch(); }} /> : q.data ? <p className="pb-claim">{t(q.data.moved === 'failed' ? 'ui.Social.moveFailedNote' : q.data.moved ? 'ui.Social.movingNote' : 'ui.Social.notSetUp')}</p> : <OverlayLoading />;
  return <All bot={q.data} stored={q.data.settings} />;
}

const SHARED_KEPT: ReadonlySet<string> = new Set(['lines', 'sources', 'banned', 'stance', 'links'] satisfies Array<keyof Shared>);
const CHANNEL_KEPT: ReadonlySet<string> = new Set(['reader', 'voice', 'account'] satisfies Array<keyof ChannelSettings>);

/** Why a field was refused, with a way to send it again. */
function useSaid(refused: Refused, retry: (f: string) => (() => void) | undefined) {
  const { t } = useTranslation();
  const said = (...fields: string[]) => fields.some((f) => refused[f]) && fields.map((f) => {
    const again = retry(f);
    return refused[f] && <p key={f} className="bt-note" data-tone="error" role="alert" data-testid="social-refused">{refused[f]}{again && <> <button type="button" className="bt-link" onClick={again}>{t('ui.Bots.tryAgain')}</button></>}</p>;
  });
  return said;
}

function All({ bot, stored }: { bot: SocialBot; stored: Shared }) {
  const { t } = useTranslation();
  const id = useId();
  const { notify, picked, hold } = useBots();
  const { settings: s, refused, save, retry } = useSaved<Shared>({ key: `${BOT}/settings`, queryKey: botQuery().queryKey, kept: SHARED_KEPT, say: refusal,
    read: (p) => (p as SocialBot | undefined)?.settings, write: (p, settings) => p && { ...(p as SocialBot), settings }, put: social.saveShared }, stored);
  const said = useSaid(refused, retry);
  const elsewhere = Object.entries(refused).find(([k]) => !(k in s));
  // a subject without a name yet is kept, and stored once it has one
  const [held, setHeld] = useHeld<SocialLine[]>(`${BOT}/lines`);
  const lines = held ?? s.lines;
  const setLines = (next: SocialLine[]) => {
    const before = s.lines;
    const lost = before.find((l) => !next.some((x) => x.id === l.id));
    if (!next.every((l) => l.name)) { setHeld(next); return; }
    setHeld(null);
    void save({ lines: next });
    // old posts and topics belong to a subject by its id: it can come back as it was
    if (lost) notify(t('ui.Publish.lineRemoved', { name: lost.name }), () => { void save({ lines: before }); });
  };
  const flag = (field: 'enabled' | 'notify' | 'use_signals', text: string) => (
    <div className="pb-flag"><Switch on={s[field]} aria-labelledby={`${id}-${field}`} onClick={() => { void save({ [field]: !s[field] }); }} data-testid={`social-set-${field}`} /><span id={`${id}-${field}`}>{text}</span></div>);
  const daily = !s.enabled ? t('ui.Publish.nowOff') : `${t('ui.Publish.nowDaily', { at: s.at })}${s.notify ? t(bot.can_notify === false ? 'ui.Publish.nowNoSlack' : 'ui.Publish.nowTold') : ''}`;
  return (
    <Fixed value={!bot.here}>
      <div className="pb-settings" data-testid="social-settings">
        <PageHead title={t('ui.Social.settingsTitle')} sub={t('ui.Publish.settingsNote')} />
        {!bot.here && <StopLine testid="social-not-here">{t('ui.Social.refused_not_here')}</StopLine>}
        {elsewhere && <StopLine tone="error" testid="social-refused">{elsewhere[1]}</StopLine>}
        <Section title={t('ui.Social.setShared')} icon="route" hue={4} />
        <div className="lk-card lk-settings">
          <Row id="lines" name={t('ui.Publish.lines')} now={s.lines.map((l) => l.name).join(t('ui.Bots.listSep'))} said={(held || refused.lines) && <>{held && <p className="bt-note" data-testid="social-needs-name">{t('ui.Publish.needsName')}</p>}{said('lines')}</>}><Lines of={lines} onChange={setLines} /></Row>
          <Row id="sources" name={t('ui.Publish.folders')} said={said('sources', 'use_signals')}
            now={<>{s.sources.map((x) => <span key={x.path} className="block font-mono">{x.path}</span>)}{s.use_signals && <span className="block">{t('ui.Publish.andSignals')}</span>}<span className="block">{t('ui.Publish.foldersNote')}</span></>}>
            <Sources of={s.sources} onChange={(sources) => { void save({ sources }); }} />{flag('use_signals', t('ui.Publish.useSignals'))}</Row>
          <Row id="stance" name={t('ui.Social.stance')} now={s.stance || t('ui.Publish.notSaid')} said={said('stance')}><Box long value={s.stance} label={t('ui.Social.stance')} placeholder={t('ui.Social.stanceHint')} testid="social-set-stance" onDone={(stance) => { void save({ stance }); }} /></Row>
          <Row id="links" name={t('ui.Social.links')} now={s.links.length ? s.links.map((l) => <span key={l} className="block">{l}</span>) : t('ui.Social.noLinks')} said={said('links')}><Banned of={s.links} label={t('ui.Social.addLink')} testid="social-add-link" split={/\s+/} onChange={(links) => { void save({ links }); }} /></Row>
          <Row id="language" name={t('ui.Social.yourLanguage')} now={t(`ui.Publish.language_${s.language === 'en' ? 'en' : 'zh'}`)} said={said('language')}><Language of={s.language} onChange={(language) => { void save({ language }); }} /></Row>
          <Row id="banned" name={t('ui.Publish.banned')} now={s.banned.join(t('ui.Bots.listSep')) || t('ui.Publish.noWords')} said={said('banned')}><Banned of={s.banned} onChange={(banned) => { void save({ banned }); }} /></Row>
          <Row id="bar" name={t('ui.Publish.bar')} now={t('ui.Publish.barNow', { n: s.min_score })} said={said('min_score')}><Bar of={s.min_score} onChange={(min_score) => { void save({ min_score }); }} /></Row>
          <Row id="at" name={t('ui.Publish.at')} now={daily} said={said('at', 'enabled', 'notify')}><HourBox of={s.at} onChange={(at) => { void save({ at }); }} />{flag('enabled', t('ui.Publish.enabled'))}{flag('notify', t('ui.Publish.notify'))}</Row>
        </div>
        <Section title={t('ui.Social.platforms')} icon="share" hue={4} />
        <p className="bt-note so-under">{t('ui.Social.platformsNote')}</p>
        <div className="lk-card"><div className="lk-rows">
          {bot.channels.map((c) => <OneChannel key={c.id} channel={c} here={bot.here} language={s.language} open={picked['social-set'] === c.id} onToggle={() => hold('social-set', picked['social-set'] === c.id ? null : c.id)} />)}
        </div></div>
      </div>
    </Fixed>
  );
}

/** One platform: on or off stands on its row, the rest under it. A new one is turned on the same way. */
function OneChannel({ channel: c, here, language, open, onToggle }: { channel: Channel; here: boolean; language: string; open: boolean; onToggle: () => void }) {
  const { t, i18n } = useTranslation();
  const id = useId();
  const name = nameOf(c, i18n.language);
  const { settings: s, refused, save, retry } = useSaved<ChannelSettings>({ key: `${BOT}/${c.id}/settings`, queryKey: botQuery().queryKey, kept: CHANNEL_KEPT, say: refusal,
    read: (p) => (p as SocialBot | undefined)?.channels.find((x) => x.id === c.id)?.settings,
    write: (p, settings) => p && { ...(p as SocialBot), channels: (p as SocialBot).channels.map((x) => (x.id === c.id ? { ...x, set_up: true, settings } : x)) },
    put: (settings) => social.saveChannel(c.id, settings) }, c.settings ?? { ...emptyChannel(language, c), on: false });
  const said = useSaid(refused, retry);
  const elsewhere = Object.entries(refused).find(([k]) => !(k in s));
  return (
    <div className="so-channel" data-testid={`social-channel-${c.id}`} data-on={s.on || undefined}>
      <Open open={open} onToggle={onToggle} buttonTestid={`social-channel-open-${c.id}`}
        row={<><span className="lk-say"><b className="font-semibold">{name}</b><small>{s.on ? [dayNames(s.days, t, i18n.language), t(`ui.Social.wayShort_${c.way}`)].join(' · ') : t(c.set_up ? 'ui.Social.isOff' : 'ui.Social.isNew')}</small></span><Tag>{t('ui.Social.rulesOf', { day: c.checked })}</Tag></>}>
        {elsewhere && <p className="bt-note" data-tone="error" role="alert">{elsewhere[1]}</p>}
        <Row id={`${c.id}-days`} name={t('ui.Social.days')} now={dayNames(s.days, t, i18n.language)} said={said('days')}><Days of={s.days} name={name} onChange={(days) => { void save({ days }); }} /></Row>
        <Row id={`${c.id}-language`} name={t('ui.Publish.language')} now={t(`ui.Publish.language_${s.language === 'en' ? 'en' : 'zh'}`)} said={said('language')}><Language of={s.language} onChange={(l) => { void save({ language: l }); }} /></Row>
        <Row id={`${c.id}-reader`} name={named(t, 'ui.Social.readerOn', { name })} now={s.reader || t('ui.Publish.notSaid')} said={said('reader')}><Box long value={s.reader} label={named(t, 'ui.Social.readerOn', { name })} placeholder={t('ui.Publish.readerHint')} testid={`social-set-reader-${c.id}`} onDone={(reader) => { void save({ reader }); }} /></Row>
        <Row id={`${c.id}-voice`} name={t('ui.Publish.voice')} now={s.voice || t('ui.Publish.notSaid')} said={said('voice')}><Box long value={s.voice} label={t('ui.Publish.voice')} placeholder={t('ui.Publish.voiceHint')} testid={`social-set-voice-${c.id}`} onDone={(voice) => { void save({ voice }); }} /></Row>
        <Row id={`${c.id}-account`} name={t('ui.Social.account')} now={s.account || t('ui.Social.noAccount')} said={said('account')}><Box value={s.account} label={t('ui.Social.account')} placeholder={t('ui.Social.accountHint')} testid={`social-set-account-${c.id}`} onDone={(account) => { void save({ account }); }} /></Row>
        <Row id={`${c.id}-way`} name={t('ui.Social.howOut')} said={said('window')} now={<><WayNote channel={c} />
          {canWindow(c) && <span className="pb-flag so-window"><Switch on={s.window} disabled={!here} aria-labelledby={`${id}-window`} onClick={() => { void save({ window: !s.window }); }} data-testid={`social-set-window-${c.id}`} /><span id={`${id}-window`}>{t('ui.Social.windowSwitch')}<small>{named(t, 'ui.Social.windowWhy', { name })}</small></span></span>}</>} />
        <Row id={`${c.id}-rules`} name={t('ui.Social.rules')} now={<Rules channel={c} />} />
      </Open>
      <Switch on={s.on} disabled={!here} aria-label={named(t, 'ui.Social.writeForName', { name })} onClick={() => { void save({ on: !s.on }); }} data-testid={`social-on-${c.id}`} />
    </div>
  );
}
