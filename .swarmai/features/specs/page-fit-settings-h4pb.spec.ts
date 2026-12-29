import { test } from '@playwright/test';
import { expectPageFits, stubBots } from './page-fit-helpers';

// Settings, with the pages that open in it: Capabilities, Quality and Usage.

const VIEWS = [
  ...['general', 'human-settings', 'channels', 'account', 'capabilities', 'eval', 'usage', 'app']
    .map((id) => ({ at: `Settings, ${id}`, nav: 'nav-settings', then: `settings-page-${id}` })),
];

for (const view of VIEWS) {
  // @small: whether the page fits is a question of the window's size
  test(`${view.at}: every view keeps its content inside the page`, { tag: ['@start:home', '@small'] }, async ({ page }) => {
    await stubBots(page);
    await expectPageFits(page, view);
  });
}
