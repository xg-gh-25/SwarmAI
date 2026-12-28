/**
 * DDD Brain Hub service — read-only client for the Brain Hub lens.
 *
 * Wraps GET /api/ddd/brains (Gallery) and GET /api/ddd/brains/{name} (Brain view).
 * The backend already emits camelCase, so this is a thin typed client — no
 * snake→camel conversion needed (unlike workspace.ts).
 *
 * Everything here is a live read projection. No external actions.
 */
import { useQuery, type QueryClient } from '@tanstack/react-query';
import api from './api';

// ── Types (mirror routers/ddd_brain.py response shapes) ──────────────────────

export type SectionKey =
  | 'identity' | 'knowledge' | 'gates'
  | 'capabilities' | 'delivery' | 'refresher';

export interface BrainHealth {
  /** count of this project's Need-You items (attention_authority), all sources */
  pending: number;
  /** a pipeline run of this project is in progress (its runs, last 30 days) */
  liveRun: boolean;
  /** human "N ago" of this project's newest landed run in the last 30 days, "--" when none */
  lastChangeRelative: string;
}

/** DETAIL-view health metrics (design 2026-08-04). Distinct from the gallery
 *  BrainHealth above — this is the richer per-open block the run-1 backend added
 *  to GET /ddd/brains/{name} (_brain_detail). Each field is an ADMISSION-passing
 *  metric (owner action + live/read, never a frozen verdict). The section trust
 *  score was removed: nothing produced it any more. */
export interface DetailHealth {
  /** same count as `pending`: this project's Need-You items awaiting a human
   *  decision. Always present. */
  escalationPending: number;
  /** recall benchmark — SHOWN BUT EXPERIMENTAL (no cheap per-DDD metric yet):
   *  value is null today; typed number|null so a future score fits without a
   *  breaking change. `experimental` gates the UI chip. */
  recall: { value: number | null; experimental: boolean };
  /** "is it growing?" — how many units CDF wrote into this DDD in the last 30 days
   *  (counted in the CDF write journal). A sedimentation signal, not a size. Present
   *  (0 with no journal yet); OPTIONAL in the type only for pre-deploy daemon skew. */
  recentActivity?: number;
}

export interface BrainSummary {
  name: string;
  kind: string;
  sectionsPresent: Record<SectionKey, boolean>;
  lifecycleStage: 'CREATE' | 'GROW' | 'REVIEW' | 'DISTRIBUTE';
  /** Setup (s_project-manager P0..P6): 'setting-up' from create_project until the P6
   *  gate records 'ready'. null/absent = no record (an older Brain) — never "being born". */
  setupState?: 'setting-up' | 'ready' | null;
  /** While setting up: checks done (PASS + N/A) of all, from the last P6 --record.
   *  null/absent = no P6 run recorded yet, or not setting up. */
  setupProgress?: { done: number; total: number; next?: string | null } | null;
  /** While setting up: how many learned units Cognitive Distillation holds until the setup
   *  is finished (then written). null/absent = not setting up, or not known. */
  setupParked?: number | null;
  /** project-agent.yaml: 'ready', or 'invalid' (it has problems; the agent fixes
   *  them); null/absent = no file (or an old daemon). */
  projectAgentStatus?: 'ready' | 'invalid' | null;
  /** health.pending split by source: escalation | paused_run | job | …. */
  pendingBySource?: Record<string, number>;
  health: BrainHealth;
  /** 7-type histogram for the compact card's 3-layer ontology bar. Rides the
   *  gallery's existing single parse (zero extra glob). OPTIONAL for daemon skew:
   *  an old daemon omits it → the compact bar just doesn't render. */
  typeCounts?: Record<EntryType, number>;
  /** One-line "what this DDD is" briefing for the gallery card (item 2, run_3d371424).
   *  Backend reads it straight from each project's aim.json `description` (ZERO extra
   *  scan). OPTIONAL for daemon-skew: an old daemon / a brain without a description in
   *  aim.json omits it → the card simply renders no briefing line. */
  description?: string;
  /** CDF writes into this DDD in the last 30 days (the Hub's LEARNED total).
   *  OPTIONAL for daemon skew: an old daemon omits it and the Hub shows UNKNOWN. */
  recentActivity?: number;
  /** entries CDF wrote into this Brain in the last 7 days (core/brain_knowledge).
   *  OPTIONAL for daemon skew: absent on an old daemon or when the count failed. */
  learnedWeek?: number;
}

export interface SectionMember {
  path: string;      // project-relative
  gitStatus: string; // clean | modified | untracked | added | deleted | renamed | conflicting
  /** ② knowledge members ONLY (the 4 DDD-doc hero cards, run_a607f2b0): human
   *  "N ago" of the file's FILESYSTEM mtime (not git — works for gitignored
   *  projects), computed live. OPTIONAL by design: other sections omit it, and a
   *  pre-deploy daemon omits it everywhere — consumers MUST guard (undefined →
   *  render nothing), same contract as BrainDetail.health. */
  mtime?: string;
  /** ② knowledge members ONLY: this doc's own entry count (per-file, not the
   *  project total). OPTIONAL — same daemon-skew guard as mtime. */
  entryCount?: number;
}

export type EntryType =
  | 'guideline' | 'pitfall' | 'decision' | 'model'
  | 'process' | 'principle' | 'correction';

export interface KnowledgeEntry {
  title: string;
  entryType: EntryType;
  section: string;
  source: string;
  file: string;
}

export interface BrainSection {
  key: SectionKey;
  num: string;          // circled number ①..⑥
  label: string;
  ownGovern: 'OWN' | 'GOVERN';
  curator: string;
  members: SectionMember[];
  entries: KnowledgeEntry[];   // populated for ② knowledge only
  /** R31: an empty section (esp. ③Gates) is COMPLETE, not degraded */
  completeNotBroken: boolean;
}

export interface BrainDetail {
  name: string;
  kind: string;
  sections: BrainSection[];
  /** hasCodeIntel — true iff a code_intel.db exists on disk for this brain (a
   *  live PRESENCE check, NOT gated on kind: all DDDs resolve to kind='knowledge').
   *  The CodeIntel nav entry + View-code-graph button gate on THIS, never on kind.
   *  OPTIONAL by design (daemon skew): an old daemon omits it — consumers MUST
   *  treat `undefined` as false (`detail.hasCodeIntel === true` / `?? false`). */
  hasCodeIntel?: boolean;
  /** hasSpecs — true iff the brain has a survey.json (its repos were surveyed). The
   *  Repo documents disclosure renders only then. OPTIONAL (daemon skew): treat
   *  `undefined` as false. */
  hasSpecs?: boolean;
  /** DETAIL-view health metrics (design 2026-08-04, run-1 backend). OPTIONAL by
   *  design (daemon skew): a pre-deploy daemon omits it — consumers MUST guard
   *  (`detail.health` undefined → render nothing), same as hasCodeIntel. */
  health?: DetailHealth;
  /** ⑤ Project Agent definition (project-agent.yaml), generated at Brain creation
   *  from the DDD and kept current by the agent; nothing in it is confirmed. null =
   *  none yet; undefined = an old daemon that does not send it. */
  projectAgent?: ProjectAgent | null;
  /** Need You items split by source (same as BrainSummary.pendingBySource). */
  pendingBySource?: Record<string, number>;
  /** Setup state (same as BrainSummary.setupState): 'setting-up' shows Continue setup. */
  setupState?: 'setting-up' | 'ready' | null;
}

/** A setup / validations row: a command its source file declares, run in `cwd`
 *  (repo-relative; empty = the repo root) of `repo`. */
export interface AgentCommand { id?: string; command: string; source: string; repo?: string; cwd?: string }

/** One work mode of a Project Agent (schema 2). */
export interface AgentMode {
  id: string;
  when: string;
  repos: string[];
  setup: AgentCommand[];
  validations: AgentCommand[];
  skills: string[];
  gates: string[];
}

/** One of a Brain's policies: a DDD entry CDF recorded as resting on the person's words
 *  (core/project_agent_ddd.policies). `text` is the whole entry, plain; `path` the file
 *  relative to the Brain, `line` where the entry starts. */
export interface AgentPolicy { text: string; path: string; line: number }

/** A Brain's Project Agent as the Brain Hub shows it (core/project_agent.load_project_agent):
 *  how a Hive run does the Brain's work (design 2026-11-01-project-agent-simple), with what
 *  the Brain is and its policies read from its DDD (design 2026-12-01-project-agent-from-ddd). */
export interface ProjectAgent {
  path: string;
  schema?: number;
  /** what the Brain is: the "What this DDD is" section of its AGENTS.md, one line */
  identity?: string;
  /** the person's standing requirements for this Brain, from its DDD; every chat,
   *  reviewer and Hive task for the Brain gets them (absent where not asked for) */
  policies?: AgentPolicy[];
  /** the product's, the same for every Brain: what a Hive run never does (the person's) */
  reservedForHuman?: string[];
  /** the person's own names for this Brain */
  aliases?: string[];
  gates?: string[];
  repos?: string[];
  modes?: AgentMode[];
  defaultMode?: string;
  validations?: AgentCommand[];
  /** sha256 over the definition, the skills its modes use and the Brain's gates: what
   *  a dispatch records */
  revision?: string | null;
  problems: string[];
}

// ── What the Brain learned (design 2026-10-30-brain-change-feed) ─────────────

/** The three layers of the seven knowledge types, most important first. */
export type KnowledgeLayer = 'meta' | 'cognitive' | 'operational';

/** One entry CDF wrote into a Brain's files. All text is plain (render as text). */
export interface KnowledgeItem {
  /** governed-edit anchor; what a withdrawal names. null: its marker names another entry too */
  anchor: string | null;
  unit_id: string;
  /** file name ('TECH.md', 'general-knowledge.md') and its workspace-relative path */
  doc: string;
  path: string;
  section: string;
  /** one of the seven types */
  type: string;
  layer?: KnowledgeLayer;
  title: string;
  /** the entry without its marker comments, whole */
  text: string;
  /** when CDF wrote it; null = unknown (shown only under "all", last) */
  written_at: string | null;
  /** true: the write record is gone, `written_at` is when it was collected */
  collected: boolean;
  /** S1..S7 lane and its reference (a session, a run); null = record expired */
  source: string | null;
  source_ref: string | null;
  /** title of the entry this one adds to, when that entry is still in a file */
  adds_to: string | null;
}

export interface WithdrawnItem {
  path: string; doc: string; at: string; reason: string; title: string; type: string;
  written_at: string | null; source: string | null;
  /** 'agent' when the agent carried out the person's withdrawal on their words of a turn */
  carried_by?: string | null;
  /** the person's words the agent withdrew it on (with carried_by) */
  said?: string | null;
}

export type KnowledgeRange = 'week' | 'month' | 'all';

export interface BrainKnowledge {
  brain: string;
  since: KnowledgeRange;
  layers: { layer: KnowledgeLayer; items: KnowledgeItem[] }[];
  /** entries written in the last 7 days / in all, of the entries in the files now */
  counts: { week: number; all: number; /** still in the files, a later one took their place */ replaced?: number };
  /** what the person withdrew from this Brain */
  withdrawn: { count: number; items: WithdrawnItem[] };
}

// ── Distribute tab (Run 3) ────────────────────────────────────────────────────

/** A DDD's live distribution state — its last output and its freshness. No stored
 *  metric; the destination is named in chat each time, never declared in the Brain. */
export interface DistributionState {
  has_output: boolean;                   // a distribute output exists under .artifacts/
  output_path: string | null;            // the .artifacts/<name> stem
  last_distribute_time: string | null;   // ISO, from output dir mtime (display-only)
  /** TRISTATE: true = knowledge changed since last distribute; false = up to date;
   *  null = freshness UNKNOWN (the output dir isn't git-committed, so there's no
   *  reliable commit anchor to compare against — never assert a confident boolean). */
  source_changed_since: boolean | null;
}

/** The built-in General Brain on the Hub (design 2026-10-29-default-brains-and-project-
 *  agent-standard §3): not a Projects/ DDD, so it is never in `brains`. `library`: the
 *  Markdown it takes to a Hive; `shadowed`: a Projects/ Brain carries its name. */
export interface GeneralBrain {
  name: string;
  description: string | null;
  library: { files: number; bytes: number };
  projectAgentStatus: 'ready' | 'invalid' | null;
  shadowed: boolean;
  /** entries CDF wrote into Knowledge/Library in the last 7 days (absent: old daemon) */
  learnedWeek?: number;
  /** entries CDF wrote there that are in its files now (absent: old daemon) */
  entries?: number;
}

export interface BrainsList {
  brains: BrainSummary[]; pinned: string[]; general: GeneralBrain | null;
  /** the backend answered from its last result and reads a new one now */
  refreshing: boolean;
}

/** Gallery + Welcome Top-N need BOTH the summaries AND the pinned order (SwarmAI
 *  first + focus projects, existence-guarded, from the backend registry), and the Hub
 *  the built-in General Brain. One round-trip: `pinned` and `general` are sibling
 *  fields on /ddd/brains (an older daemon has no `general`: null). */
let changed = false;
/** The person changed a Brain's knowledge: the list is read again, and not from what the backend
 *  read before it. */
export function brainsChanged(qc: QueryClient): void {
  changed = true;
  void qc.invalidateQueries({ queryKey: brainsWithPinnedQuery().queryKey });
}

export async function getBrainsWithPinned(): Promise<BrainsList> {
  const fresh = changed;
  const resp = await api.get<{ brains: BrainSummary[]; pinned?: string[]; general?: GeneralBrain | null; refreshing?: boolean }>('/ddd/brains', fresh ? { params: { fresh: true } } : undefined);
  if (fresh) changed = false;       // answered: one that failed asks for it again
  return { brains: resp.data.brains ?? [], pinned: resp.data.pinned ?? [], general: resp.data.general ?? null,
    refreshing: resp.data.refreshing === true };
}

/** GET /api/ddd/brains/{name} — Brain view: six-section breakdown. */
export async function getBrainDetail(name: string): Promise<BrainDetail> {
  const resp = await api.get<BrainDetail>(`/ddd/brains/${encodeURIComponent(name)}`);
  return resp.data;
}

/** A local repository a Brain reads into its code graph (design
 *  2026-10-29-code-intel-auto D1): declared on this machine with `bind --local`
 *  (an agent, or New Brain through it), owned at once, listed here with a Remove. */
export interface LocalRoot {
  path: string;
  state: 'confirmed';
  source?: string | null;        // 'agent' | 'new-brain' | 'migrated'
  addedAt?: string | null;
  graphBuilt: boolean;
}

/** GET /api/ddd/brains/{name}/local-roots */
export async function getLocalRoots(brain: string): Promise<LocalRoot[]> {
  const resp = await api.get<{ localRoots: LocalRoot[] }>(`/ddd/brains/${encodeURIComponent(brain)}/local-roots`);
  return resp.data.localRoots ?? [];
}

/** POST …/local-roots/remove — stop reading the repository into this Brain. The
 *  route takes a JSON write only. */
export async function removeLocalRoot(brain: string, path: string): Promise<LocalRoot[]> {
  const resp = await api.post<{ localRoots: LocalRoot[] }>(
    `/ddd/brains/${encodeURIComponent(brain)}/local-roots/remove`, { path },
    { headers: { 'Content-Type': 'application/json' } });
  return resp.data.localRoots ?? [];
}

/** The role New Brain gives a local path (design 2026-10-29-code-intel-auto D2):
 *  `roots` are the git work-tree tops to bind with `bind --local` for GOVERN. */
export interface StarterKind {
  path: string;
  role: 'GOVERN' | 'DISTILL' | 'SHELF';
  why: string;
  roots: string[];
}

/** GET /api/ddd/starter-kind?path= — read-only. */
export async function getStarterKind(path: string): Promise<StarterKind> {
  const resp = await api.get<StarterKind>('/ddd/starter-kind', { params: { path } });
  return resp.data;
}

/** GET /api/ddd/runner-agent — the Runner Agent (null when it is not there). */
export async function getRunnerAgent(): Promise<ProjectAgent | null> {
  const resp = await api.get<{ projectAgent: ProjectAgent | null }>('/ddd/runner-agent');
  return resp.data.projectAgent ?? null;
}

/** One repo document in a brain's survey (design 2026-10-27 §5.3). Tier 1 = read
 *  first (README, architecture, docs the README links to); 2 = design records and
 *  ADRs; 3 = contributing / security / changelog and much-linked docs; 4 = the rest.
 *  `flags` is set when the document reads like a prompt injection or holds a secret
 *  pattern: show it, it is still repo content to treat as data. */
export interface SpecDoc {
  path: string;
  tier: 1 | 2 | 3 | 4;
  signals: string[];
  flags?: string[] | null;
}

export interface SpecRepo {
  repo: string;
  head: string | null;
  docs: SpecDoc[];
  api_contracts: { path: string; format: string; items: number }[];
}

export interface BrainSpecs {
  available: boolean;
  generated_at?: string;
  repos: SpecRepo[];
}

/** GET /api/ddd/brains/{name}/specs — the brain's repo documents by tier (no text). */
export async function getBrainSpecs(name: string): Promise<BrainSpecs> {
  const resp = await api.get<BrainSpecs>(`/ddd/brains/${encodeURIComponent(name)}/specs`);
  return resp.data;
}

/** GET /api/ddd/brains/{name}/specs/doc — one repo document's text. The backend
 *  re-confines the path to the repo the brain owns; never pass it anything else. */
export async function getBrainSpecDoc(name: string, repo: string, path: string): Promise<string> {
  const resp = await api.get<{ text: string }>(
    `/ddd/brains/${encodeURIComponent(name)}/specs/doc`, { params: { repo, path } });
  return resp.data.text ?? '';
}

/** One entry as the Brain page's search and its week answer it (backend core/brain_find):
 *  whole, its text without the title. Plain text; bold and code as in Markdown. */
export interface BrainHit {
  title: string;
  text: string;
  /** one of the seven types, or '' for a paragraph of a document */
  type: string;
  store: 'brain' | 'memory' | 'corrections' | 'library' | 'repository' | 'code';
  /** the Brain that holds it; null for the stores that belong to none */
  brain: string | null;
  doc: string;
  section: string;
  /** workspace-relative; null for what is not a file of the workspace (a mounted folder, code) */
  path: string | null;
  line: number | null;
  date: string | null;
  archived: boolean;
  /** what a withdrawal names; null: it cannot be withdrawn on its own */
  anchor: string | null;
}

/** `unread`: the stores that could not be searched */
export interface BrainSearch { query: string; items: BrainHit[]; unread: string[] }

/** GET /ddd/brain/search?q= — everything Swarm knows, or with `brain` what that Brain holds. */
export async function searchBrains(q: string, brain?: string): Promise<BrainSearch> {
  return (await api.get<BrainSearch>('/ddd/brain/search', { params: { q, ...(brain ? { brain } : {}) } })).data;
}

/** The decisions and corrections of the last seven days, newest first. */
export interface BrainRecent { decisions: BrainHit[]; corrections: BrainHit[] }

/** GET /ddd/brain/recent */
export async function getBrainRecent(): Promise<BrainRecent> {
  const { data } = await api.get<Partial<BrainRecent>>('/ddd/brain/recent');
  return { decisions: data.decisions ?? [], corrections: data.corrections ?? [] };
}

/** One Brain's last decisions, whenever made, and the entries each document got this week. */
export interface OneBrainRecent { decisions: BrainHit[]; week_by_doc: Record<string, number> }

/** GET /ddd/brain/recent?brain= */
export async function getOneBrainRecent(brain: string): Promise<OneBrainRecent> {
  const { data } = await api.get<Partial<OneBrainRecent>>('/ddd/brain/recent', { params: { brain } });
  return { decisions: data.decisions ?? [], week_by_doc: data.week_by_doc ?? {} };
}

/** GET /api/ddd/brains/{name}/knowledge — what the Brain learned in the range. */
export async function getBrainKnowledge(name: string, since: KnowledgeRange): Promise<BrainKnowledge> {
  const resp = await api.get<BrainKnowledge>(`/ddd/brains/${encodeURIComponent(name)}/knowledge`, { params: { since } });
  return resp.data;
}

/** GET /ddd/brains/{name}/eval (core/brain_eval): is the Brain's knowledge healthy, and
 *  was it used. Keys are the backend's (snake_case). A rate below the minimum sample is
 *  null with its count; a store that could not be read is null, never 0. */
export interface BrainEvalCited { id: string; head: string; rel: string; line: number }
export interface BrainEvalReport {
  project: string; computed_at: string; window_days: number;
  health: {
    target: number; min_sample: number; rate: number | null; scored: number | null; since: string | null;
    counts: { useful: number; weak: number; withdraw: number } | null;
    entries: number | null;
    duplicates: { groups: number; extra: number; shown: { head: string; places: { rel: string; line: number }[] }[] } | null;
  };
  used: {
    min_sample: number; runs: number; citing: number; rate: number | null; since: string | null;
    shown: { run_id: string; created_at: string | null; requirement: string; cited: BrainEvalCited[]; other_refs: number }[];
    missed: { unit_id: string; run_id: string; at: string; title: string }[] | null; missed_total: number | null;
    written_used: { rate: number | null; mature_written: number; mature_used: number; young_written: number; window_days: number } | null;
  };
}

export async function getBrainEval(name: string): Promise<BrainEvalReport> {
  const resp = await api.get<BrainEvalReport>(`/ddd/brains/${encodeURIComponent(name)}/eval`);
  return resp.data;
}

/** GET …/distribution — the last output and its freshness (read-only). */
export async function getDistribution(name: string): Promise<DistributionState> {
  const resp = await api.get<DistributionState>(
    `/ddd/brains/${encodeURIComponent(name)}/distribution`,
  );
  return resp.data;
}

// ── React Query hooks (run_cfb460ac) ───────────────────────────────────────────
// Brain Hub used raw api.get().then() in useEffect, so switching Overview↔Browse↔
// Review or re-opening the same brain refetched every time (the slow-reopen). These
// useQuery hooks cache per brain name (staleTime 30s) so a re-open inside the window
// is served from cache — 0 network calls.
// `enabled: !!name` so a null/empty name never fires. All three share the same
// caching contract; the underlying fetchers above stay usable for non-React callers.

const BRAIN_STALE_MS = 30_000;

/** Cached GET /ddd/brains — the Gallery summaries + pinned order. Re-opening the
 *  overlay within the window is instant (the aggregate scan is the ~4s cold cost). */
export function useBrainsWithPinned() {
  return useQuery<BrainsList>({ ...brainsWithPinnedQuery(), refetchInterval: brainsBehind });
}

/** The options of the Gallery query — also what the Brain Hub nav item prefetches. */
export function brainsWithPinnedQuery() {
  return { queryKey: ['brains-with-pinned'] as const, queryFn: getBrainsWithPinned, staleTime: BRAIN_STALE_MS };
}

/** While the backend reads the list again behind its last answer, the page asks once more. */
const BEHIND_POLL_MS = 2_000;
export function brainsBehind(q: { state: { data?: BrainsList } }): number | false {
  return q.state.data?.refreshing ? BEHIND_POLL_MS : false;
}

/** Cached GET /ddd/runner-agent — the Runner Agent (the General Brain's Project Agent). */
export function useRunnerAgent(enabled = true) {
  return useQuery<ProjectAgent | null>({
    queryKey: ['runner-agent'],
    queryFn: getRunnerAgent,
    enabled,
    staleTime: BRAIN_STALE_MS,
  });
}

/** Cached GET /ddd/brains/{name} — the six-section detail. */
export function useBrainDetail(name: string | null) {
  return useQuery<BrainDetail>({
    queryKey: ['brain-detail', name],
    queryFn: () => getBrainDetail(name as string),
    enabled: !!name,
    staleTime: BRAIN_STALE_MS,
  });
}

/** Cached GET /ddd/brains/{name}/specs — fetched only when `enabled` (the
 *  disclosure is open). */
export function useBrainSpecs(name: string, enabled: boolean) {
  return useQuery<BrainSpecs>({
    queryKey: ['brain-specs', name],
    queryFn: () => getBrainSpecs(name),
    enabled: enabled && !!name,
    staleTime: BRAIN_STALE_MS,
  });
}

/** Cached GET /ddd/brains/{name}/specs/doc — one repo document's text. */
export function useBrainSpecDoc(name: string, repo: string, path: string) {
  return useQuery<string>({
    queryKey: ['brain-spec-doc', name, repo, path],
    queryFn: () => getBrainSpecDoc(name, repo, path),
    staleTime: BRAIN_STALE_MS,
  });
}

/** Cached GET /ddd/brains/{name}/knowledge — one query per Brain and range. */
export function useBrainKnowledge(name: string | null, since: KnowledgeRange = 'week') {
  return useQuery<BrainKnowledge>({
    queryKey: ['brain-knowledge', name, since],
    queryFn: () => getBrainKnowledge(name as string, since),
    enabled: !!name,
    staleTime: BRAIN_STALE_MS,
  });
}

/** Cached GET /ddd/brains/{name}/eval (the backend keeps a snapshot too). */
export function useBrainEval(name: string | null) {
  return useQuery<BrainEvalReport>({
    queryKey: ['brain-eval', name],
    queryFn: () => getBrainEval(name as string),
    enabled: !!name,
    staleTime: BRAIN_STALE_MS,
  });
}

/** Cached GET /ddd/brains/{name}/distribution — the last output and its freshness. */
export function useDistribution(name: string | null) {
  return useQuery<DistributionState>({
    queryKey: ['brain-distribution', name],
    queryFn: () => getDistribution(name as string),
    enabled: !!name,
    staleTime: BRAIN_STALE_MS,
  });
}
