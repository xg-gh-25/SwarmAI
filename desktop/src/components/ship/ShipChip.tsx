/**
 * ShipChip — where a landed run's or dispatch's change stands after DELIVER, as the
 * overlays' StatusBadge: landed, held (why), pushed <sha>, CI running, CI green and
 * shipped, CI red (its owner is on it), or left the branch with its change not on origin. It reads GET /swarm-out/ship/status once when
 * the card opens, then GET /ship/status for the repositories that matter (the hold's
 * reason, the last SHIP pass); the state is ``shipState.shipChip``. Nothing renders while
 * it reads, when a read fails or when nothing in the ledgers is the run's.
 *
 * Exports: ShipChip
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { StatusBadge, type Tone } from '../overlay';
import { shipService, type ShipStatus } from '../../services/ship';
import { shipChip, shipReposToRead, type ChipKind, type ShipChipState, type ShipOwner } from './shipState';

const TONE: Record<ChipKind, Tone> = {
  landed: 'neutral', held: 'warning', pushed: 'primary', ci_running: 'primary', shipped: 'success', ci_red: 'error',
  left_branch: 'warning',
};

const WHY_MAX = 90;

export function ShipChip({ owner, landed, landedAt, repoNames, testid = 'ship-chip' }: {
  owner: ShipOwner;
  landed: boolean;
  landedAt: string | null;
  repoNames: string[];
  testid?: string;
}) {
  const { t } = useTranslation();
  const [state, setState] = useState<ShipChipState | null>(null);
  const names = repoNames.join('\n');

  useEffect(() => {
    let alive = true;
    setState(null);
    const list = names ? names.split('\n') : [];
    (async () => {
      const ci = await shipService.ciStatus();
      const statuses: Record<string, ShipStatus | undefined> = {};
      await Promise.all(shipReposToRead(ci, owner, list).map(async (repo) => {
        try { statuses[repo] = await shipService.status(repo); } catch { /* no reason, no pass: the chip says less */ }
      }));
      if (alive) setState(shipChip({ owner, landed, landedAt, repoNames: list, ci, statuses }));
    })().catch(() => { if (alive) setState(null); });
    return () => { alive = false; };
    // owner is compared by its fields: a new object each render must not read again
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [owner.kind, owner.id, landed, landedAt, names]);

  if (!state) return null;
  const why = state.why ? (state.why.length > WHY_MAX ? `${state.why.slice(0, WHY_MAX - 1)}…` : state.why) : null;
  const label = state.kind === 'held' ? (why ? t('ship.chip.heldWhy', { why }) : t('ship.chip.held'))
    : state.kind === 'pushed' ? t('ship.chip.pushed', { sha: (state.sha ?? '').slice(0, 9) })
      : t(`ship.chip.${state.kind}`);
  return (
    <span title={state.why ?? undefined} data-kind={state.kind} data-testid={`${testid}-wrap`}>
      <StatusBadge tone={TONE[state.kind]} testid={testid}>{label}</StatusBadge>
    </span>
  );
}
