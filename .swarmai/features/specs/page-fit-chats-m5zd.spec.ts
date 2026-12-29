import { test } from '@playwright/test';
import { expectPageFits } from './page-fit-helpers';

// All Chats.

const VIEWS = [
  { at: 'All Chats', nav: 'nav-chats' },
];

for (const view of VIEWS) {
  // @small: whether the page fits is a question of the window's size
  test(`${view.at}: every view keeps its content inside the page`, { tag: ['@start:home', '@small'] }, async ({ page }) => {
    await expectPageFits(page, view);
  });
}
