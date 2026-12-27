/**
 * The session that answers for the run the pop-up shows, read every OWNER_POLL_MS while the
 * pop-up is open and the run is not settled (a settled run says nothing about it).
 *
 * null: no session does. undefined: not known (not read yet, or a backend without the route:
 * a 404 ends the reading). A read that fails otherwise keeps the last answer.
 *
 * @exports useRunOwner, OWNER_POLL_MS
 */
import { useEffect, useState } from 'react';
import { swarmOutService, type SwarmOutOwner } from '../../services/swarmOut';
import { statusOf } from './runText';

export const OWNER_POLL_MS = 5000;

export function useRunOwner(id: string, on: boolean): SwarmOutOwner | null | undefined {
  const [owner, setOwner] = useState<SwarmOutOwner | null | undefined>(undefined);
  useEffect(() => {
    if (!on) return;
    let alive = true;
    let timer: number | undefined;
    const read = async () => {
      try {
        const o = await swarmOutService.owner(id);
        if (alive) setOwner(o ?? null);
      } catch (e) {
        if (statusOf(e) === 404) return;
      }
      if (alive) timer = window.setTimeout(() => { void read(); }, OWNER_POLL_MS);
    };
    void read();
    return () => { alive = false; window.clearTimeout(timer); };
  }, [id, on]);
  return owner;
}
