/**
 * A correction sent back to the run's Hive. The request is out until the Hive took it (a new
 * round: about a minute), so the box closes at once and the pop-up says the step it is in,
 * read from the backend every SENDING_POLL_MS; a failure stays until the next try, with what
 * was typed kept (./runDrafts). One this pop-up did not send (it was closed meanwhile) comes
 * from the run's own row.
 *
 * @exports useCorrection, SENDING_POLL_MS, Correction
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { swarmOutService, type SwarmOutRun, type SwarmOutSending } from '../../services/swarmOut';
import { detailOf } from './runText';

/** How often the pop-up asks which step a correction being sent is in. */
export const SENDING_POLL_MS = 1000;

export interface Correction {
  /** one is on its way, from here or from before the pop-up opened: no other command until
   *  it is answered */
  sending: boolean;
  /** something to show: being sent, or not sent */
  shown: boolean;
  view: SwarmOutSending | null;
  error: string | null;
  /** ``onSent``: the Hive took it; ``here``: the pop-up still shows this run */
  send: (text: string, onSent: (here: boolean) => void) => void;
}

export function useCorrection(r: SwarmOutRun, fallback: string): Correction {
  const id = r.dispatch_id;
  const [sending, setSending] = useState(false);
  // undefined: not read yet
  const [progress, setProgress] = useState<SwarmOutSending | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  // an answer that comes back once the pop-up shows another run is not that run's
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const row = r.sending ?? null;
  const polling = sending || (!!row && !row.error);
  useEffect(() => {
    if (!polling) return;
    let on = true;
    const timer = window.setInterval(() => {
      // a read that fails shows the last one; the send itself decides
      Promise.resolve().then(() => swarmOutService.rerunSending(id))
        .then((v) => { if (on) setProgress(v); }).catch(() => {});
    }, SENDING_POLL_MS);
    // what was read is of this one: once it ended, the run's row speaks
    return () => { on = false; window.clearInterval(timer); setProgress(undefined); };
  }, [id, polling]);
  const send = useCallback((text: string, onSent: (here: boolean) => void) => {
    setError(null); setProgress(undefined); setSending(true);
    void (async () => {
      try {
        await swarmOutService.rerun(id, text);
        if (alive.current) setProgress(undefined);
        onSent(alive.current);
      } catch (e) {
        if (alive.current) setError(detailOf(e, fallback));
      } finally {
        if (alive.current) setSending(false);
      }
    })();
  }, [fallback, id]);
  const view = progress !== undefined ? progress : sending ? null : row;
  return { sending: sending || (!error && !!view && !view.error), shown: sending || !!view || !!error, view, error: error ?? view?.error ?? null, send };
}
