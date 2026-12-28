/**
 * The settings pages (settingsPages, SettingsTabs): are there eight, in the contract's order;
 * does each show its own content; does every older id open the page that holds its content, at
 * that part, and an unknown one Everyday?
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import SettingsTabs from '../SettingsTabs';
import { SETTINGS_GROUPS, SETTINGS_TABS, pageId } from '../settingsPages';

const { stub } = vi.hoisted(() => ({ stub: (id: string) => ({ default: ({ at }: { at?: { part?: string; asked: number } }) => <div data-testid={`tab-${id}`} data-part-asked={at?.part ?? ''} data-asked={at?.asked} /> }) }));
vi.mock('../everyday/EverydayPage', () => stub('general'));
vi.mock('../AllowPage', () => stub('human-settings'));
vi.mock('../ChannelsPage', () => stub('channels'));
vi.mock('../account/AccountPage', () => stub('account'));
vi.mock('../app/AppPage', () => stub('app'));

describe('SettingsTabs', () => {
  it('eight pages, in the order of the contract', () => {
    expect(SETTINGS_GROUPS.flatMap((g) => g.pages).map(pageId))
      .toEqual(['general', 'human-settings', 'channels', 'account', 'capabilities', 'eval', 'usage', 'app']);
  });

  it.each([...SETTINGS_TABS])('page %s shows its content, and only its own', (id) => {
    render(<SettingsTabs page={id} />);
    expect(screen.getAllByTestId(/^tab-/).map((e) => e.dataset.testid)).toEqual([`tab-${id}`]);
  });

  it.each([
    ['aws-account', 'account', 'state'], ['hive', 'account', 'state'], ['ai-models', 'account', 'models'],
    ['backup', 'app', 'backup'], ['system', 'app', 'service'], ['about', 'app', 'about'],
    ['engine', 'general', ''], ['capabilities', 'general', ''], ['nope', 'general', ''], ['constructor', 'general', ''], [undefined, 'general', ''],
  ])('the id %s opens %s at "%s"', (id, page, part) => {
    render(<SettingsTabs page={id} asked={3} />);
    const shown = screen.getByTestId(`tab-${page}`);
    expect(shown.dataset.partAsked).toBe(part);
    expect(shown.dataset.asked).toBe('3');
  });
});
