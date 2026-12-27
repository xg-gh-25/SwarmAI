/**
 * The settings pages (settingsPages, SettingsTabs) after the account merge (design
 * 2026-11-01-settings-account-merge §3, §6). Questions: are Hive Accounts, Core Engine and
 * a Capabilities tab gone; does every page of the list have content; do the old deep links
 * land where their content went; is Human settings the page right after General?
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import SettingsTabs from '../SettingsTabs';
import { SETTINGS_GROUPS, SETTINGS_TABS } from '../settingsPages';

vi.mock('../GeneralTab', () => ({ default: () => <div data-testid="tab-general" /> }));
vi.mock('../HumanSettingsTab', () => ({ default: () => <div data-testid="tab-human-settings" /> }));
vi.mock('../AwsAccountTab', () => ({ default: () => <div data-testid="tab-aws-account" /> }));
vi.mock('../AIModelsTab', () => ({ default: () => <div data-testid="tab-ai-models" /> }));
vi.mock('../ChannelsTab', () => ({ default: () => <div data-testid="tab-channels" /> }));
vi.mock('../BackupTab', () => ({ default: () => <div data-testid="tab-backup" /> }));
vi.mock('../SystemTab', () => ({ default: () => <div data-testid="tab-system" /> }));
vi.mock('../AboutTab', () => ({ default: () => <div data-testid="tab-about" /> }));

describe('SettingsTabs', () => {
  it('lists every page once, Human settings right after General, the merged ones gone', () => {
    const tabs = SETTINGS_GROUPS.flatMap((g) => g.pages).flatMap((p) => ('tab' in p ? [p.tab] : []));
    expect(tabs).toEqual([...SETTINGS_TABS]);
    expect(tabs[tabs.indexOf('general') + 1]).toBe('human-settings');
    for (const gone of ['hive', 'engine', 'capabilities']) expect(tabs).not.toContain(gone);
  });

  it.each([...SETTINGS_TABS])('page %s shows its content, and only its own', async (id) => {
    render(<SettingsTabs page={id} />);
    expect(await screen.findByTestId(`tab-${id}`)).toBeInTheDocument();
    expect(screen.getAllByTestId(/^tab-/)).toHaveLength(1);
  });

  it.each([['hive', 'aws-account'], ['engine', 'general'], ['capabilities', 'general'], ['ai-models', 'ai-models'], ['human-settings', 'human-settings'], ['nope', 'general']])(
    'deep link %s opens %s', async (page, shown) => {
      render(<SettingsTabs page={page} />);
      expect(await screen.findByTestId(`tab-${shown}`)).toBeInTheDocument();
    });
});
