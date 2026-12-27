/** Products and works in the shape the backend returns them (routers/artifacts.ProductResponse,
 *  core/pollinate_works.work_row and work_view, through the service's own mapping). */
import { workToCamel, type PollinateWork, type PollinateWorkView } from '../../../../services/pollinate';
import type { Product } from '../../../../services/radar';

// noon, local time: the day headings are the reader's own days
export const NOW = new Date(2026, 11, 27, 12, 0).getTime();
export const daysAgo = (d: number) => new Date(NOW - d * 86_400_000).toISOString();
export const RUN = 'so_0123456789ab';

export const prod = (path: string, days: number, extra: Partial<Product> = {}): Product => ({
  path, role: 'Deliverables', kind: 'content', gitignored: false, firstProduced: daysAgo(days), lastTouched: daysAgo(days),
  displayLabel: path.slice(path.lastIndexOf('/') + 1), starred: false, title: null, ...extra,
});

const NAV = 'Projects/AIDLC/deliverables/2026-12-26-nav';
export const ROWS: Product[] = [
  prod('Knowledge/Reports/weekly.md', 0, { title: 'The weekly report' }),
  prod(`Knowledge/JobResults/${RUN}/scan.md`, 0.1),
  prod(`${NAV}/index.html`, 1), prod(`${NAV}/page-1.png`, 1), prod(`${NAV}/page-2.png`, 1),
  prod('Knowledge/Library/2026-08-20-old-flagship.pdf', 40, { starred: true }),
  prod('Projects/SwarmAI/2-understanding/TECH.md', 3, { role: 'Knowledge', starred: true }),
  prod('Projects/SwarmAI/.artifacts/runs/run_1/REPORT.md', 1, { role: 'Pipeline', displayLabel: 'Fix the data root' }),
];

const version = (id: string, extra: Record<string, unknown> = {}) => ({ id, by: 'agent', status: 'ok', at: daysAgo(1), scope: [], base: null, note: null, found_on_disk: false, session: null, ...extra });
export const DECK_DIR = 'Projects/AIDLC/assets/deck';
/** a deck with an open revision */
export const DECK: PollinateWork = workToCamel({
  path: DECK_DIR, in_workspace: true, kind: 'deck', title: 'AIDLC roadmap', brain: 'AIDLC', style: null, width: 1920, height: 1080, slide_count: 31,
  current: 'v004', latest: 'v005', status: 'failed', updated: daysAgo(0.2), in_progress: true, progress: null, session: null,
  open: { scope: ['s-7f3a', 's-91c0'], remove: [], add: 0, note: 'titles on one line', at: daysAgo(0.2), base: 'v004', session: 'chat-deck' },
  versions: [version('v001', { by: 'user' }), version('v003-user', { by: 'user', found_on_disk: true }), version('v004'), version('v005', { status: 'failed' })],
  thumbnail: `${DECK_DIR}/out/slides/01-s-1.png`, main_output: `${DECK_DIR}/out/deck.html`, duration_s: null, scene_count: null,
});
/** a video at its scenes: nothing to open yet */
export const FILM: PollinateWork = workToCamel({
  path: 'Services/x/beyond', in_workspace: true, kind: 'video', title: 'Beyond AI', brain: 'General', slide_count: null, current: null, latest: null, status: null,
  updated: daysAgo(0.3), open: null, versions: [], thumbnail: null, main_output: null, duration_s: null, scene_count: 22, in_progress: true,
  progress: { stage: 'scenes', scenes: 22, framed: 14 }, session: 'chat-film',
});
export const POSTER: PollinateWork = workToCamel({
  path: 'Knowledge/Pollinate/day30', in_workspace: true, kind: 'poster', title: 'Day 30', brain: 'General', slide_count: null, current: 'v003', latest: 'v003', status: 'ok',
  updated: daysAgo(2), open: null, versions: [version('v003')], thumbnail: 'Knowledge/Pollinate/day30/out/poster.png', main_output: 'Knowledge/Pollinate/day30/out/poster.png',
  duration_s: null, scene_count: null, in_progress: false, progress: null, session: null,
});

export const DECK_VIEW: PollinateWorkView = {
  work: DECK,
  versions: DECK.versions.map((x) => ({ ...x, guardOk: x.id === 'v005' ? false : null, failCounts: (x.id === 'v005' ? { nowrap: 2 } : {}) as Record<string, number> })),
  findings: [{ check: 'nowrap', level: 'fail', slide: 's-7f3a', msg: 'wraps', carried: false }, { check: 'font_floor', level: 'warn', slide: 's-1', msg: 'small', carried: true }],
  guard: { ok: false, violations: [{ slide: 's-4e2d', kind: 'modified', detail: 'page 9 changed' }] },
  brief: '# Brief\nWho: ACME leadership\nThesis: one line',
  outputs: [{ path: `${DECK_DIR}/out/deck.html`, name: 'deck.html', bytes: 2_400_000, files: null }, { path: null, name: 'slides', bytes: null, files: 31 }],
  slides: [{ n: 1, id: 's-1', image: `${DECK_DIR}/out/slides/01-s-1.png`, changed: false }, { n: 2, id: 's-7f3a', image: `${DECK_DIR}/out/slides/02-s-7f3a.png`, changed: true }],
  scenes: [], session: 'chat-deck',
};
