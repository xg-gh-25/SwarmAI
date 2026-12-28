/**
 * ChannelsPage (Settings, Channels) — where others reach Swarm: Slack, the page's one card,
 * tinted by how it is. Connected, its two tokens are shown cut; not, setting it up asks for them
 * (./ChannelConfigForm, shared with the setup wizard). Editing, connecting again, and
 * disconnecting, which also forgets the tokens.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { channelsService } from '../../services/channels';
import type { Channel } from '../../types';
import { OverlayLoading } from '../layout/OverlayState';
import { Act, Fact, Tag, type Hue } from '../look';
import ChannelConfigForm from './ChannelConfigForm';
import { Lead, reasonOf, ReadFailed, SetPage, type Landing } from './kit';

type Said = { ok: boolean; text: string };
/** The state in words, its hue, and whether it has to be connected again; anything else is on
 *  its way (starting). */
const STATUS: Record<string, { hue: Hue; again?: boolean; labelKey: string }> = {
  active: { hue: 'good', labelKey: 'ui.Settings.channelConnected' },
  error: { hue: 'error', again: true, labelKey: 'ui.Settings.channelError' },
  auth_error: { hue: 'error', again: true, labelKey: 'ui.Settings.channelError' },
  failed: { hue: 'error', again: true, labelKey: 'ui.Settings.channelError' },
  inactive: { hue: 'soon', again: true, labelKey: 'ui.Settings.channelOff' },
};
const STARTING = { hue: 'run', labelKey: 'ui.Settings.channelStarting', again: false } as const;

export default function ChannelsPage({ at }: { at?: Landing }) {
  const { t } = useTranslation();
  const [channels, setChannels] = useState<Channel[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<Said | null>(null);

  const load = useCallback(async () => {
    try { setChannels(await channelsService.list()); setFailed(false); } catch { setFailed(true); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const slack = channels?.find((c) => c.channelType === 'slack');
  // on its way: read again until it says how it ended
  const starting = slack?.status === 'starting';
  useEffect(() => {
    if (!starting) return undefined;
    const id = setInterval(() => { void load(); }, 3000);
    return () => clearInterval(id);
  }, [starting, load]);

  /** `done`: said afterwards; without it the state line says how it went. */
  const act = async (what: () => Promise<unknown>, notDone: string, { doing, done }: { doing?: string; done?: string }) => {
    setBusy(true); setSaid(doing ? { ok: true, text: t(doing) } : null);
    try { await what(); setSaid(done ? { ok: true, text: t(done) } : null); }
    catch (e) { setSaid({ ok: false, text: t(notDone, { error: reasonOf(e) }) }); }
    await load();
    setBusy(false);
  };
  const disconnect = (c: Channel) => act(async () => { await channelsService.stop(c.id); await channelsService.delete(c.id); },
    'ui.Settings.channelDisconnectFailed', { done: 'ui.Settings.channelDisconnected' });
  const reconnect = (c: Channel) => act(() => channelsService.restart(c.id), 'ui.Settings.channelReconnectFailed', { doing: 'ui.Settings.channelReconnecting' });

  const status = slack && (STATUS[slack.status] ?? STARTING);
  const cfg = (slack?.config ?? {}) as Record<string, string>;
  // the form replaces the buttons, and the buttons the form: the keyboard goes on from there
  const card = useRef<HTMLDivElement>(null);
  const was = useRef(false);
  useEffect(() => {
    if (editing !== was.current) card.current?.querySelector<HTMLElement>(editing ? 'input' : '[data-testid="channel-edit"], [data-testid="channel-set-up"]')?.focus();
    was.current = editing;
  }, [editing]);
  const [connecting, setConnecting] = useState(false);
  const cancel = () => { if (!connecting) setEditing(false); };
  const close = () => { setEditing(false); void load(); };
  return (
    <SetPage at={at} title={t('ui.Settings.channels')} sub={t('ui.Settings.channelsSub')}>
      {failed && <ReadFailed onRetry={() => { void load(); }} testid="channels-failed">{t('ui.Settings.channelsFailed')}</ReadFailed>}
      {!channels && !failed && <OverlayLoading testid="channels-loading" />}
      {channels && (
        <div ref={card}>
          <Lead testid="channel-slack" hue={status?.hue} mark={{ icon: 'tag', hue: 2 }} title="Slack" onEscape={editing ? cancel : undefined}
            side={status ? <Tag hue={status.hue}>{t(status.labelKey)}</Tag> : <Tag>{t('ui.Settings.channelNone')}</Tag>}
            facts={slack && !editing && (
              <dl>
                <Fact label={t('ui.Settings.channelBotToken')}><span className="st-code">{masked(cfg.bot_token)}</span></Fact>
                <Fact label={t('ui.Settings.channelAppToken')}><span className="st-code">{masked(cfg.app_token)}</span></Fact>
              </dl>
            )}
            more={editing && (
              <ChannelConfigForm channelType="slack" existingConfig={slack} onSave={close} onCancel={cancel} onBusy={setConnecting} />
            )}
            foot={editing ? undefined : slack ? (
              <>
                {status?.again && (
                  <Act main icon="refresh" disabled={busy} onClick={() => { void reconnect(slack); }} data-testid="channel-reconnect">{t('ui.Settings.channelReconnect')}</Act>
                )}
                <Act icon="edit" disabled={busy} onClick={() => { setSaid(null); setEditing(true); }} data-testid="channel-edit">{t('common.button.edit')}</Act>
                <Act danger icon="link_off" disabled={busy} onClick={() => { void disconnect(slack); }} data-testid="channel-disconnect">{t('ui.Settings.channelDisconnect')}</Act>
              </>
            ) : <Act main icon="add_link" onClick={() => { setSaid(null); setEditing(true); }} data-testid="channel-set-up">{t('ui.Settings.channelSetUp')}</Act>}>
            <p>{t('ui.Settings.channelSlackNote')}</p>
            {slack?.errorMessage && !editing && <p className="st-warn">{slack.errorMessage}</p>}
            <p role="status" className={said && !said.ok ? 'st-warn' : undefined} data-testid="channel-said">{said?.text}</p>
          </Lead>
        </div>
      )}
    </SetPage>
  );
}

/** What kind of token it is and its last four characters. */
function masked(token: string | undefined): string {
  if (!token) return '—';
  if (token.length <= 10) return '••••••••';
  return `${token.slice(0, token.indexOf('-', 4) + 1) || token.slice(0, 5)}••••${token.slice(-4)}`;
}
