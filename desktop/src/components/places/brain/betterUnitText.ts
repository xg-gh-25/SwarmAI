/** betterUnitText — how a unit Swarm took in is named: what it is, where it was put, why it
 *  was not kept, when. Shared by its row (betterUnits) and its trace (betterTrace).
 *
 *  @exports kindLabel, placeLabel, reasonLabel, whenOf */
import type { TFunction } from 'i18next';
import type { FlowUnit } from '../../../services/ingestion';
import { fileName } from '../../layout/cdfText';

export function kindLabel(t: TFunction, unit: FlowUnit): string {
  if (unit.kind === 'cognition' && unit.type) return t(`cdf.type.${unit.type}`, { defaultValue: unit.type });
  return t(`cdf.kind.${unit.kind}`, { defaultValue: unit.kind });
}

export function placeLabel(t: TFunction, unit: Pick<FlowUnit, 'store' | 'project' | 'path' | 'section'>): string {
  if (!unit.store) return '';
  const file = fileName(unit.path).replace(/\.md$/, '');
  if (unit.store === 'DDD') return [unit.project, file, unit.section].filter(Boolean).join(' › ');
  return [t(`cdf.store.${unit.store}`, { defaultValue: unit.store }), (unit.store === 'COMMON_DDD' || unit.store === 'KNOWLEDGE') && file, unit.section].filter(Boolean).join(' › ');
}

export const reasonLabel = (t: TFunction, unit: FlowUnit): string => t(`cdf.group.${unit.group}`, { defaultValue: unit.reason ?? unit.group });

/** In the app's own language, whatever the computer's is. */
export function whenOf(unit: FlowUnit, lang: string): string {
  const at = new Date(unit.createdAt);
  return Number.isNaN(at.getTime()) ? unit.createdAt.slice(11, 16)
    : at.toLocaleString(lang, { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}
