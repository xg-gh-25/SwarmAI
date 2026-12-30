/**
 * settingsStore: settings behind a gear, saved a change at a time and one after the other: those
 * of this Bot, or any other object that is stored whole (`useSaved`).
 * What is refused stays as it was typed, with the reason at its field, and is not sent along
 * with the next change; it outlives a look elsewhere.
 *
 * @exports useSettings, useSaved, type Saved, type Kept
 */
import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient, type QueryKey } from '@tanstack/react-query';
import { invalidateOverlay } from '../../components/layout/overlayQueries';
import { socialService, type SocialPage, type SocialSettings } from './social';
import { useBots } from '../../components/bots/kit';
import { useHeld } from './api';
import { refusedOf, type Refused } from './fields';
import { pageQuery } from './queries';

/** What was typed or chosen here stays in its box when it is refused; a switch goes back. */
const KEPT = new Set<string>(['lines', 'voice', 'reader', 'banned', 'sources', 'account'] satisfies Array<keyof SocialSettings>);

interface Unsaved<S> { values: Partial<S>; refused: Refused }
/** Where the settings are kept: the page they come with, and how they are read there and stored. */
export interface Kept<S> {
  /** what is not stored yet is held under it */
  key: string;
  queryKey: QueryKey;
  read: (page: unknown) => S | null | undefined;
  write: (page: unknown, settings: S) => unknown;
  put: (settings: S) => Promise<unknown>;
  /** the fields that stay as they were typed when they are refused; a switch goes back */
  kept: ReadonlySet<string>;
  /** how a refusal is said, for a page that has words of its own */
  say?: Parameters<typeof refusedOf>[3];
}
const omit = <T extends object>(of: T, keys: string[]) => Object.fromEntries(Object.entries(of).filter(([k]) => !keys.includes(k))) as T;

export const useSettings = (platform: string, stored: SocialSettings) => useSaved<SocialSettings>({
  key: `${platform}/settings`, queryKey: pageQuery(platform).queryKey, kept: KEPT,
  read: (p) => (p as SocialPage | undefined)?.settings,
  write: (p, settings) => p && { ...(p as SocialPage), settings },
  put: (settings) => socialService.saveSettings(platform, settings),
}, stored);

export type Saved<S> = ReturnType<typeof useSaved<S & object>>;
export function useSaved<S extends object>(where: Kept<S>, stored: S) {
  type Key = keyof S & string;
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { notify } = useBots();
  const none: Unsaved<S> = { values: {}, refused: {} };
  // what is not stored yet, by field, and why it was refused: it outlives a look elsewhere
  const [held, hold, heldNow] = useHeld<Unsaved<S>>(where.key);
  const line = useRef(Promise.resolve());
  const waiting = useRef(0);
  const here = useRef(true);
  useEffect(() => { here.current = true; return () => { here.current = false; }; }, []);
  const { values, refused } = held ?? none;
  const settings: S = { ...stored, ...values };
  const { queryKey } = where;
  const inForce = () => where.read(qc.getQueryData(queryKey)) ?? stored;
  /** The settings at this moment, also for a write that comes after the page was left. */
  const now = (): S => ({ ...inForce(), ...heldNow()?.values });
  const update = (to: (now: Unsaved<S>) => Unsaved<S>) => {
    const next = to(heldNow() ?? none);
    // a refusal goes once nothing waits for it any more
    hold(Object.keys(next.values).length || Object.keys(next.refused).length ? next : null);
  };
  const save = (change: Partial<S>) => {
    const fields = Object.keys(change);
    update((now) => ({ values: { ...now.values, ...change }, refused: omit(now.refused, fields) }));
    waiting.current += 1;
    line.current = line.current.then(async () => {
      // a field that was refused is not sent along: it would have this change refused too
      const unsaved = heldNow() ?? none;
      const send: S = { ...inForce(), ...omit(unsaved.values, Object.keys(unsaved.refused)) };
      /** The fields that are still as they were sent; one changed since has a save of its own. */
      const same = (v: Unsaved<S>, of: string[]) => of.filter((k) => JSON.stringify(v.values[k as Key]) === JSON.stringify(send[k as Key]));
      try {
        await where.put(send);
        qc.setQueryData(queryKey, (p: unknown) => where.write(p, send));
        update((v) => { const left = omit(v.values, same(v, Object.keys(v.values))); return { values: left, refused: omit(v.refused, Object.keys(v.refused).filter((k) => !(k in left))) }; });
      } catch (e) {
        const no = refusedOf(e, t, fields[0], where.say);
        update((v) => {
          const about = same(v, Object.keys(no).some((k) => k in v.values) ? Object.keys(no) : fields);
          const stale = Object.keys(no).every((k) => k in v.values && !about.includes(k));
          return { values: omit(v.values, about.filter((k) => !where.kept.has(k))), refused: stale ? v.refused : { ...v.refused, ...no } };
        });
        if (!here.current) notify(Object.values(no)[0]);
      }
      waiting.current -= 1;
      if (!waiting.current) await invalidateOverlay(qc, 'bots');
    });
    return line.current;
  };
  const retry = (field: string) => (field in values ? () => save({ [field]: values[field as Key] } as Partial<S>) : undefined);
  return { settings, now, refused, save, retry };
}
