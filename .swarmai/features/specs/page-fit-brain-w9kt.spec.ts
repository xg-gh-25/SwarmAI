import { test } from '@playwright/test';
import { expectPageFits } from './page-fit-helpers';

// Brain: the overview, a Brain's own page, and each page its cells lead to.

const VIEWS = [
  { at: 'Brain', nav: 'nav-brain' }, { at: 'Brain, SwarmAI', nav: 'nav-brain', then: 'cell-SwarmAI', also: 'brain-more-agent' },
  { at: 'Brain, General', nav: 'nav-brain', then: 'cell-:general' }, { at: 'Memory', nav: 'nav-brain', then: 'cell-:memory' },
  { at: 'Context Files', nav: 'nav-brain', then: 'cell-:files' },
  { at: 'Library', nav: 'nav-brain', then: 'cell-:library' }, { at: 'Is it getting better', nav: 'nav-brain', then: 'cell-:better' },
];

for (const view of VIEWS) {
  // @small: whether the page fits is a question of the window's size
  test(`${view.at}: every view keeps its content inside the page`, { tag: ['@start:home', '@small'] }, async ({ page }) => {
    await expectPageFits(page, view);
  });
}
