/**
 * newBrainDispatch — pure helpers for the New Brain launcher.
 *
 * The launcher is a one-shot birth gate: it COLLECTS (name + what-it-governs +
 * starter material) and DISPATCHES a single categorized-manifest prompt into a
 * chat tab, then closes. It never reads/fetches the material and never tracks
 * progress (that runs later in chat via s_project-manager; status lives in
 * Brain Hub). These two helpers are the whole non-UI logic, kept pure so they
 * are unit-testable without React.
 *
 * Nothing on the way waits for the person (design 2026-11-01-brain-to-hive-zero-touch):
 * what the brain governs is the GOVERN items (none = a pure-knowledge brain), a name
 * left empty comes from the material (defaultBrainName), sections without evidence
 * become gaps, and the agent drafts and keeps the Project Agent itself.
 *
 * @exports classifyStarterItem, buildBrainManifest, previewSections, StarterRole,
 *          StarterItem, StarterKind, detectKind, PreviewSection, defaultBrainName
 */

/** The three roles a starter item can play — sorted BY TYPE (a rule, no LLM). */
export type StarterRole = 'GOVERN' | 'DISTILL' | 'SHELF';

/** A raw item the user dropped/pasted, before or after role assignment. */
export interface StarterItem {
  /** The literal the user provided: a URL, a local path, or pasted text. */
  value: string;
  /** Optional caller-supplied hint from the drop event (e.g. a dropped OS
   *  folder → 'folder', a dropped file → 'file'). When absent we detect from
   *  the value. */
  kind?: StarterKind;
  /** The assigned role — auto by classifyStarterItem, then user-correctable. */
  role: StarterRole;
}

/** The item's TYPE, either supplied by the drop or detected from the value. */
export type StarterKind = 'repo' | 'folder' | 'file' | 'link' | 'text';

// A remote is recognised only at the START of the value (a scheme, git@, or a known
// host): `~/src/github.com/acme/app` is a local path, not a clone URL.
const GIT_URL_RE = /^(git@|ssh:\/\/|git:\/\/)|^(https?:\/\/)?(www\.)?(github\.com|gitlab\.com|bitbucket\.org)\//i;
const URL_RE = /^(https?:\/\/|www\.)/i;
const LOCAL_PATH_RE = /^([/~]|\.{1,2}[/\\]|[a-zA-Z]:[\\/]|\\\\)/;

/** A value naming a place on this machine (POSIX, ~, ./, a Windows drive or UNC). */
export function isLocalPath(value: string): boolean {
  return LOCAL_PATH_RE.test(value.trim());
}
// A path that ends in a slash, or is a bare dir name, reads as a folder.
const FOLDER_RE = /\/$/;
// Common single-document extensions that DISTILL (read → judgment).
const DOC_EXT_RE = /\.(md|markdown|txt|pdf|docx?|rtf|html?|csv|json|ya?ml|rst|org|tex)$/i;

/**
 * Detect an item's TYPE from its raw value (used when the drop gave no hint).
 * Pure + deterministic — this is the whole "by type" rule, no content reading.
 */
export function detectKind(value: string): StarterKind {
  const v = value.trim();
  if (GIT_URL_RE.test(v)) return 'repo';
  // A URL or a local path ending in .git → a repo.
  if (/\.git\/?$/.test(v) && (URL_RE.test(v) || isLocalPath(v))) return 'repo';
  if (URL_RE.test(v)) return 'link';
  if (FOLDER_RE.test(v)) return 'folder';
  // A local-ish path (POSIX slash/~/./ OR a Windows path: backslash or C:\ drive)
  // — Gate-2 #1: without backslash awareness a Windows folder fell through to
  // 'text' (→ DISTILL), the exact "local paths" case the launcher advertises.
  const looksLikePath =
    /[/\\~]/.test(v) || v.startsWith('./') || /^[a-zA-Z]:[\\/]/.test(v);
  if (looksLikePath && DOC_EXT_RE.test(v)) return 'file';
  if (DOC_EXT_RE.test(v)) return 'file';
  // A path with no doc extension and no trailing slash: if it has slashes it's a
  // local path we can't prove is a file → treat as folder (SHELF, the safe default).
  if (looksLikePath) return 'folder';
  // Anything else — a phrase, a note — is pasted text.
  return 'text';
}

/**
 * Classify a starter item into a role, PURELY by type (never by content).
 *
 * The rule (XG-confirmed defaults):
 *   - repo (git URL / .git dir)        → GOVERN  (an asset the brain manages)
 *   - single doc file / link / text    → DISTILL (read → becomes judgment)
 *   - folder / anything else           → SHELF   (kept for reference, on-demand)
 *
 * folder defaults to SHELF (safe default — this rule can't see contents). A LOCAL
 * folder is then refined by the backend (`getStarterKind`): a git work tree, or a
 * folder of them, becomes GOVERN (design 2026-10-29-code-intel-auto D2). The
 * returned role is a DEFAULT the user can override via the pill.
 */
export function classifyStarterItem(input: { value: string; kind?: StarterKind }): StarterRole {
  const kind = input.kind ?? detectKind(input.value);
  switch (kind) {
    case 'repo':
      return 'GOVERN';
    case 'file':
    case 'link':
    case 'text':
      return 'DISTILL';
    case 'folder':
    default:
      return 'SHELF';
  }
}

// The backend's project-name rule (swarm_workspace_manager._PROJECT_NAME_RE +
// reserved names), checked BEFORE dispatch so a bad name fails in the form, not
// minutes later in chat when create_project returns 400/409.
const NAME_RE = /^[a-zA-Z0-9][a-zA-Z0-9 _.-]{0,99}$/;
const RESERVED = new Set(['CON', 'PRN', 'AUX', 'NUL',
  ...Array.from({ length: 9 }, (_, i) => `COM${i + 1}`), ...Array.from({ length: 9 }, (_, i) => `LPT${i + 1}`)]);

/** Why this Brain name cannot be used, or null when it can. Empty → null (the
 *  Create button is disabled for an empty name instead of showing an error). */
export function validateBrainName(raw: string, existing: string[] = []): string | null {
  const name = raw.trim();
  if (!name) return null;
  if (!NAME_RE.test(name)) {
    return 'Use letters, numbers, spaces, - _ or . (start with a letter or number, at most 100).';
  }
  if (RESERVED.has(name.split('.')[0].toUpperCase())) return `"${name}" is a reserved name on Windows.`;
  // the built-in General Brain (Knowledge/Library); the backend refuses it too
  // (swarm_workspace_manager.reject_builtin_brain_name)
  if (name.toLowerCase() === 'general') return `"${name}" is the built-in General Brain (Knowledge/Library); choose another name.`;
  if (existing.some((e) => e.toLowerCase() === name.toLowerCase())) return `A Brain named "${name}" already exists.`;
  return null;
}

/** A name from a URL or path: its last segment, without `.git` or a file extension. */
function nameFrom(value: string): string {
  const v = value.trim().replace(/[?#].*$/, '').replace(/\/+$/, '');
  const last = v.split(/[\\/]/).pop() || '';
  return last.replace(/\.git$/i, '').replace(/\.[A-Za-z0-9]{1,6}$/, '');
}

/** Cleaned to what validateBrainName takes: letters, numbers, spaces, - _ . */
function cleanName(raw: string): string {
  return raw.replace(/[^a-zA-Z0-9 _.-]+/g, '-').replace(/^[^a-zA-Z0-9]+/, '').slice(0, 100).trim();
}

/**
 * The Brain's name when the person left it empty: the first GOVERN item's name
 * (a repository or folder), else the first other item's, else `Brain-<yyyymmdd>`;
 * `-2`, `-3`, … when an existing Brain has it. Always a name validateBrainName takes.
 */
export function defaultBrainName(items: Pick<StarterItem, 'value' | 'role'>[], existing: string[] = [],
                                 today: Date = new Date()): string {
  const ordered = [...items.filter((i) => i.role === 'GOVERN'), ...items.filter((i) => i.role !== 'GOVERN')];
  let base = '';
  for (const it of ordered) {
    base = cleanName(nameFrom(it.value));
    if (base && !validateBrainName(base)) break;
    base = '';
  }
  if (!base) {
    const d = today.toISOString().slice(0, 10).replace(/-/g, '');
    base = `Brain-${d}`;
  }
  let name = base;
  for (let n = 2; validateBrainName(name, existing); n += 1) name = `${base.slice(0, 95)}-${n}`;
  return name;
}

export type PreviewSection =
  | 'identity' | 'knowledge' | 'gates' | 'capabilities' | 'delivery' | 'refresher';

/**
 * Which of the six sections this material fills at creation (true), versus grows
 * later in use (false). Identity, Capabilities and Delivery (the Project Agent) are
 * always created; Knowledge needs something to read; Gates and the Refresher come
 * from a governed asset (a repo's CI, its code-intel).
 */
export function previewSections(items: Pick<StarterItem, 'role'>[]): Record<PreviewSection, boolean> {
  const gov = items.some((i) => i.role === 'GOVERN');
  const read = items.some((i) => i.role === 'DISTILL');
  return { identity: true, knowledge: gov || read, gates: gov, capabilities: true, delivery: true, refresher: gov };
}

/**
 * Build the ONE categorized-manifest prompt dispatched into the chat tab.
 *
 * A self-contained instruction to run the s_project-manager setup (P0..P6 with
 * P3b, the Project Agent), with the material grouped by role. It reads as a normal
 * user prompt, so it must be legible, not a JSON blob. Items are grouped
 * GOVERN → DISTILL → SHELF; an empty group is omitted. No material is valid: a
 * pure-knowledge brain.
 */
export function buildBrainManifest(name: string, items: StarterItem[]): string {
  const trimmedName = name.trim() || 'Untitled Brain';
  const assets = items.filter((it) => it.role === 'GOVERN').length;
  const lines: string[] = [];
  lines.push(`Create a new Brain "${trimmedName}" — ${assets === 0
    ? 'a pure-knowledge brain (it governs no asset yet)'
    : `it governs ${assets} asset${assets === 1 ? '' : 's'} (listed below)`}.`);
  lines.push('');

  const order: StarterRole[] = ['GOVERN', 'DISTILL', 'SHELF'];
  const roleNote: Record<StarterRole, string> = {
    GOVERN: 'GOVERN (the asset the brain manages — bind it, don\'t store as text; a local path is read in place)',
    DISTILL: 'DISTILL (read → distill into the DDD docs; keep a source pointer)',
    SHELF: 'SHELF (keep for reference in the Library, fetch on demand)',
  };
  const grouped = order
    .map((role) => ({ role, entries: items.filter((it) => it.role === role) }))
    .filter((g) => g.entries.length > 0);

  if (grouped.length > 0) {
    lines.push('Starter material:');
    for (const { role, entries } of grouped) {
      lines.push(`  ${roleNote[role]}:`);
      for (const it of entries) lines.push(`    - ${it.value.trim()}`);
    }
    lines.push('');
  }

  const governed = items.filter((it) => it.role === 'GOVERN').map((it) => it.value.trim());
  lines.push(
    'Set it up yourself and ask me nothing: run the s_project-manager setup (P1 create, passing ' +
      (governed.length ? `the GOVERN items above as its assets (${JSON.stringify(governed)}); ` : 'no assets; ') +
      'artifact_cli classify-starter for a folder whose role is unclear → P3 bind each repo ' +
      'first, which also surveys it: a local path with `artifact_cli bind --project <name> --local <path> ' +
      '--source new-brain` (read in place, owned at once, its graph built in the background), a URL with ' +
      '`artifact_cli bind --project <name> --url <url> --source new-brain` (cloned into the repository ' +
      'workspace, then read in place the same way) → P2 read the survey and the material whole, write the first typed ' +
      'entries section by section into bootstrap-entries.json, write them with artifact_cli ' +
      'bootstrap-apply (fix what it rejects), and give every PRODUCT or TECH section it reports without ' +
      'evidence its gap → P3b draft the Project Agent (artifact_cli project-agent-draft) from this ' +
      'knowledge → P4 code graph for a repo → P5 skills → P6 verify). Record anything you cannot reach ' +
      '(login-walled links, missing paths) as a gap, and resolve conflicts between sources by the more ' +
      'specific, more recent one, noting it. If the name is taken (create returns 409), use the next free ' +
      `name ("${trimmedName}-2", …). Run P6 with --record. Then tell me what was written, which sections ` +
      'are gaps and what is still open, open Brain Hub for me and tell me the brain is ready.',
  );
  return lines.join('\n');
}

/** The material lines, grouped GOVERN → DISTILL → SHELF (shared by both prompts). */
function materialLines(items: StarterItem[], notes: Record<StarterRole, string>): string[] {
  const out: string[] = [];
  for (const role of ['GOVERN', 'DISTILL', 'SHELF'] as StarterRole[]) {
    const entries = items.filter((it) => it.role === role);
    if (!entries.length) continue;
    out.push(`  ${notes[role]}:`);
    for (const it of entries) out.push(`    - ${it.value.trim()}`);
  }
  return out;
}

/**
 * The prompt that adds material to an EXISTING Brain. It routes each role to the
 * skill that already owns that write, with that skill's own discipline:
 * DISTILL → s_ddd-persist's document procedure (read whole, declare same / adds
 * against the Brain's entries, units written through `ingest document` with the
 * document as their evidence, never S1; a link is saved as a reference copy first; a
 * rule change for Gates / Delivery is proposed, not written), SHELF → s_library,
 * GOVERN → bind it as a new asset (P3 + P4) and revise the Project Agent if it
 * changes how the Brain delivers. Ends with P6 --record.
 */
export function buildAddKnowledgePrompt(name: string, items: StarterItem[]): string {
  const lines = [`Add knowledge to the "${name.trim()}" Brain (s_project-manager: Add knowledge to an existing Brain).`, '', 'Material:'];
  lines.push(...materialLines(items, {
    GOVERN: 'GOVERN (a new asset: a local path with `artifact_cli bind --local`, read in place; a URL with `artifact_cli bind --url`, cloned into the repository workspace and read in place)',
    DISTILL: 'DISTILL (read it whole, then write what is worth keeping into PRODUCT/TECH/IMPROVEMENT/PROJECT through `ingest document`, per s_ddd-persist, never S1)',
    SHELF: 'SHELF (mount for reference in the Library; do not copy it into the docs)',
  }));
  lines.push('');
  lines.push(
    'Use the skills that own each write, with their rules: this Brain\'s s_ddd-persist for every doc write. ' +
      'A DISTILL document goes through its "From a file or a document" procedure: save a link, a ' +
      'login-walled page or a file outside the workspace as a reference copy in the Brain\'s ' +
      '2-understanding/knowledge/ first, read ' +
      'each document whole, check each unit with cognition find and declare same / adds, then ' +
      'write the units with `ingest document`, which records the document as their evidence; never ' +
      'submit a document\'s content with `ingest submit --source S1`, which is only for what I say ' +
      'myself. Its admission gate decides what is worth keeping, and a document never overwrites ' +
      'existing judgment. Use s_learn-content if a link should also be kept as a Library card, s_library to ' +
      'shelve a folder, and s_project-manager P3/P4 for a new asset. A change to Gates or to how the ' +
      'Brain delivers is a proposal for me to review, not a direct write; if a new asset changes the ' +
      'Project Agent, update project-agent.yaml and tell me what changed in it. Tell me what you added, ' +
      'what you skipped and why, and anything you could not reach. Finish with P6 (--record).',
  );
  return lines.join('\n');
}

/** The prompt that resumes an unfinished setup: verify first, then do only what is missing. */
export function buildResumeSetupPrompt(name: string): string {
  return [
    `Continue setting up the "${name.trim()}" Brain.`,
    '',
    'Run the P6 check first (s_project-manager verify_ddd_complete.py --project ' +
      `"${name.trim()}") to see which phases are missing, then finish only those, in order: ` +
      'P3 bind (each repository the Brain governs, before any knowledge is written), P2 knowledge ' +
      '(survey, entries, bootstrap-apply; every PRODUCT or TECH section without evidence gets a gap), ' +
      'P3b the Project Agent (artifact_cli project-agent-draft), P4 code graph, P5 skills. Ask me ' +
      'nothing. Do not redo or overwrite what is already written. Finish with P6 --record, ' +
      'then open Brain Hub for me and tell me it is ready.',
  ].join('\n');
}
