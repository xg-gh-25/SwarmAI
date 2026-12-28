/**
 * skillGroups — which skills the Skills view shows where: the two signature ones, the most used,
 * and the rest by category. Pure.
 *
 * A skill without a category or a visibility is one of Utilities, never lost; a category with no
 * skill (Internal, for anyone but the owner: the backend leaves those out) is no group. A group
 * is in the order of the names, so a skill keeps its place whatever is used; how often a skill
 * is used orders the most used only.
 *
 * @exports SIGNATURE, orderedCategories, byFrequencyThenName, mostUsed, groupSkills
 */
import type { Skill, SkillHealthMap } from '../../../types';

export const SIGNATURE: Record<string, { icon: string; hue: number; blurbKey: string }> = {
  's_autonomous-pipeline': { icon: 'rocket_launch', hue: 0, blurbKey: 'ui.CapabilitiesOverlay.signaturePipeline' },
  's_pollinate': { icon: 'local_florist', hue: 2, blurbKey: 'ui.CapabilitiesOverlay.signaturePollinate' },
};

const CATEGORY_ORDER = [
  'Research', 'Content', 'Writing', 'Development', 'Automation',
  'Integrations', 'Workspace', 'Memory', 'Ops', 'UI', 'System', 'Utilities',
];

/** The known ones first in their order, then the others by name, Internal last. */
export function orderedCategories(cats: string[]): string[] {
  const known = CATEGORY_ORDER.filter((c) => cats.includes(c));
  const rest = cats.filter((c) => c !== 'Internal' && !CATEGORY_ORDER.includes(c)).sort((a, b) => a.localeCompare(b));
  return [...known, ...rest, ...(cats.includes('Internal') ? ['Internal'] : [])];
}

/** -1: never used, or not known. */
const uses = (s: Skill, health: SkillHealthMap) => health[s.folderName]?.invocation_count ?? -1;

/** The same count is ordered by name, so equal ones never change places. */
export const byFrequencyThenName = (health: SkillHealthMap) => (a: Skill, b: Skill): number =>
  uses(b, health) - uses(a, health) || a.name.localeCompare(b.name);

/** Without the signature ones, which stand above it. None while no use is known. */
export function mostUsed(skills: Skill[], health: SkillHealthMap, cap: number): Skill[] {
  return skills.filter((s) => !(s.folderName in SIGNATURE) && uses(s, health) >= 0).sort(byFrequencyThenName(health)).slice(0, cap);
}

export function groupSkills(skills: Skill[]): { heroes: Skill[]; groups: [string, Skill[]][] } {
  const byCat = new Map<string, Skill[]>();
  for (const s of skills) {
    if (s.folderName in SIGNATURE) continue;
    const cat = s.category || 'Utilities';
    byCat.set(cat, [...(byCat.get(cat) ?? []), s]);
  }
  return {
    heroes: skills.filter((s) => s.folderName in SIGNATURE),
    groups: orderedCategories([...byCat.keys()]).map((c) => [c, byCat.get(c)!.sort((a, b) => a.name.localeCompare(b.name))]),
  };
}
