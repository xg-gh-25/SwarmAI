/**
 * AllowPage (Settings, Who may do what; page id `human-settings`) — the standing decisions only
 * the person makes. The list and each value come from one read, GET /human-settings
 * (services/humanSettings.ts, backend core/human_settings.py), which any agent may read and
 * none may change.
 *
 * Each row answers "is this what I want SwarmAI to be allowed to do?": the setting in plain
 * words, its value, and a note when it is the default or comes from the internal toolkit. The
 * backend lists a group only while its feature is in use, and the page shows the groups that
 * have rows. A part it could not read is said in its group.
 *
 * Changed here: whether each repository is sent by SwarmAI on its own (./ShipGrants), and
 * whether EC2 Hives and Elastic Workers take only public content (./CloudContent). A Bot's
 * pause and the Inbox's channels are rows that lead to the editor they have, the Bot's
 * settings. The AWS account and the machines are not listed: two tiles at the end lead there.
 *
 * Every write is a click; nothing is written on load.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { humanSettingsService, type HumanSetting, type HumanSettings } from '../../services/humanSettings';
import { channelKey } from '../../services/inbox';
import { rosterRows } from '../bots/roster';
import { openBot, openSettings, openSwarmOutSettings } from '../common/settingsEvents';
import { channelIcon } from '../inbox/parts';
import { overlayQuery } from '../layout/overlayQueries';
import { closeOpenOverlays } from '../layout/useExclusiveOverlay';
import { OverlayLoading } from '../layout/OverlayState';
import { Chevron, Icon, Tag, Tile, type Hue } from '../look';
import { Part, ReadFailed, SetPage, type Landing } from './kit';
import { CloudContent } from './CloudContent';
import { ShipGrants } from './ShipGrants';

/** Rows that only led to another page are not listed: the tiles at the end lead there. */
const listed = (s: HumanSetting) => s.group !== 'aws' && (s.group !== 'hives' || s.key === 'cloud_public_only');
const MARK: Record<string, { icon: string; hue: Hue }> = {
  delivery: { icon: 'local_shipping', hue: 1 }, hives: { icon: 'dns', hue: 0 }, bots: { icon: 'smart_toy', hue: 2 }, inbox: { icon: 'inbox', hue: 0 },
};
const CHANNEL_HUE = { slack: 2, mail: 0, github: 5, feed: 3, other: 5 } as const;

export default function AllowPage({ at }: { at?: Landing }) {
  const { t } = useTranslation();
  const [data, setData] = useState<HumanSettings | null>(null);
  const [failed, setFailed] = useState(false);
  // two switches in a row: an older answer never replaces a newer one
  const asked = useRef(0);
  const reload = useCallback(() => {
    const mine = ++asked.current;
    humanSettingsService.get()
      .then((d) => { if (mine === asked.current) { setData(d); setFailed(false); } })
      .catch(() => { if (mine === asked.current) setFailed(true); });
  }, []);
  useEffect(() => { reload(); }, [reload]);

  const groups = (data?.groups ?? []).filter((g) => g !== 'aws'
    && (data?.settings.some((s) => s.group === g && listed(s)) || data?.problems.some((p) => p.group === g)));
  return (
    <SetPage at={at} title={t('ui.Settings.allow')} sub={t('ui.Settings.allowSub')}>
      {failed && <ReadFailed onRetry={reload} testid="human-load-error">{t('settings.human.loadError')}</ReadFailed>}
      {!data && !failed && <OverlayLoading testid="human-loading" />}
      {data && (
        <div data-testid="human-settings">
          {groups.map((g) => {
            const rows = data.settings.filter((s) => s.group === g && listed(s));
            const problems = data.problems.filter((p) => p.group === g);
            return (
              <Part key={g} testid={`human-group-${g}`} {...(MARK[g] ?? { icon: 'tune', hue: 5 })} title={t(`settings.human.group.${g}.title`)}
                count={g === 'delivery' || g === 'hives' || problems.length ? undefined : rows.length}>
                {problems.map((p) => (
                  <ReadFailed key={p.why} onRetry={reload} testid={`human-problem-${g}`}>{t('settings.human.groupProblem', { why: p.why })}</ReadFailed>
                ))}
                {g === 'delivery' ? <ShipGrants rows={rows} rule={data.rules.ship_grant} reload={reload} />
                  : rows.map((s) => (s.key === 'cloud_public_only' ? <CloudContent key={s.id} on={s.value === true} reload={reload} /> : <OtherRow key={s.id} s={s} />))}
              </Part>
            );
          })}
        </div>
      )}
      <Part icon="explore" hue={5} title={t('ui.Settings.elsewhere')} bare testid="human-elsewhere">
        <div className="lk-tiles">
          <Tile icon="key" hue={3} label={t('ui.Settings.elsewhereAccount')} data-testid="human-open-account" onClick={() => openSettings('account')} />
          <Tile icon="dns" hue={0} label={t('ui.Settings.elsewhereMachines')} data-testid="human-open-machines"
            onClick={() => { closeOpenOverlays(); openSwarmOutSettings(); }} />
        </div>
      </Part>
    </SetPage>
  );
}

/** A Bot's or a channel's own mark and name; a Bot has them in the Bots list. */
function useWho(s: HumanSetting): { icon: string; hue: Hue; name: string } {
  const { t } = useTranslation();
  const isBot = s.key === 'bot_paused';
  const roster = useQuery({ ...overlayQuery.botsRoster(), enabled: isBot }).data;
  const name = s.scope.name ?? s.what;
  if (isBot) {
    const row = roster && rosterRows(roster.bots, undefined, t).find((r) => r.key === s.scope.id);
    return row ? { icon: row.icon, hue: row.hue, name: row.name } : { icon: 'smart_toy', hue: 2, name };
  }
  const kind = [s.scope.id, name].find((k) => k && channelKey(k) !== 'other') ?? '';
  return s.key === 'inbox_source' ? { icon: channelIcon(kind), hue: CHANNEL_HUE[channelKey(kind)], name } : { icon: 'tune', hue: 5, name };
}

/** A value, and the way to the editor that changes it. */
function OtherRow({ s }: { s: HumanSetting }) {
  const { t } = useTranslation();
  const who = useWho(s);
  const known = s.key === 'bot_paused' || s.key === 'inbox_source';
  const on = s.key === 'bot_paused' ? s.value !== true : s.value === true;   // it runs; it is read
  const note = s.source === 'toolkit' ? t('settings.human.fromToolkit') : s.is_default ? t('settings.human.isDefault') : undefined;
  const c = s.change;
  const bot = c.kind === 'editor' && c.editor === 'bot-settings' ? c.bot ?? s.scope.id : undefined;
  const what = (
    <>
      <span className="lk-mark" data-hue={who.hue}><Icon n={who.icon} size="xs" /></span>
      <span className="lk-say st-who">
        <span>{who.name}{!known && s.scope.name && <small>{s.what}</small>}</span>
        {note && <small>{note}</small>}
      </span>
      {known
        ? <Tag hue={on ? 'good' : 'off'} data-testid={`human-row-${s.id}-value`}>{t(s.value === true ? `settings.human.on.${s.key}` : `settings.human.off.${s.key}`)}</Tag>
        : <span className="st-quiet" data-testid={`human-row-${s.id}-value`}>{typeof s.value === 'string' ? s.value : JSON.stringify(s.value)}</span>}
    </>
  );
  return (
    <div data-testid={`human-row-${s.id}`}>
      {bot
        ? <button type="button" className="lk-row text-left" data-testid={`human-open-${s.id}`} onClick={() => openBot(bot, 'settings')}>{what}<Chevron /></button>
        : <div className="lk-row">{what}</div>}
    </div>
  );
}
