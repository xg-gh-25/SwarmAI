/**
 * Shared channel configuration form.
 *
 * Used by both OnboardingPage (compact mode) and Settings, Channels (full mode).
 * Handles token input, verify, and save for Slack channels.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { channelsService } from '../../services/channels';
import { openExternal } from '../../utils/openExternal';
import type { Channel } from '../../types';
import { Act } from '../look';
import './settings.css';

interface ChannelConfigFormProps {
  channelType: 'slack';
  existingConfig?: Channel | null;
  compact?: boolean;   // true = onboarding (tokens only), false = settings (full config)
  onSave: () => void;
  onCancel: () => void;
  /** it is being connected: how it ends is said in the form */
  onBusy?: (yes: boolean) => void;
}

export default function ChannelConfigForm({
  channelType,
  existingConfig,
  compact: _compact = false,
  onSave,
  onCancel,
  onBusy,
}: ChannelConfigFormProps) {
  const { t } = useTranslation();
  const [botToken, setBotToken] = useState(
    (existingConfig?.config as Record<string, string>)?.bot_token || ''
  );
  const [appToken, setAppToken] = useState(
    (existingConfig?.config as Record<string, string>)?.app_token || ''
  );

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSave = async () => {
    setSaving(true);
    onBusy?.(true);
    setError(null);

    try {
      const config = { bot_token: botToken, app_token: appToken };

      if (existingConfig) {
        await channelsService.update(existingConfig.id, { config });
        // Restart channel to pick up new tokens
        await channelsService.stop(existingConfig.id).catch(() => {});
        await channelsService.start(existingConfig.id);
      } else {
        const channel = await channelsService.create({
          name: 'Slack',
          channelType,
          agentId: 'default',
          config,
        });
        // Start the channel after creation
        await channelsService.start(channel.id);
      }
      onSave();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
      onBusy?.(false);
    }
  };

  const isValid = botToken.startsWith('xoxb-') && appToken.startsWith('xapp-');

  return (
    <div className="st-form">
      <label>{t('ui.ChannelConfigForm.botToken')}
        <input className="st-field" type="password" autoComplete="off" value={botToken} onChange={(e) => setBotToken(e.target.value)} placeholder={t('ui.ChannelConfigForm.botTokenPlaceholder')} />
      </label>
      <label>{t('ui.ChannelConfigForm.appToken')}
        <input className="st-field" type="password" autoComplete="off" value={appToken} onChange={(e) => setAppToken(e.target.value)} placeholder={t('ui.ChannelConfigForm.appTokenPlaceholder')} />
      </label>
      {error && <p role="alert" className="st-failed">{error}</p>}
      <div className="lk-acts">
        <Act main icon="link" disabled={!isValid || saving} onClick={() => { void handleSave(); }}>
          {saving ? t('ui.ChannelConfigForm.verifying') : t('ui.ChannelConfigForm.verifyConnect')}
        </Act>
        <Act disabled={saving} onClick={onCancel}>{t('common.button.cancel')}</Act>
        <Act out onClick={() => { void openExternal('https://api.slack.com/apps'); }}>{t('ui.ChannelConfigForm.howToCreate')}</Act>
      </div>
    </div>
  );
}
