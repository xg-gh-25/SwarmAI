/**
 * Shared channel configuration form.
 *
 * Used by both OnboardingPage (compact mode) and Settings, Channels (full mode).
 * Handles token input, verify, and save for Slack channels.
 */
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { channelsService } from '../../services/channels';
import { openExternal } from '../../utils/openExternal';
import type { Channel } from '../../types';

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
  const id = useId();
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
    <div className="space-y-3">
      <div>
        <label htmlFor={`${id}-bot`} className="block text-xs text-[var(--color-text-muted)] mb-1">{t('ui.ChannelConfigForm.botToken')}</label>
        <input
          id={`${id}-bot`}
          type="password"
          value={botToken}
          onChange={(e) => setBotToken(e.target.value)}
          placeholder={t('ui.ChannelConfigForm.botTokenPlaceholder')}
          className="w-full px-3 py-2 bg-[var(--color-bg)] border border-[var(--color-border)] rounded-lg text-sm text-[var(--color-text)] placeholder-[var(--color-text-muted)] focus:outline-none focus:border-[var(--color-primary)]"
        />
      </div>
      <div>
        <label htmlFor={`${id}-app`} className="block text-xs text-[var(--color-text-muted)] mb-1">{t('ui.ChannelConfigForm.appToken')}</label>
        <input
          id={`${id}-app`}
          type="password"
          value={appToken}
          onChange={(e) => setAppToken(e.target.value)}
          placeholder={t('ui.ChannelConfigForm.appTokenPlaceholder')}
          className="w-full px-3 py-2 bg-[var(--color-bg)] border border-[var(--color-border)] rounded-lg text-sm text-[var(--color-text)] placeholder-[var(--color-text-muted)] focus:outline-none focus:border-[var(--color-primary)]"
        />
      </div>
      <a
        href="https://api.slack.com/apps"
        className="text-xs text-[var(--color-primary)] hover:underline cursor-pointer"
        onClick={(e) => {
          e.preventDefault();
          openExternal('https://api.slack.com/apps');
        }}
      >
        {t('ui.ChannelConfigForm.howToCreate')}
      </a>

      {error && (
        <div role="alert" className="p-2 rounded text-xs [overflow-wrap:anywhere] text-[var(--color-status-error)] bg-[color-mix(in_srgb,var(--color-status-error)_10%,transparent)]">
          {error}
        </div>
      )}

      <div className="flex gap-2 pt-1">
        <button
          onClick={handleSave}
          disabled={!isValid || saving}
          className="btn-lg btn-primary disabled:opacity-50"
        >
          {saving ? t('ui.ChannelConfigForm.verifying') : t('ui.ChannelConfigForm.verifyConnect')}
        </button>
        <button
          onClick={onCancel}
          disabled={saving}
          className="px-4 py-1.5 text-sm text-[var(--color-text-muted)] hover:text-[var(--color-text)] transition-colors"
        >
          {t('common.button.cancel')}
        </button>
      </div>
    </div>
  );
}
