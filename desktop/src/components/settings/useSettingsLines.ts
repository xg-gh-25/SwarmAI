/**
 * useSettingsLines — the second line of each page in the Settings list: what is true there
 * now, from what the pages themselves read (settingsData, and the queries of Quality and
 * Usage). Nothing is said while it is not known, or could not be read: never a wrong line.
 *
 * @exports useSettingsLines
 */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useTheme } from '../../contexts/ThemeContext';
import { useEvalHealth } from '../../pages/eval/api';
import { useUsageReport } from '../../services/usage';
import { modelLabel } from '../swarm-out/live';
import { rowCost } from '../usage/format';
import { stateOf } from './account/accountState';
import { accountQuery, configQuery, useAppVersion, useUpdateCheck } from './settingsData';
import type { SettingsPageId } from './settingsPages';

const join = (...parts: Array<string | undefined>) => parts.filter(Boolean).join(' · ');

export function useSettingsLines(): Partial<Record<SettingsPageId, string>> {
  const { t, i18n } = useTranslation();
  const { theme } = useTheme();
  const config = useQuery(configQuery).data;
  const account = useQuery(accountQuery).data;
  const verdict = useEvalHealth().data?.release?.verdict;
  const spent = useUsageReport('7d').data?.total;
  const version = useAppVersion();
  const update = useUpdateCheck();

  const model = config?.defaultModel ? modelLabel(config.defaultModel) : undefined;
  const accountLine = () => {
    if (!account) return undefined;
    const { tone } = stateOf(account, t);
    if (tone === 'you') return t('ui.Settings.lineYou');
    if (tone === 'ok') return join(t('ui.Settings.lineConnected'), model);
    return account.chat_via === 'bedrock_key' ? join(t('ui.Settings.lineKey'), model) : t('ui.Settings.lineNone');
  };
  const cost = spent && spent.rows > 0 ? rowCost(spent) : null;
  return {
    general: join(t(i18n.language?.startsWith('zh') ? 'ui.Settings.language_zh' : 'ui.Settings.language_en'), t(`ui.Settings.theme_${theme}`)),
    account: accountLine(),
    eval: verdict === 'release' ? t('ui.Settings.lineRelease') : verdict === 'blocked' ? t('ui.Settings.lineBlocked') : undefined,
    usage: cost ? t('ui.Settings.lineUsage', { cost }) : undefined,
    app: version && update?.update ? join(version, t('ui.Settings.lineUpdate', { version: update.update.version }))
      : version && update ? join(version, t('ui.Settings.lineNewest')) : version || undefined,
  };
}
