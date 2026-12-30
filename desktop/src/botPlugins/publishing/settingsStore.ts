/**
 * settingsStore: the settings behind the gear, saved a change at a time and one after the other.
 * What is refused stays as it was typed, with the reason at its field, and is not sent along
 * with the next change; it outlives a look elsewhere.
 *
 * @exports useSettings
 */
import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { invalidateOverlay } from '../../components/layout/overlayQueries';
import { socialService, type SocialPage, type SocialSettings } from './social';
import { useBots } from '../../components/bots/kit';
import { useHeld } from './api';
import { refusedOf, type Refused } from './fields';
import { pageQuery } from './queries';

/** What was typed or chosen here stays in its box when it is refused; a switch goes back. */
const KEPT = new Set<string>(['lines', 'voice', 'reader', 'banned', 'sources', 'account'] satisfies Array<keyof SocialSettings>);

type Key = keyof SocialSettings;
interface Unsaved { values: Partial<SocialSettings>; refused: Refused }
const NONE: Unsaved = { values: {}, refused: {} };
const omit = <T extends object>(of: T, keys: string[]) => Object.fromEntries(Object.entries(of).filter(([k]) => !keys.includes(k))) as T;

export function useSettings(platform: string, stored: SocialSettings) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { notify } = useBots();
  // what is not stored yet, by field, and why it was refused: it outlives a look elsewhere
  const [held, hold, heldNow] = useHeld<Unsaved>(`${platform}/settings`);
  const line = useRef(Promise.resolve());
  const waiting = useRef(0);
  const here = useRef(true);
  useEffect(() => { here.current = true; return () => { here.current = false; }; }, []);
  const { values, refused } = held ?? NONE;
  const settings: SocialSettings = { ...stored, ...values };
  const { queryKey } = pageQuery(platform);
  const inForce = () => qc.getQueryData<SocialPage>(queryKey)?.settings ?? stored;
  /** The settings at this moment, also for a write that comes after the page was left. */
  const now = (): SocialSettings => ({ ...inForce(), ...heldNow()?.values });
  const update = (to: (now: Unsaved) => Unsaved) => {
    const next = to(heldNow() ?? NONE);
    // a refusal goes once nothing waits for it any more
    hold(Object.keys(next.values).length || Object.keys(next.refused).length ? next : null);
  };
  const save = (change: Partial<SocialSettings>) => {
    const fields = Object.keys(change);
    update((now) => ({ values: { ...now.values, ...change }, refused: omit(now.refused, fields) }));
    waiting.current += 1;
    line.current = line.current.then(async () => {
      // a field that was refused is not sent along: it would have this change refused too
      const unsaved = heldNow() ?? NONE;
      const send: SocialSettings = { ...inForce(), ...omit(unsaved.values, Object.keys(unsaved.refused)) };
      /** The fields that are still as they were sent; one changed since has a save of its own. */
      const same = (v: Unsaved, of: string[]) => of.filter((k) => JSON.stringify(v.values[k as Key]) === JSON.stringify(send[k as Key]));
      try {
        await socialService.saveSettings(platform, send);
        qc.setQueryData<SocialPage>(queryKey, (p) => p && { ...p, settings: send });
        update((v) => { const left = omit(v.values, same(v, Object.keys(v.values))); return { values: left, refused: omit(v.refused, Object.keys(v.refused).filter((k) => !(k in left))) }; });
      } catch (e) {
        const no = refusedOf(e, t, fields[0]);
        update((v) => {
          const about = same(v, Object.keys(no).some((k) => k in v.values) ? Object.keys(no) : fields);
          const stale = Object.keys(no).every((k) => k in v.values && !about.includes(k));
          return { values: omit(v.values, about.filter((k) => !KEPT.has(k))), refused: stale ? v.refused : { ...v.refused, ...no } };
        });
        if (!here.current) notify(Object.values(no)[0]);
      }
      waiting.current -= 1;
      if (!waiting.current) await invalidateOverlay(qc, 'bots');
    });
    return line.current;
  };
  const retry = (field: string) => (field in values ? () => save({ [field]: values[field as Key] }) : undefined);
  return { settings, now, refused, save, retry };
}
