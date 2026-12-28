/**
 * useAccount — the one AWS account behind the page (backend GET /aws-account) and what can be
 * done with it here: check it again, let chat use it, change the main region. Each answer
 * replaces what the page and the list beside it show.
 *
 * A change of the way or the region is a write, then a check. Each says its own outcome: a
 * write that worked is saved, whatever the check after it says, and what was found before it
 * is dropped, since it was found for the old way or region.
 *
 * @exports useAccount, Account
 */
import { useCallback, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { awsAccountService, type AwsAccountView } from '../../../services/awsAccount';
import { useSave, type SaveState } from '../kit';
import { accountQuery, type Config } from '../settingsData';

export interface Account {
  view: AwsAccountView | undefined;
  /** the first read failed: nothing to show */
  unread: boolean;
  reload: () => void;
  keep: (v: AwsAccountView) => void;
  /** something is being changed or checked */
  busy: boolean;
  checking: boolean;
  /** the last check did not work */
  checkFailed: boolean;
  way: SaveState;
  region: SaveState;
  again: () => Promise<void>;
  useForChat: () => Promise<void>;
  setRegion: (region: string) => Promise<void>;
}

export function useAccount(put: Config['put']): Account {
  const qc = useQueryClient();
  const { data: view, isError, refetch } = useQuery({ ...accountQuery, refetchOnMount: 'always' });
  const [checking, setChecking] = useState(false);
  const [checkFailed, setCheckFailed] = useState(false);
  const way = useSave();
  const region = useSave();
  const keep = useCallback((v: AwsAccountView) => {
    void qc.cancelQueries({ queryKey: accountQuery.queryKey });
    qc.setQueryData(accountQuery.queryKey, v);
  }, [qc]);
  const look = async (run: () => Promise<AwsAccountView>) => {
    setChecking(true);
    setCheckFailed(false);
    try { keep(await run()); } catch { setCheckFailed(true); } finally { setChecking(false); }
  };
  /** Stored: shown at once, then checked with it. */
  const changed = async (now: Partial<AwsAccountView>) => {
    if (view) keep({ ...view, ...now, capabilities: null });
    await look(() => (view?.account && view.state === 'connected' ? awsAccountService.check() : awsAccountService.get()));
  };
  return {
    view, unread: isError && !view, reload: () => { void refetch(); }, keep, checking, checkFailed,
    busy: checking || way.save.kind === 'saving' || region.save.kind === 'saving',
    way: way.save, region: region.save,
    // whether the sign-in works, and when it does what can be used with it
    again: () => look(async () => {
      const v = await awsAccountService.verify();
      if (!v.account || v.state !== 'connected') return v;
      keep(v);
      return awsAccountService.check();
    }),
    useForChat: async () => {
      const account = view?.account;
      if (account && await way.run(() => awsAccountService.useForChat(account))) await changed({ chat_via: 'aws' });
    },
    setRegion: async (id) => {
      if (await region.run(() => put({ awsRegion: id }))) await changed({ region: id });
    },
  };
}
