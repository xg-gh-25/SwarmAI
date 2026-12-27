/**
 * The commits a run brought back, read and merged from inside its pop-up (design
 * docs/design/2026-12-27-hive-run-popup.md §4.3; backend core/hive_return).
 *
 * Reading comes first: a file's two versions are asked for as this machine keeps them, and
 * the commits are taken back only when they were not yet (409), or when what is kept is
 * behind the run's result and the run still offers to merge them. A merged run refuses a
 * take-back, and most runs are merged: they are only ever read.
 *
 * Everything known of a repository belongs to one result, named by the head it returned: a
 * later turn's result starts from nothing, so what was read or merged of an earlier one is
 * never taken for it.
 *
 * Merging lands every repository that can, one after the other, each exactly at the commit
 * whose files were shown and never one that was not; one that fails says why and the others
 * still land. A repository whose base this machine rewrote (``taken_back``) is never merged
 * from here.
 *
 * @exports useTakeBack, TakeBack, FileView, RepoReview
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { swarmOutService, type SwarmOutRepoFact, type SwarmOutReturn, type SwarmOutReviewState } from '../../services/swarmOut';
import { isLandable } from './changedFiles';
import { detailOf, statusOf, UNSEEN } from './runText';

export type FileView =
  | { state: 'loading' } | { state: 'binary' } | { state: 'too_large' }
  | { state: 'ok'; base: string; tip: string }
  /** its commits could not be taken back: the repository says why */
  | { state: 'not_taken' }
  | { state: 'failed'; error: string };

export interface RepoReview {
  /** what was taken back since the pop-up opened */
  rev?: SwarmOutReturn;
  busy?: boolean;
  /** why taking back or merging was refused */
  error?: string;
  /** the commit whose files were shown: the only one merged from here */
  shown?: string;
  /** a base this machine rewrote: kept here, merged by hand only */
  handOnly?: boolean;
  /** merged from here (``nothing``: there was no change to merge), or already before */
  landed?: { into: string | null; head: string | null; nothing: boolean } | true;
}

export interface TakeBack {
  /** by the repository's address, for the result there is now */
  repos: Record<string, RepoReview>;
  taken: Record<string, SwarmOutReturn | undefined>;
  file: (url: string, path: string) => FileView | undefined;
  open: (url: string, path: string) => void;
  retake: (url: string) => void;
  /** the repositories still to merge; ``landable``: how many bring commits that can be */
  left: SwarmOutRepoFact[];
  landable: number;
  /** some can be merged from here, and each of them was shown or says why it was not */
  ready: boolean;
  mergeable: boolean;
  landing: boolean;
  /** the last merge left some repository out */
  missed: boolean;
  land: () => void;
}

/** What the backend answers a take-back of commits that are on the branch already
 *  (core/hive_return.prepare). Not recognised, it is shown as any other answer is. */
const ALREADY = /already landed$/i;

const headsOf = (repos: SwarmOutRepoFact[]): string => repos.map((x) => `${x.url ?? ''}@${x.head ?? ''}`).join('\n');

export function useTakeBack({ id, repos, reviews, canLand, fallback, onLanded }: {
  id: string;
  /** every repository of the result; the ones that can land are changedFiles.isLandable's */
  repos: SwarmOutRepoFact[];
  reviews: SwarmOutReviewState[];
  /** the run offers to merge its commits */
  canLand: boolean;
  /** an error with no words of its own */
  fallback: string;
  /** some repository was merged; ``all``: none is left */
  onLanded: (all: boolean) => void;
}): TakeBack {
  const [state, setState] = useState<Record<string, RepoReview>>({});
  const [files, setFiles] = useState<Record<string, FileView>>({});
  const [landing, setLanding] = useState(false);
  // the result (every repository's head) a merge left some repository of out
  const [missedOf, setMissedOf] = useState<string | null>(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  // the newest state, for the steps of one landing (they run across renders)
  const now = useRef(state);
  const patch = useCallback((k: string, p: Partial<RepoReview>) => {
    now.current = { ...now.current, [k]: { ...now.current[k], ...p } };
    if (alive.current) setState(now.current);
  }, []);
  const inputs = useRef({ repos, reviews, canLand });
  inputs.current = { repos, reviews, canLand };
  const headOf = useCallback((url: string) => inputs.current.repos.find((x) => x.url === url)?.head ?? '', []);
  /** one repository of one result: what is known of it is kept under this */
  const keyOf = useCallback((url: string) => `${url}@${headOf(url)}`, [headOf]);
  const forget = useCallback((k: string) => {
    if (alive.current) setFiles((f) => Object.fromEntries(Object.entries(f).filter(([x]) => !x.startsWith(`${k}\n`))));
  }, []);

  /** What this machine kept of it before the pop-up opened, when that is this result's: a
   *  commit replayed onto a rewritten base has another id, and is not known to be. */
  const keptOf = useCallback((url: string) => inputs.current.reviews.find((v) => v.url === url && !!v.tip && v.tip === headOf(url)), [headOf]);
  const landedOf = useCallback((url: string) => now.current[keyOf(url)]?.landed || (keptOf(url)?.status === 'landed' ? true as const : undefined), [keptOf, keyOf]);

  const taking = useRef(new Map<string, Promise<SwarmOutReturn | null>>());
  /** Take its commits back; null: they are on the branch already. */
  const take = useCallback((url: string): Promise<SwarmOutReturn | null> => {
    const k = keyOf(url);
    const going = taking.current.get(k);
    if (going) return going;
    patch(k, { busy: true, error: undefined });
    const p = (async () => {
      try {
        const rev = await swarmOutService.returnPrepare(id, url);
        patch(k, { rev, handOnly: rev.status === 'taken_back', busy: false });
        return rev;
      } catch (e) {
        const error = detailOf(e, fallback);
        if (ALREADY.test(error)) { patch(k, { landed: true, busy: false }); return null; }
        patch(k, { busy: false, error });
        throw e;
      } finally {
        taking.current.delete(k);
      }
    })();
    taking.current.set(k, p);
    return p;
  }, [fallback, id, keyOf, patch]);

  const read = useCallback(async (url: string, path: string) => {
    const k = keyOf(url);
    const set = (v: FileView) => { if (alive.current) setFiles((f) => ({ ...f, [`${k}\n${path}`]: v })); };
    set({ state: 'loading' });
    // what is kept is behind the result (never asked of one that is known to be this
    // result's: taken back from here, kept at its very commit, or merged)
    const behind = (tip: string | null) => inputs.current.canLand && !!headOf(url) && tip !== headOf(url)
      && !now.current[k]?.rev && !keptOf(url) && !landedOf(url);
    let took = false;
    try {
      let v = null;
      let stale = false;
      try {
        v = await swarmOutService.returnFile(id, url, path);
        stale = behind(v.tip_sha);
      } catch (e) {
        // 409: not taken back yet; 400: an earlier turn's is kept, which has no such file
        const status = statusOf(e);
        if (status !== 409 && !(status === 400 && behind(null))) throw e;
        stale = true;
      }
      if (stale) {
        took = true;
        const rev = await take(url);
        took = false;
        // merged already: what was read is what was merged
        if (rev || !v) v = await swarmOutService.returnFile(id, url, path);
      }
      if (!v) return;
      if (now.current[k]?.shown && now.current[k]?.shown !== v.tip_sha) forget(k);   // read of another commit
      patch(k, { shown: v.tip_sha, ...(now.current[k]?.error === UNSEEN ? { error: undefined } : {}) });
      set(v.binary ? { state: 'binary' } : v.too_large ? { state: 'too_large' } : { state: 'ok', base: v.base ?? '', tip: v.tip ?? '' });
    } catch (e) {
      set(took ? { state: 'not_taken' } : { state: 'failed', error: detailOf(e, fallback) });
    }
  }, [fallback, forget, headOf, id, keptOf, keyOf, landedOf, patch, take]);

  // a result that comes in changes the key, and with it what is there
  const heads = headsOf(repos);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- ``heads`` is what keyOf reads
  const file = useCallback((url: string, path: string): FileView | undefined => files[`${keyOf(url)}\n${path}`], [files, heads, keyOf]);
  const open = useCallback((url: string, path: string) => {
    const have = file(url, path);
    if (!have || have.state === 'failed' || have.state === 'not_taken') void read(url, path);
  }, [file, read]);

  const retake = useCallback((url: string) => {
    const k = keyOf(url);
    // its files are read again from what comes back, never from what it replaces
    void take(url).then(() => { patch(k, { shown: undefined }); forget(k); setMissedOf(null); }).catch(() => {});
  }, [forget, keyOf, patch, take]);

  const landOne = useCallback(async (x: SwarmOutRepoFact & { url: string }): Promise<boolean> => {
    const k = keyOf(x.url);
    try {
      let { shown, rev } = now.current[k] ?? {};
      const kept = keptOf(x.url);
      if (now.current[k]?.handOnly || kept?.status === 'taken_back') return false;   // the repository says why
      let key = rev?.key ?? kept?.key ?? x.bundle?.key;
      if (!shown && (rev?.files ?? x.files).length > 0) { patch(k, { error: UNSEEN }); return false; }
      if (!shown || !key) {
        // nothing in it to show, or an older backend that names no bundle
        rev = await take(x.url) ?? undefined;
        if (!rev) return true;
        if (rev.status === 'taken_back') return false;
        // what it changed is only listed now: it is read first
        if (!shown && rev.files.length > 0) { patch(k, { error: UNSEEN }); return false; }
        key = rev.key;
        shown = shown ?? rev.tip;
      }
      patch(k, { busy: true, error: undefined });
      // the backend lands this commit or refuses: one that moved meanwhile is not taken instead
      const out = await swarmOutService.returnLand(id, key, shown);
      patch(k, { busy: false, landed: { into: out.into, head: out.head, nothing: !out.landed } });
      return true;
    } catch (e) {
      patch(k, { busy: false, error: detailOf(e, fallback) });
      return false;
    }
  }, [fallback, id, keptOf, keyOf, patch, take]);

  const land = useCallback(() => {
    if (landing) return;
    setLanding(true); setMissedOf(null);
    void (async () => {
      let all = true;
      let any = false;
      for (const x of inputs.current.repos.filter(isLandable)) {
        const { url } = x;
        if (!url) { all = false; continue; }
        if (landedOf(url)) continue;
        const ok = await landOne({ ...x, url });
        any = any || ok;
        all = all && ok;
      }
      if (!alive.current) return;
      setLanding(false); setMissedOf(all ? null : headsOf(inputs.current.repos));
      if (any) onLanded(all);
    })();
  }, [landOne, landedOf, landing, onLanded]);

  const seen = useMemo(() => {
    const out: Record<string, RepoReview> = {};
    for (const { url } of repos) {
      if (!url) continue;
      const kept = keptOf(url);
      const s = state[keyOf(url)];
      if (!s && !kept) continue;
      out[url] = { ...s, landed: landedOf(url), handOnly: s?.handOnly || kept?.status === 'taken_back' };
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- ``reviews`` is what keptOf and landedOf read
  }, [repos, reviews, state, keptOf, keyOf, landedOf]);
  const landable = repos.filter(isLandable);
  const left = landable.filter((x) => !(x.url && seen[x.url]?.landed));
  const can = left.filter((x) => x.url && !seen[x.url]?.handOnly);
  const settled = (x: SwarmOutRepoFact) => {
    const s = seen[x.url!];
    if (s?.shown || s?.error || (s?.rev?.files ?? x.files).length === 0) return true;
    return Object.entries(files).some(([f, v]) => f.startsWith(`${keyOf(x.url!)}\n`) && v.state === 'failed');
  };
  return {
    repos: seen,
    taken: useMemo(() => Object.fromEntries(Object.entries(seen).map(([u, s]) => [u, s.rev])), [seen]),
    file, open, retake, left, landable: landable.length,
    mergeable: canLand && can.length > 0,
    ready: can.every(settled) && !can.some((x) => seen[x.url!]?.busy),
    landing, missed: missedOf === heads, land,
  };
}
