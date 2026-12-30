/** The Bots page's tests share this: the services answered in memory (every method a spy),
 *  and a page opened on what a test needs. Queries, the roster and the pages are the real ones. */
import { vi } from 'vitest';
import { act, render } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { inboxService, type ItemOut, type LaneName, type TargetOut } from '../../../services/inbox';
import { botsService, type BotDetail, type BotReport, type RosterRow, type WakeRecord } from '../../../services/bots';
import { inboxAutoService, type AutoOut } from '../../../botPlugins/inbox/auto';
import { groupsService, type GroupOut } from '../../../botPlugins/inbox/queries';
import { jobsService, type JobRosterRow } from '../../../services/jobs';
import { reviewService } from '../../../botPlugins/review/api';
import { trendsService } from '../../../botPlugins/signals/trends';
import { BotsContent } from '../BotsContent';
import { forgetEdits } from '../kit';
import { forgetRuns } from '../JobsPage';
import pageFixture from '../../layout/__fixtures__/bot-page.json';
import historyFixture from '../../layout/__fixtures__/bot-history.json';

type Spies<S> = { [K in keyof S]: ReturnType<typeof vi.fn> };
function spies<S extends object>(service: S): Spies<S> {
  const out: Record<string, unknown> = {};
  for (const k of Object.keys(service)) out[k] = vi.spyOn(service as Record<string, () => Promise<unknown>>, k).mockResolvedValue(undefined);
  return out as Spies<S>;
}

const now = () => new Date().toISOString();
export const inDays = (n: number) => {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};
export const item = (id: string, over: Partial<ItemOut> = {}): ItemOut => ({
  id, lane: 'reply', state: 'open', source_id: 'slack-1', source_kind: 'slack', channel_label: 'Slack',
  author: `Person ${id}`, author_id: `u_${id}`, account_name: '', author_role: '', where: 'Slack DM', received_at: now(),
  ask: `Ask of ${id}`, ask_sub: '', excerpt: `Message of ${id}`, url: `https://x.example/${id}`,
  needs_action: false, due: null, thread_count: 1, when: '', batch: '', confidence: null, ...over });
export const due = (id: string, days: number, over: Partial<ItemOut> = {}) => item(id, { lane: 'aware', needs_action: true, due: inDays(days),
  when: days < 0 ? 'late' : days <= 7 ? 'week' : 'later', ...over });
/** The plugin the backend says draws the Bots of these ids. */
const DRAWN: Record<string, string> = { inbox: 'inbox', github: 'github', signals: 'signals', xiaohongshu: 'publishing' };
export const row = (id: string, over: Partial<RosterRow> = {}): RosterRow => ({
  id, name: id, kind: 'bot', group: 'work', status: 'online', status_reason: '', status_code: 'online', status_params: {},
  attention_count: 0, last_wake_at: null, waits: {}, fresh: 0, plugin: DRAWN[id] ?? '', ...over });
/** Who a reply to an item reaches: as its draft kept it, and as the source says. */
export const reaches = (id: string, over: Partial<TargetOut> = {}): TargetOut => ({
  label: `DM · ${id}`, recipients: [id], public: false, flags: [], target_sha: `sha-${id}`, can_send: true, ...over });
const PAGE = pageFixture as unknown as BotDetail;
export const HISTORY = historyFixture as unknown as { wakes: WakeRecord[]; report: BotReport['report']; lines: BotReport['lines'] };
export const detail = (id: string, over: Partial<BotDetail> = {}): BotDetail => ({ ...PAGE, id, name: id, status: 'online', status_code: 'online',
  status_params: {}, summary: { ...PAGE.summary, open_escalations: [], open_items: [] }, proposals: [],
  open_loops: { promised: [], waiting: [] }, ...over });
export const job = (id: string, over: Partial<JobRosterRow> = {}): JobRosterRow => ({ id, name: `Job ${id}`, consecutiveFailures: 0, enabled: true,
  lastRun: '2026-12-25T01:00:00Z', lastError: null, schedule: '0 1 * * *', lastStatus: 'success', type: 'agent_task',
  source: 'user', totalRuns: 3, ...over });

export const noAuto = (over: Partial<AutoOut> = {}): AutoOut => ({
  settings: { mode: 'off', since: '', ask_for: [], only_some: false, only_for: [], assistants: [], brains: [], files: [], sign: true },
  outside: '', mode_now: 'off', has_directory: true, marks: { right: 0, wrong: 0 }, waiting: [], trial: [], answered: [], ...over });

export interface World {
  roster: RosterRow[];
  /** `<bot>/<lane>`: its open items; an action on one takes it out */
  items: Record<string, ItemOut[]>;
  /** what the Inbox's groups said; what was answered outside the app, back in a list once reopened */
  groups: GroupOut[];
  answered: ItemOut[];
  details: BotDetail[];
  jobs: JobRosterRow[];
  /** automatic replies; an action on one changes it */
  auto: AutoOut;
}

/** What was put away is written once its way back is over: here, as when the window closes. */
export const writeNow = () => act(async () => { window.dispatchEvent(new Event('pagehide')); });

/** The services answering *world*; what the page does with an item changes it. */
export function serve(over: Partial<World> = {}) {
  forgetEdits();
  forgetRuns();
  localStorage.clear();
  const world: World = { roster: [], items: {}, groups: [], answered: [], details: [], jobs: [], auto: noAuto(), ...over };
  const inbox = spies(inboxService);
  const bots = spies(botsService);
  const review = spies(reviewService);
  const jobs = spies(jobsService);
  const auto = spies(inboxAutoService);
  for (const read of [auto.get, auto.now, auto.mark, auto.writer]) read.mockImplementation(async () => world.auto);
  auto.save.mockImplementation(async (changes: object) => (world.auto = { ...world.auto, settings: { ...world.auto.settings, ...changes } }));
  auto.stop.mockImplementation(async (id: string) => (world.auto = { ...world.auto, waiting: world.auto.waiting.filter((r) => r.id !== id) }));
  auto.heldBack.mockResolvedValue({ at: now(), people: [], problem: '' });
  auto.takeBack.mockImplementation(async (_id: string, confirm?: boolean) => ({ done: !!confirm, text: 'x', to: 'DM · Ana', preview: '' }));
  const away = (id: string) => {
    for (const [k, list] of Object.entries(world.items)) world.items[k] = list.filter((i) => i.id !== id);
  };
  inbox.items.mockImplementation(async (lane: LaneName, bot: string, words?: string) =>
    (world.items[`${bot}/${lane}`] ?? []).filter((x) => !words || x.ask.toLowerCase().includes(words.toLowerCase())));
  // a quiet list's rows come without the message's text and link; the item itself has them
  inbox.quietItems.mockImplementation(async (lane: LaneName) => (world.items[`inbox/${lane}`] ?? []).map((x) => ({ ...x, excerpt: '', url: '' })));
  inbox.item.mockImplementation(async (id: string) => Object.values(world.items).flat().find((x) => x.id === id));
  spies(groupsService).list.mockImplementation(async () => world.groups);
  inbox.answered.mockImplementation(async () => world.answered);
  inbox.action.mockImplementation(async (id: string, action: string) => {
    away(id);
    if (action === 'reopen') world.answered = world.answered.filter((x) => x.id !== id);
    return item(id);
  });
  inbox.actMany.mockImplementation(async (ids: string[]) => {
    ids.forEach(away);
    world.groups = world.groups.filter((g) => !ids.includes(g.id));
    return ids.length;
  });
  inbox.counts.mockResolvedValue({ sends_need_you: 0, updated_at: now() });
  inbox.sources.mockResolvedValue([{ id: 'slack-1', kind: 'slack', bot: 'inbox', channel_label: 'Slack', backend: 'b', identity: 'me', interval_s: 300,
    health: 'ok', fix: '', last_error: '', detail: '', status_detail: '', enabled: true, options: {} }]);
  inbox.target.mockImplementation(async (id: string) => reaches(id));
  inbox.draft.mockImplementation(async (id: string) => ({ id: `d-${id}`, item_id: id, text: `Draft for ${id}`, note: '', created_at: now(), target: reaches(id) }));
  inbox.markShown.mockResolvedValue({});
  inbox.send.mockImplementation(async (id: string) => { away(id); return { ok: true, send: { id: 's', item_id: id, status: 'sent' } }; });
  inbox.sends.mockResolvedValue({ need_you: [], sent: [], total_7d: 0, auto_7d: 0 });
  const trends = spies(trendsService);
  trends.summary.mockResolvedValue({ generated_at: null, points: [], feeds: 0, day: '', read_from: 0, earlier: [], repositories: [], models: [] });
  inbox.availableSources.mockResolvedValue([]);
  bots.roster.mockImplementation(async () => ({ bots: world.roster, channels_readable: true }));
  bots.detail.mockImplementation(async (id: string) => {
    const d = world.details.find((x) => x.id === id);
    if (!d) throw new Error(`no such bot: ${id}`);
    return d;
  });
  bots.wakes.mockResolvedValue({ wakes: HISTORY.wakes, more: false });
  bots.report.mockResolvedValue({ report: HISTORY.report, lines: HISTORY.lines });
  review.reviewSources.mockResolvedValue([]);
  bots.templates.mockResolvedValue([]);
  jobs.fetchRoster.mockImplementation(async () => world.jobs);
  jobs.fetchJobRuns.mockResolvedValue({ jobId: '', lastOutput: null, recent: [] });
  return { world, inbox, bots, review, jobs, auto, trends };
}

type Props = Partial<Parameters<typeof BotsContent>[0]>;
export function openBots(props: Props = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const close = vi.fn();
  const onDispatch = vi.fn((_prompt: string, _opts?: { autoSend?: boolean }) => true);
  const ui = (p: Props) => <QueryClientProvider client={qc}><BotsContent close={close} onDispatch={onDispatch} {...p} /></QueryClientProvider>;
  const view = render(ui(props));
  return { qc, close, onDispatch, rerender: (p: Props) => view.rerender(ui(p)), unmount: view.unmount };
}

/** What an element says, without its icons (a glyph's name is its text). */
export const said = (el: Element | null | undefined) => {
  const copy = el?.cloneNode(true) as Element | undefined;
  copy?.querySelectorAll('.material-symbols-outlined').forEach((x) => x.remove());
  return copy?.textContent ?? '';
};
