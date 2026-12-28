import type React from 'react';
/**
 * CapabilitiesOverlay — fail-safe grouping logic (run_b5d98151 §5).
 *
 * These exercise the pure groupSkills/orderedCategories helpers that back the
 * Skills view. The load-bearing invariants (Gate-1 adopted):
 *   • an EMPTY category group (esp. Internal) is NEVER emitted (no void, no crash);
 *   • a skill MISSING category/visibility falls to Utilities/public, never vanishes;
 *   • signature skills are pulled into heroes (not double-rendered as rows);
 *   • Internal is ordered LAST.
 */
import { describe, it, expect, afterEach, vi } from 'vitest';
import { screen, cleanup, waitFor, fireEvent, within } from '@testing-library/react';
import i18n from '../../i18n';
import { CapabilitiesContent } from './CapabilitiesOverlay';
import { groupSkills, orderedCategories, mostUsed, byFrequencyThenName } from './capabilities/skillGroups';
import type { Skill, SkillHealthMap, ExpertsByDomain } from '../../types';
import type { AppsCatalog } from '../../services/apps';
import { QueryClient as __QC, QueryClientProvider as __QCP } from '@tanstack/react-query';
import { render as __render } from '@testing-library/react';
// The overlay reads its data through TanStack Query (overlayQueries): a fresh client
// per render, so no cache carries over between tests.
const renderQ = (ui: React.ReactElement) =>
  __render(<__QCP client={new __QC({ defaultOptions: { queries: { retry: false } } })}>{ui}</__QCP>);

// Health fixture builder — invocation_count is now required (run_ff4adc88).
function h(status: SkillHealthMap[string]['status'], invocation_count: number | null, success_rate: number | null = null, last_used: string | null = null): SkillHealthMap[string] {
  return { status, success_rate, last_used, invocation_count };
}

// jsdom lacks ResizeObserver.
class ResizeObserverStub { observe() {} unobserve() {} disconnect() {} }
(globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = ResizeObserverStub;

const listSkills = vi.fn();
const getHealth = vi.fn();
// Experts (R2): default to empty so the many skills-focused tests don't need to stub it;
// the Experts-view tests below set a real grouped payload.
const listExperts = vi.fn(() => Promise.resolve({}));
vi.mock('../../services/skills', () => ({
  skillsService: {
    list: () => listSkills(),
    getHealth: () => getHealth(),
  },
}));
vi.mock('../../services/experts', () => ({
  expertsService: { list: () => listExperts() },
}));
const listApps = vi.fn<() => Promise<AppsCatalog>>(() => Promise.resolve({
  schemaVersion: 1,
  hostContractVersion: '1',
  currentProfile: 'desktop-daemon',
  apps: [],
}));
vi.mock('../../services/apps', () => ({
  appsService: { list: () => listApps() },
}));
const openExternal = vi.hoisted(() => vi.fn(() => Promise.resolve()));
vi.mock('../../utils/openExternal', () => ({ openExternal }));
vi.mock('../../generated/appBindings', () => ({
  BUILTIN_APP_BINDING_DIGEST: 'b'.repeat(64),
  BUILTIN_APP_SURFACE_IMPORTS: {},
}));
const listAllMcp = vi.fn(() => Promise.resolve([]));
const updateCatalogEntry = vi.fn((..._a: unknown[]) => Promise.resolve({}));
vi.mock('../../services/mcpConfig', () => ({
  mcpConfigService: {
    listAll: () => listAllMcp(),
    updateCatalogEntry: (...a: unknown[]) => updateCatalogEntry(...a),
    updateDevEntry: vi.fn(),
  },
}));
const installComputerUse = vi.fn(() => Promise.resolve({ installed: true, version: '1', opened: [] }));
vi.mock('../../services/computerUse', () => ({
  computerUseService: { install: () => installComputerUse() },
}));
vi.mock('../../services/api', () => ({
  isApiError: () => false,
}));

function renderSkills(): void {
  renderQ(<CapabilitiesContent onDispatch={() => true} close={() => {}} />);
  fireEvent.click(screen.getByTestId('cap-view-skills'));
}

function skill(partial: Partial<Skill> & { folderName: string }): Skill {
  return {
    name: partial.folderName.replace(/^s_/, ''),
    description: 'desc',
    version: '1.0.0',
    sourceTier: 'built-in',
    readOnly: true,
    category: 'Utilities',
    visibility: 'public',
    tier: 'lazy',
    ...partial,
  };
}

describe('orderedCategories', () => {
  it('puts Internal last and known categories in canonical order', () => {
    const out = orderedCategories(['Internal', 'Writing', 'Research', 'ZzzUnknown']);
    expect(out[out.length - 1]).toBe('Internal');
    expect(out.indexOf('Research')).toBeLessThan(out.indexOf('Writing'));
    // unknown category sorts after known ones but before Internal
    expect(out.indexOf('ZzzUnknown')).toBeLessThan(out.indexOf('Internal'));
  });
});

describe('groupSkills — fail-safe (§5)', () => {
  it('never emits an empty group when NO internal skills are present', () => {
    const skills = [
      skill({ folderName: 's_deep-research', category: 'Research' }),
      skill({ folderName: 's_narrative-writing', category: 'Writing' }),
    ];
    const { groups } = groupSkills(skills);
    const cats = groups.map(([c]) => c);
    expect(cats).not.toContain('Internal'); // no internal → no Internal group, no void
    expect(groups.every(([, list]) => list.length > 0)).toBe(true);
  });

  it('renders an Internal group only when >=1 internal skill exists', () => {
    const skills = [
      skill({ folderName: 's_deep-research', category: 'Research' }),
      skill({ folderName: 's_acme-weekly-report', category: 'Internal', visibility: 'internal' }),
    ];
    const { groups } = groupSkills(skills);
    expect(groups.map(([c]) => c)).toContain('Internal');
  });

  it('a skill missing category falls to Utilities, never vanishes', () => {
    // simulate a defensive undefined category (service defaults to Utilities, but guard anyway)
    const s = skill({ folderName: 's_mystery' });
    // @ts-expect-error — force the missing-field path
    s.category = undefined;
    const { groups } = groupSkills([s]);
    const all = groups.flatMap(([, list]) => list);
    expect(all.map((x) => x.folderName)).toContain('s_mystery');
    expect(groups.map(([c]) => c)).toContain('Utilities');
  });

  it('pulls signature skills into heroes, not rows', () => {
    const skills = [
      skill({ folderName: 's_autonomous-pipeline', category: 'Automation' }),
      skill({ folderName: 's_pollinate', category: 'Content' }),
      skill({ folderName: 's_deep-research', category: 'Research' }),
    ];
    const { heroes, groups } = groupSkills(skills);
    expect(heroes.map((h) => h.folderName).sort()).toEqual(['s_autonomous-pipeline', 's_pollinate']);
    // heroes must NOT also appear as rows
    const rowFolders = groups.flatMap(([, list]) => list.map((s) => s.folderName));
    expect(rowFolders).not.toContain('s_autonomous-pipeline');
    expect(rowFolders).toContain('s_deep-research');
  });

  it('empty input produces no groups and no heroes (no throw)', () => {
    const { heroes, groups } = groupSkills([]);
    expect(heroes).toEqual([]);
    expect(groups).toEqual([]);
  });

  it('sorts WITHIN a group ALPHABETICALLY, NOT by frequency (findability > usage)', () => {
    // run_54491b88: groups answer "where do I find X" → predictable alphabetical position
    // that does NOT shift with usage. Frequency ranking lives ONLY in the Most-Used strip
    // ("what do I use"). groupSkills is health-agnostic by design — it takes no health arg,
    // so a heavily-used skill can NEVER jump its alphabetical slot in the group.
    const skills = [
      skill({ folderName: 's_zebra', category: 'Research' }),
      skill({ folderName: 's_alpha', category: 'Research' }),
    ];
    const { groups } = groupSkills(skills);
    const research = groups.find(([c]) => c === 'Research')![1];
    expect(research.map((s) => s.name)).toEqual(['alpha', 'zebra']);
  });
});

describe('CapabilitiesContent — Apps', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    listApps.mockReset();
    listApps.mockResolvedValue({
      schemaVersion: 1, hostContractVersion: '1', currentProfile: 'desktop-daemon', apps: [],
    });
  });

  const oneApp = (over: { digest?: string; supported?: boolean; hive?: boolean } = {}): AppsCatalog => ({
    schemaVersion: 1,
    hostContractVersion: '1',
    currentProfile: 'desktop-daemon',
    apps: [{
      appId: 'pollinate', displayName: 'Pollinate', description: 'Makes decks and posters',
      version: '1.2.0', instanceMode: 'singleton', sourceTier: 'built-in',
      evidenceState: 'catalog-only', lifecycleControls: [],
      packageReleaseDigest: 'a'.repeat(64), executionReleaseDigest: null,
      bindingMapDigest: over.digest ?? 'b'.repeat(64), proofBlockers: ['proof-not-run'],
      profileAccounting: [{ profile: 'desktop-daemon', contractVersion: '1',
        capabilityDigest: 'c'.repeat(64), supported: over.supported ?? true, blockedResources: [] },
      { profile: 'hive', contractVersion: '1', capabilityDigest: 'c'.repeat(64), supported: over.hive ?? true, blockedResources: [] }],
      resourceCount: 4, upstreamSource: null,
    }],
  });
  /** The registry's own words: never shown to a person. */
  const INTERNAL = /catalog|development|product-proven|desktop-|daemon|subprocess|hive|profile|binding|compiled|resource|Phase A|lifecycle|ownership|frontmatter/i;

  it.each([
    ['works here', {}, 'Works'],
    ['blocked here', { supported: false }, 'Not on this computer'],
    ['supported nowhere yet', { supported: false, hive: false }, 'Not ready yet'],
    ['made for another version', { digest: 'x'.repeat(64) }, 'Needs an update'],
  ])('an app that %s says so in plain words, with its version and no internal word', async (_, over, says) => {
    listApps.mockResolvedValue(oneApp(over));
    renderQ(<CapabilitiesContent onDispatch={() => true} close={() => {}} />);
    const card = await screen.findByTestId('cap-app-pollinate');
    expect(screen.getByTestId('cap-app-works-pollinate').textContent).toBe(says);
    expect(card).toHaveTextContent('Version 1.2.0');
    expect(card).toHaveTextContent('Made by SwarmAI');
    expect(card.textContent!.includes('Install the latest SwarmAI.')).toBe(says === 'Needs an update');
    expect(card.querySelector('button')).toBeNull();
    // the whole page: hint, card and what used to be a footer
    expect(screen.getByTestId('capabilities-overlay').textContent).not.toMatch(INTERNAL);
  });

  it('opens on Apps, says how to use one, and loads no other view', async () => {
    listApps.mockResolvedValue(oneApp());
    renderQ(<CapabilitiesContent onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('cap-app-pollinate');
    expect(screen.getByTestId('cap-view-apps').getAttribute('aria-selected')).toBe('true');
    expect(screen.getByTestId('capabilities-overlay')).toHaveTextContent('To use one, say what you want in chat');
    expect(screen.getByTestId('cap-apps-view')).toHaveTextContent('These apps come with SwarmAI.');
    expect(listSkills).not.toHaveBeenCalled();
  });

  it('names whose work an external app is based on, with its licence and commit, and opens it outside the app', async () => {
    listApps.mockResolvedValue({
      schemaVersion: 1, hostContractVersion: '1', currentProfile: 'desktop-daemon',
      apps: [{
        appId: 'research', displayName: 'Research', description: 'Research', version: '1.0.0',
        instanceMode: 'singleton', sourceTier: 'external', evidenceState: 'catalog-only',
        lifecycleControls: [], packageReleaseDigest: 'a'.repeat(64), executionReleaseDigest: null,
        bindingMapDigest: 'b'.repeat(64), proofBlockers: ['proof-not-run'], resourceCount: 1,
        upstreamSource: { sources: [{ id: 'mattpocock-skills',
          repository: 'https://github.com/mattpocock/skills', commit: 'c'.repeat(40), license: 'MIT' }] },
        profileAccounting: [{ profile: 'desktop-daemon', contractVersion: '1',
          capabilityDigest: 'c'.repeat(64), supported: true, blockedResources: [] }],
      }],
    });
    renderQ(<CapabilitiesContent onDispatch={() => true} close={() => {}} />);
    const source = await screen.findByTestId('cap-app-upstream-research');
    expect(source).toHaveTextContent('mattpocock/skills');
    expect(source).toHaveTextContent('MIT · ccccccc');
    fireEvent.click(within(source).getByRole('button', { name: 'Open mattpocock/skills in the browser' }));
    expect(openExternal).toHaveBeenCalledWith('https://github.com/mattpocock/skills');
  });
});

describe('CapabilitiesContent — health dot (lazy + fail-safe) + tier marker (run_a85e6641)', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  const twoSkills: Skill[] = [
    skill({ folderName: 's_deep-research', category: 'Research', tier: 'always' }),
    skill({ folderName: 's_narrative-writing', category: 'Writing', tier: 'lazy' }),
  ];

  it('a failed skills load shows the error with a Retry that fetches again (OverlayState)', async () => {
    listSkills.mockRejectedValueOnce(new Error('down')).mockResolvedValue(twoSkills);
    getHealth.mockResolvedValue({});
    renderSkills();
    expect(await screen.findByTestId('cap-error')).toHaveTextContent('Skills could not be read. The backend may not be running.');
    fireEvent.click(screen.getByTestId('cap-retry'));
    await waitFor(() => expect(screen.getByTestId('cap-skill-s_deep-research')).toBeTruthy());
    expect(listSkills).toHaveBeenCalledTimes(2);
  });

  it('renders a health dot per skill row once /skills/health resolves (lazy)', async () => {
    listSkills.mockResolvedValue(twoSkills);
    // Health map is keyed by the exact folderName the backend returns (canonicalized
    // server-side); the frontend just looks up by folderName. No underscore/hyphen dual key.
    const health: SkillHealthMap = {
      's_deep-research': h('healthy', 12, 0.9, '2026-08-06'),
      's_narrative-writing': h('never_used', null),
    };
    getHealth.mockResolvedValue(health);

    renderSkills();

    // Card renders first (from list()), independent of health.
    await waitFor(() => expect(screen.getByTestId('cap-skill-s_deep-research')).toBeTruthy());
    // Health line's status resolves after the lazy fetch (the line's dot carries data-status).
    await waitFor(() => {
      expect(screen.getByTestId('cap-healthline-s_deep-research').getAttribute('data-status')).toBe('healthy');
      expect(screen.getByTestId('cap-healthline-s_narrative-writing').getAttribute('data-status')).toBe('never_used');
    });
  });

  it('FAIL-SAFE: health fetch REJECTS → cards still render, NO perpetual "loading" line, no crash', async () => {
    listSkills.mockResolvedValue(twoSkills);
    getHealth.mockRejectedValue(new Error('network down'));

    renderSkills();

    // The skill cards are fully usable even though health failed.
    await waitFor(() => expect(screen.getByTestId('cap-skill-s_deep-research')).toBeTruthy());
    await waitFor(() => expect(getHealth).toHaveBeenCalled());
    // Once SETTLED with no data, the health line renders NOTHING — never a perpetual
    // "checking its status…" (adversarial HIGH: reject/empty must not leave cards stuck loading).
    await waitFor(() => expect(screen.queryByText(/checking its status/i)).toBeNull());
    expect(screen.queryByTestId('cap-healthline-s_deep-research')).toBeNull();
    // Card still present + clickable.
    expect(screen.getByTestId('cap-skill-s_deep-research')).toBeTruthy();
  });

  it('first-run: empty health map ({}) → cards render, NO grey wall of "loading" lines', async () => {
    listSkills.mockResolvedValue(twoSkills);
    getHealth.mockResolvedValue({} as SkillHealthMap); // backend empty-table guard returns {}
    renderSkills();
    await waitFor(() => expect(screen.getByTestId('cap-skill-s_deep-research')).toBeTruthy());
    await waitFor(() => expect(getHealth).toHaveBeenCalled());
    // Settled-empty → no health lines at all (not a wall of perpetual loaders).
    await waitFor(() => expect(screen.queryByText(/checking its status/i)).toBeNull());
    expect(screen.queryByTestId('cap-healthline-s_deep-research')).toBeNull();
  });

  it('renders a faint tier marker per row (always/lazy)', async () => {
    listSkills.mockResolvedValue(twoSkills);
    getHealth.mockResolvedValue({});
    renderSkills();
    await waitFor(() => expect(screen.getByTestId('cap-tier-s_deep-research')).toBeTruthy());
    expect(screen.getByTestId('cap-tier-s_deep-research').getAttribute('data-tier')).toBe('always');
    expect(screen.getByTestId('cap-tier-s_narrative-writing').getAttribute('data-tier')).toBe('lazy');
  });

  it('shows a full health LINE on each card by default: status · X% success · last used DATE', async () => {
    listSkills.mockResolvedValue(twoSkills);
    getHealth.mockResolvedValue({
      's_deep-research': h('healthy', 12, 0.92, '2026-08-06'),
      's_narrative-writing': h('never_used', null),
    } as SkillHealthMap);
    renderSkills();
    // The health line is ON the card (not a drawer) and carries success% + last-used.
    await waitFor(() => {
      const line = screen.getByTestId('cap-healthline-s_deep-research');
      expect(line.textContent).toContain('92% success');
      expect(line.textContent).toContain('2026-08-06');
    });
    // never_used card shows the status but no fabricated %/date.
    const nu = screen.getByTestId('cap-healthline-s_narrative-writing');
    expect(nu.textContent?.toLowerCase()).toContain('never used');
    expect(nu.textContent).not.toContain('% success');
  });

  it('health line is LAZY but the CARD renders immediately (line appears after health resolves)', async () => {
    listSkills.mockResolvedValue(twoSkills);
    let resolveHealth: (v: SkillHealthMap) => void = () => {};
    getHealth.mockReturnValue(new Promise<SkillHealthMap>((r) => { resolveHealth = r; }));
    renderSkills();
    // Card is present before health resolves.
    await waitFor(() => expect(screen.getByTestId('cap-skill-s_deep-research')).toBeTruthy());
    // Health line not yet populated (lazy) — placeholder present, no % yet.
    expect(screen.queryByText(/92% success/)).toBeNull();
    // Resolve health → line populates ON the card.
    resolveHealth({ 's_deep-research': h('healthy', 12, 0.92, '2026-08-06') } as SkillHealthMap);
    await waitFor(() => expect(screen.getByTestId('cap-healthline-s_deep-research').textContent).toContain('92% success'));
  });
});

describe('CapabilitiesContent — Most-Used strip + noise reduction (AC2/AC4/AC5 render)', () => {
  afterEach(() => { cleanup(); vi.clearAllMocks(); });

  const threeSkills: Skill[] = [
    skill({ folderName: 's_deep-research', category: 'Research' }),
    skill({ folderName: 's_narrative-writing', category: 'Writing' }),
    skill({ folderName: 's_summarize', category: 'Research' }),
  ];

  it('renders the Most-Used strip once health has data (AC2)', async () => {
    listSkills.mockResolvedValue(threeSkills);
    getHealth.mockResolvedValue({
      's_deep-research': h('healthy', 50, 0.9, '2026-08-06'),
      's_summarize': h('healthy', 20, 0.8, '2026-08-05'),
      's_narrative-writing': h('never_used', null),
    } as SkillHealthMap);
    renderSkills();
    await waitFor(() => expect(screen.getByTestId('cap-most-used')).toBeTruthy());
    // Most-used strip contains the high-frequency skills (never_used excluded).
    const strip = screen.getByTestId('cap-most-used');
    expect(strip.textContent).toContain('deep-research');
  });

  it('AC5 fail-safe: strip ABSENT before health settles + when health empty', async () => {
    listSkills.mockResolvedValue(threeSkills);
    getHealth.mockResolvedValue({} as SkillHealthMap);
    renderSkills();
    await waitFor(() => expect(screen.getByTestId('cap-skill-s_deep-research')).toBeTruthy());
    await waitFor(() => expect(getHealth).toHaveBeenCalled());
    // Empty health → no strip (no flash of mis-ranked/dead skills), list still renders.
    expect(screen.queryByTestId('cap-most-used')).toBeNull();
    expect(screen.getByTestId('cap-skill-s_deep-research')).toBeTruthy();
  });

  it('AC4: per-group count header removed (no bare number beside the category name)', async () => {
    listSkills.mockResolvedValue(threeSkills);
    getHealth.mockResolvedValue({} as SkillHealthMap);
    renderSkills();
    await waitFor(() => expect(screen.getByTestId('cap-group-Research')).toBeTruthy());
    // The group header is just the category name — no count span. The old markup put a
    // bare "{list.length}" beside it; assert no lone digit text node in the header.
    const header = screen.getByTestId('cap-group-Research').querySelector('h4');
    expect(header?.textContent?.trim()).toBe('Research');
  });
});

describe('byFrequencyThenName — within-group sort (AC3, Gate-1 #4 tiebreak)', () => {
  const sk = (folderName: string) => skill({ folderName });
  it('sorts by invocation_count DESC, breaking ties by name ASC', () => {
    const health: SkillHealthMap = {
      s_a: h('healthy', 10), s_b: h('healthy', 50), s_c: h('healthy', 10),
    };
    const sorted = [sk('s_a'), sk('s_b'), sk('s_c')].sort(byFrequencyThenName(health));
    // s_b (50) first; s_a & s_c tie at 10 → name asc → a before c
    expect(sorted.map((s) => s.folderName)).toEqual(['s_b', 's_a', 's_c']);
  });
  it('sinks never_used / no-data (null count) BELOW any used skill', () => {
    const health: SkillHealthMap = {
      s_used: h('healthy', 1), s_never: h('never_used', null),
    };
    const sorted = [sk('s_never'), sk('s_used')].sort(byFrequencyThenName(health));
    expect(sorted.map((s) => s.folderName)).toEqual(['s_used', 's_never']);
  });
  it('EMPTY health ({}) falls back to pure name ASC (fail-safe before health settles)', () => {
    // Every freq is absent → all tie → name asc. This is the SAME order as the old
    // alphabetical sort, so before health loads the list is deterministic, no jitter.
    const sorted = [sk('s_c'), sk('s_a'), sk('s_b')].sort(byFrequencyThenName({}));
    expect(sorted.map((s) => s.folderName)).toEqual(['s_a', 's_b', 's_c']);
  });
});

describe('mostUsed — Most-Used strip membership (AC2)', () => {
  const sk = (folderName: string) => skill({ folderName });
  it('returns Top-N by invocation_count, excluding heroes and never_used/no-data', () => {
    const skills = [
      sk('s_autonomous-pipeline'), // hero — excluded even if high
      sk('s_a'), sk('s_b'), sk('s_c'), sk('s_never'),
    ];
    const health: SkillHealthMap = {
      's_autonomous-pipeline': h('healthy', 999),
      s_a: h('healthy', 30), s_b: h('healthy', 50), s_c: h('healthy', 10),
      s_never: h('never_used', null),
    };
    const top = mostUsed(skills, health, 8);
    // heroes + never_used excluded; sorted desc by count
    expect(top.map((s) => s.folderName)).toEqual(['s_b', 's_a', 's_c']);
  });
  it('caps at N', () => {
    const skills = Array.from({ length: 12 }, (_, i) => sk(`s_${i}`));
    const health: SkillHealthMap = Object.fromEntries(skills.map((s, i) => [s.folderName, h('healthy', i + 1)]));
    expect(mostUsed(skills, health, 8)).toHaveLength(8);
  });
  it('EMPTY health → empty strip (no flash of dead/mis-ranked skills before health settles)', () => {
    const skills = [sk('s_a'), sk('s_b')];
    expect(mostUsed(skills, {}, 8)).toEqual([]);
  });
});

// Connections view — registry-honest labels + tier marker (run_3989a574). This panel
// is a CONFIG REGISTRY (enabled = available for a session), NOT a session-liveness probe.
// These lock: (a) the label says ENABLED/available, never CONNECTED/live; (b) each row
// shows its load-timing tier marker; (c) no session-status is claimed.
describe('CapabilitiesContent — Connections registry honesty (run_3989a574)', () => {
  const mcp = (partial: Partial<import('../../services/mcpConfig').ConfigEntry> & { id: string }) => ({
    name: partial.id,
    description: 'a tool',
    connectionType: 'stdio' as const,
    config: {},
    enabled: true,
    tier: 'always' as const,
    layer: 'dev' as const,
    ...partial,
  });

  afterEach(() => { listAllMcp.mockReset(); listAllMcp.mockReturnValue(Promise.resolve([])); });

  async function renderConnections(mcps: unknown[]) {
    listSkills.mockResolvedValue([]);
    getHealth.mockResolvedValue({} as SkillHealthMap);
    listAllMcp.mockReturnValue(Promise.resolve(mcps));
    renderSkills();
    await waitFor(() => expect(screen.getByTestId('cap-view-connections')).toBeTruthy());
    fireEvent.click(screen.getByTestId('cap-view-connections'));
    await waitFor(() => expect(screen.getByTestId('cap-connections-view')).toBeTruthy());
  }

  it('labels an enabled MCP ENABLED (never CONNECTED/live)', async () => {
    await renderConnections([mcp({ id: 'slack-mcp', enabled: true, tier: 'always' })]);
    // The honest status word is ENABLED — the old CONNECTED/LIVE claim must be gone.
    expect(screen.getByTestId('cap-conn-state-slack-mcp')).toHaveTextContent('Enabled');
    expect(screen.getByTestId('cap-toggle-slack-mcp')).toHaveAttribute('aria-checked', 'true');
    expect(screen.queryByText('CONNECTED')).toBeNull();
    expect(screen.queryByText(/\blive\b/i)).toBeNull();
    expect(within(screen.getByTestId('cap-conn-enabled')).getByText('Loads when a chat starts')).toBeInTheDocument();
  });

  it('shows the load-timing tier marker per row (always ⚡ / ondemand 💤 / channel 📡)', async () => {
    await renderConnections([
      mcp({ id: 'always-mcp', tier: 'always' }),
      mcp({ id: 'ondemand-mcp', tier: 'ondemand' }),
      mcp({ id: 'channel-mcp', tier: 'channel' }),
    ]);
    expect(screen.getByTestId('cap-conn-tier-always-mcp').getAttribute('data-tier')).toBe('always');
    expect(screen.getByTestId('cap-conn-tier-ondemand-mcp').getAttribute('data-tier')).toBe('ondemand');
    expect(screen.getByTestId('cap-conn-tier-channel-mcp').getAttribute('data-tier')).toBe('channel');
    // marker icons render (faint, but present)
    expect(screen.getByTestId('cap-conn-tier-always-mcp').textContent).toBe('bolt');
    expect(screen.getByTestId('cap-conn-tier-ondemand-mcp').textContent).toBe('bedtime');
  });
});

// Platforms and installs (design 2026-12-18-computer-use §3.6): an entry whose `platforms`
// leave out this system says so and offers no switch; Computer use installs before it is on.
describe('CapabilitiesContent — Connections platforms and install', () => {
  const entry = (partial: Partial<import('../../services/mcpConfig').ConfigEntry> & { id: string }) => ({
    name: partial.id,
    description: 'a tool',
    connectionType: 'builtin' as const,
    config: {},
    enabled: false,
    tier: 'always' as const,
    layer: 'catalog' as const,
    ...partial,
  });

  afterEach(() => {
    cleanup();
    listAllMcp.mockReset();
    listAllMcp.mockReturnValue(Promise.resolve([]));
    updateCatalogEntry.mockClear();
    installComputerUse.mockReset();
    installComputerUse.mockResolvedValue({ installed: true, version: '1', opened: [] });
  });

  async function open(mcps: unknown[]) {
    listSkills.mockResolvedValue([]);
    getHealth.mockResolvedValue({} as SkillHealthMap);
    listAllMcp.mockReturnValue(Promise.resolve(mcps));
    renderSkills();
    await waitFor(() => expect(screen.getByTestId('cap-view-connections')).toBeTruthy());
    fireEvent.click(screen.getByTestId('cap-view-connections'));
    await waitFor(() => expect(screen.getByTestId('cap-connections-view')).toBeTruthy());
  }

  it('an entry not available on this system says so and has no switch', async () => {
    await open([entry({ id: 'computer-use', available: false, platforms: ['macos'], install: 'computer_use' })]);
    expect(screen.getByTestId('cap-unavailable-computer-use').textContent).toBe('Not available on your system');
    expect(screen.queryByTestId('cap-toggle-computer-use')).toBeNull();
  });

  it('an unavailable entry stored as enabled is not shown as enabled', async () => {
    await open([entry({ id: 'computer-use', enabled: true, available: false })]);
    expect(screen.queryByTestId('cap-conn-enabled')).toBeNull();
    expect(within(screen.getByTestId('cap-conn-off')).getByTestId('cap-unavailable-computer-use')).toBeInTheDocument();
  });

  it('turning Computer use on installs it first, then enables it', async () => {
    await open([entry({ id: 'computer-use', install: 'computer_use' })]);
    fireEvent.click(screen.getByTestId('cap-toggle-computer-use'));
    await waitFor(() => expect(updateCatalogEntry).toHaveBeenCalledWith('computer-use', { enabled: true }));
    expect(installComputerUse).toHaveBeenCalledTimes(1);
  });

  it('a failed install leaves it off and says why', async () => {
    installComputerUse.mockRejectedValue({ response: { data: { detail: 'no network' } } });
    await open([entry({ id: 'computer-use', install: 'computer_use' })]);
    fireEvent.click(screen.getByTestId('cap-toggle-computer-use'));
    await waitFor(() => expect(screen.getByTestId('cap-install-error-computer-use')).toBeTruthy());
    expect(screen.getByTestId('cap-install-error-computer-use').textContent).toContain('no network');
    expect(updateCatalogEntry).not.toHaveBeenCalled();
  });

  it('one that is off is listed wherever it is set up, not only a built-in one', async () => {
    await open([entry({ id: 'mine', layer: 'dev' })]);
    expect(within(screen.getByTestId('cap-conn-off')).getByTestId('cap-toggle-mine')).toHaveAttribute('aria-checked', 'false');
  });

  it('connections that cannot be read again stay, with the reason a switch was not saved; never read, it says so', async () => {
    updateCatalogEntry.mockRejectedValueOnce(new Error('disk full'));
    await open([entry({ id: 'mail', enabled: true })]);
    listAllMcp.mockReturnValue(Promise.reject(new Error('down')));
    fireEvent.click(screen.getByTestId('cap-toggle-mail'));
    expect(await screen.findByTestId('surface-stale')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('disk full');
    expect(screen.getByTestId('cap-toggle-mail')).toHaveAttribute('aria-checked', 'true');
    cleanup();
    await open([]);
    expect(screen.queryByTestId('cap-conn-error')).toBeNull();
    cleanup();
    listSkills.mockResolvedValue([]);
    listAllMcp.mockReturnValue(Promise.reject(new Error('down')));
    renderSkills();
    fireEvent.click(await screen.findByTestId('cap-view-connections'));
    expect(await screen.findByTestId('cap-conn-error')).toHaveTextContent('Connections could not be read');
  });

  it('a switch keeps the keyboard when its row moves to the other group; one that was not saved goes back and says why', async () => {
    updateCatalogEntry.mockRejectedValueOnce(new Error('disk full'));
    const rows = [entry({ id: 'mail', enabled: true }), entry({ id: 'git', enabled: true })];
    await open(rows);
    const press = () => { const s = screen.getByTestId('cap-toggle-mail'); s.focus(); fireEvent.click(s); };
    press();
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not change it: disk full');
    expect(within(screen.getByTestId('cap-conn-enabled')).getByTestId('cap-toggle-mail')).toHaveFocus();
    press();
    await waitFor(() => expect(within(screen.getByTestId('cap-conn-off')).getByTestId('cap-toggle-mail')).toHaveFocus());
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('CapabilitiesContent — Experts view (R2)', () => {
  afterEach(() => {
    cleanup();
    listExperts.mockReset();
    listExperts.mockResolvedValue({});
    listSkills.mockResolvedValue([]);
    getHealth.mockResolvedValue({});
  });

  const grouped: ExpertsByDomain = {
    code: [
      { expertId: 'correctness', displayNameZh: '正确性评审官', displayNameEn: 'Correctness Auditor', domain: 'code', scope: '逻辑、边界条件、错误处理', visibility: 'public', isValid: true },
      { expertId: 'security', displayNameZh: '安全评审官', displayNameEn: 'Security Auditor', domain: 'code', scope: '鉴权、注入、密钥', visibility: 'public', isValid: true },
    ],
  };

  it('switching to Experts tab renders experts grouped by domain with name + scope', async () => {
    listSkills.mockResolvedValue([]);
    getHealth.mockResolvedValue({});
    listExperts.mockResolvedValue(grouped);
    renderSkills();
    fireEvent.click(screen.getByTestId('cap-view-experts'));
    await waitFor(() => expect(screen.getByTestId('cap-expert-group-code')).toBeTruthy());
    const card = screen.getByTestId('cap-expert-correctness');
    expect(card.textContent).toContain('Correctness Auditor');
    expect(card.textContent).toContain('逻辑、边界条件、错误处理'); // scope = the decision line
  });

  it('health signal: a valid expert shows ready, a malformed one shows malformed (the ONE standout)', async () => {
    listExperts.mockResolvedValue({
      code: [
        { expertId: 'good', displayNameZh: '好', displayNameEn: 'Good', domain: 'code', scope: 's', visibility: 'public', isValid: true },
        { expertId: 'bad', displayNameZh: '坏', displayNameEn: 'Bad', domain: 'code', scope: 's', visibility: 'public', isValid: false },
      ],
    });
    renderSkills();
    fireEvent.click(screen.getByTestId('cap-view-experts'));
    await waitFor(() => expect(screen.getByTestId('cap-expert-health-good')).toBeTruthy());
    expect(screen.getByTestId('cap-expert-health-good').getAttribute('data-valid')).toBe('true');
    expect(screen.getByTestId('cap-expert-health-good').textContent).toContain('Ready');
    expect(screen.getByTestId('cap-expert-health-bad').getAttribute('data-valid')).toBe('false');
    expect(screen.getByTestId('cap-expert-health-bad').textContent).toContain('File has an error');
  });

  it('FAIL-SAFE: experts fetch REJECTS → empty state, no crash, skills view still works', async () => {
    listSkills.mockResolvedValue([]);
    getHealth.mockResolvedValue({});
    listExperts.mockRejectedValue(new Error('network down'));
    renderSkills();
    fireEvent.click(screen.getByTestId('cap-view-experts'));
    await waitFor(() => expect(screen.getByTestId('cap-experts-empty')).toBeTruthy());
  });
});

describe('CapabilitiesContent — a skill opened, the search, and lists that came back empty', () => {
  afterEach(() => { cleanup(); vi.clearAllMocks(); });
  const skills = [skill({ folderName: 's_deep-research', category: 'Research', tier: 'always', version: '2.0.0', visibility: 'internal' }), skill({ folderName: 's_qa', category: 'Development' })];

  it('a card opens all of the skill at the right; Escape closes that and not the page, and gives the keyboard back', async () => {
    listSkills.mockResolvedValue(skills);
    getHealth.mockResolvedValue({ 's_deep-research': h('healthy', 12, 0.92, '2026-08-06') } as SkillHealthMap);
    renderSkills();
    const card = await screen.findByTestId('cap-skill-s_deep-research');
    card.focus();
    fireEvent.click(card);
    const panel = await screen.findByTestId('cap-detail-drawer');
    for (const said of ['only you can see it', 'desc', 'Loads when a chat starts', 'Comes with SwarmAI', '2.0.0', 's_deep-research', 'Works', '92% success']) expect(panel).toHaveTextContent(said);
    expect(panel.contains(document.activeElement)).toBe(true);
    const page = vi.fn();
    document.addEventListener('keydown', page);
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    document.removeEventListener('keydown', page);
    expect(screen.queryByTestId('cap-detail-drawer')).toBeNull();
    expect(page).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(card);
  });

  it('the words searched for stay while another view is looked at; Escape clears them', async () => {
    listSkills.mockResolvedValue(skills);
    getHealth.mockResolvedValue({});
    renderSkills();
    fireEvent.change(await screen.findByTestId('cap-search'), { target: { value: 'qa' } });
    expect(screen.queryByTestId('cap-skill-s_deep-research')).toBeNull();
    fireEvent.click(screen.getByTestId('cap-view-apps'));
    fireEvent.click(screen.getByTestId('cap-view-skills'));
    expect((screen.getByTestId('cap-search') as HTMLInputElement).value).toBe('qa');
    fireEvent.keyDown(screen.getByTestId('cap-search'), { key: 'Escape' });
    expect(screen.getByTestId('cap-skill-s_deep-research')).toBeInTheDocument();
  });

  it('a category is found by the name it is shown with', async () => {
    listSkills.mockResolvedValue(skills);
    getHealth.mockResolvedValue({});
    await i18n.changeLanguage('zh');
    try {
      renderSkills();
      fireEvent.change(await screen.findByTestId('cap-search'), { target: { value: '研究' } });
      expect(screen.getByTestId('cap-skill-s_deep-research')).toBeInTheDocument();
      expect(screen.queryByTestId('cap-skill-s_qa')).toBeNull();
    } finally { await i18n.changeLanguage('en'); }
  });

  it('teaching a skill closes the page only once a chat took it', async () => {
    listSkills.mockResolvedValue(skills);
    getHealth.mockResolvedValue({});
    const close = vi.fn(), send = vi.fn(() => false);
    renderQ(<CapabilitiesContent onDispatch={send} close={close} />);
    fireEvent.click(screen.getByTestId('cap-view-skills'));
    fireEvent.click(await screen.findByTestId('cap-teach-skill'));
    expect(close).not.toHaveBeenCalled();
    expect(screen.getByRole('status')).toHaveTextContent('every tab is busy');
    send.mockReturnValue(true);
    fireEvent.click(screen.getByTestId('cap-teach-skill'));
    expect(send).toHaveBeenLastCalledWith(expect.stringContaining('s_skill-builder'));
    expect(close).toHaveBeenCalledTimes(1);
  });

  it('no expert at all can be asked for again', async () => {
    listExperts.mockResolvedValueOnce({}).mockResolvedValue({ code: [{ expertId: 'correctness', displayNameEn: 'Correctness', displayNameZh: '正确性', domain: 'code', scope: 'logic', visibility: 'public', isValid: true }] });
    renderQ(<CapabilitiesContent onDispatch={() => true} close={() => {}} />);
    fireEvent.click(screen.getByTestId('cap-view-experts'));
    fireEvent.click(await screen.findByTestId('cap-experts-retry'));
    expect(await screen.findByTestId('cap-expert-correctness')).toHaveTextContent('Ready');
  });

  it('the arrows walk the views, and only the shown one is in the Tab order', () => {
    renderQ(<CapabilitiesContent onDispatch={() => true} close={() => {}} />);
    fireEvent.keyDown(screen.getByTestId('cap-view-apps'), { key: 'ArrowLeft' });
    const last = screen.getByTestId('cap-view-connections');
    expect(last).toHaveAttribute('aria-selected', 'true');
    expect(document.activeElement).toBe(last);
    expect(screen.getByTestId('cap-view-apps').tabIndex).toBe(-1);
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'cap-view-connections');
  });
});
