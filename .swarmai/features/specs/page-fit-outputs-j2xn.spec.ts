import { test, type Page } from '@playwright/test';
import { expectPageFits, json, LONG_ASK, LONG_PATH, now, TOKEN } from './page-fit-helpers';

// Outputs: titles that are long or have no break in them, a deck being revised, and twenty
// repositories with long names by folder (their chips were squeezed to three letters).

const LOCATIONS = [
  { key: 'swarmws', label: 'SwarmWS', kind: 'default', path: '' },
  ...Array.from({ length: 20 }, (_, i) => ({
    key: `r_${String(i).padStart(12, '0')}`, label: `ExampleAutonomyFactoryDomainKnowledgeRepository${i}`,
    kind: 'repo', path: `/Users/someone/Desktop/repos/ExampleAutonomyFactoryDomainKnowledgeRepository${i}`,
  })),
];
// outputs: a file with a title without a break, a long one, one of many files, a deck being revised
const OUTPUT_TITLES = [TOKEN, LONG_ASK, null];
const OUTPUTS = Array.from({ length: 40 }, (_, i) => ({ path: `Knowledge/Reports/a-very-long-folder-name-${i % 9}/${LONG_PATH.split('/').pop()}-${i}.md`,
  role: 'Deliverables', kind: 'content', lastTouched: now, displayLabel: '', starred: i === 1, title: OUTPUT_TITLES[i % 3] }));
const WORKS = { skipped: 0, works: [{ path: 'Projects/x/assets/deck', in_workspace: true, kind: 'deck', title: LONG_ASK, brain: TOKEN, slide_count: 31, current: 'v004', latest: 'v004',
  status: 'ok', updated: now, open: { scope: ['a', 'b'], note: LONG_ASK, at: now }, versions: [], thumbnail: null, main_output: null, in_progress: true }] };

async function stubOutputs(page: Page) {
  await page.route((u) => u.pathname.endsWith('/api/artifacts/products'), (r) => json(r, OUTPUTS));
  await page.route((u) => u.pathname.endsWith('/api/pollinate/works'), (r) => json(r, WORKS));
  await page.route((u) => u.pathname.endsWith('/api/workspace/locations'), (r) => json(r, LOCATIONS));
}

const VIEWS = [
  { at: 'Outputs', nav: 'nav-outputs' },
  { at: 'Outputs, decks and videos', nav: 'nav-outputs', then: 'outputs-kind-deck' },
  { at: 'Outputs, by folder', nav: 'nav-outputs', then: 'outputs-kind-folders' },
];

for (const view of VIEWS) {
  // @small: whether the page fits is a question of the window's size
  test(`${view.at}: every view keeps its content inside the page`, { tag: ['@start:home', '@small'] }, async ({ page }) => {
    await stubOutputs(page);
    await expectPageFits(page, view);
  });
}
