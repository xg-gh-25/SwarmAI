/**
 * words — what the Outputs page says about an outcome: its time, its kind, how much it is,
 * its version, and where a work that is being made has got to.
 *
 * @exports T, clock, dateOf, stampOf, kindWord, amount, versionName, versionOf,
 * stageOf, lengthOf, plainLines, whereFound
 */
import type { TFunction } from 'i18next';
import type { PollinateWork } from '../../../services/pollinate';
import { dayKey } from '../../layout/outcomes';
import type { Made } from './model';

export type T = TFunction;
const pad = (n: number) => String(n).padStart(2, '0');

/** "21:42", in local time; '' when it cannot be read. */
export function clock(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** When something is not under the heading of its day: the time today, else the date. */
export function dateOf(iso: string, now: number, lang: string): string {
  const key = dayKey(iso);
  if (!key) return '';
  if (key === dayKey(new Date(now).toISOString())) return clock(iso);
  const d = new Date(iso);
  return d.toLocaleDateString(lang, { month: 'short', day: 'numeric', ...(d.getFullYear() === new Date(now).getFullYear() ? {} : { year: 'numeric' }) });
}

/** A date and a time; today only the time. */
export function stampOf(iso: string, now: number, lang: string): string {
  const day = dateOf(iso, now, lang), at = clock(iso);
  return day === at ? at : `${day} ${at}`;
}

export function kindWord(o: Made, t: T): string {
  return o.work ? t(`ui.Outputs.work_${o.work.kind}`, { defaultValue: o.work.kind }) : t(`ui.Outputs.one_${o.kind}`);
}

/** "3:04" */
export function lengthOf(seconds: number): string {
  const s = Math.round(seconds);
  return `${Math.floor(s / 60)}:${pad(s % 60)}`;
}

/** Its pages, its length, or how many files it is; '' for a single file. */
export function amount(o: Made, t: T): string {
  if (o.work?.durationS != null) return lengthOf(o.work.durationS);
  if (o.work?.slideCount) return t('ui.Outputs.pages', { count: o.work.slideCount });
  if (o.files.length < 2) return '';
  return t(o.kind === 'screenshot' ? 'ui.Outputs.shots' : 'ui.Outputs.files', { count: o.files.length });
}

/** "Version 4" for `v004`; an id of another shape as it is. */
export function versionName(id: string, t: T): string {
  const n = id.match(/^v0*(\d+)/)?.[1];
  return n ? t('ui.Outputs.version', { n }) : id;
}

/** The version that passed last, else the newest one. */
export function versionOf(w: PollinateWork | undefined, t: T): string {
  const id = w?.current ?? w?.latest;
  return id ? versionName(id, t) : '';
}

/** The lines of a text written with Markdown's marks, without the marks. */
export function plainLines(text: string): string[] {
  return text.split('\n').map((l) => l.trim()).filter((l) => l && !/^([-*_])\1{2,}$/.test(l) && !/^```/.test(l)).map((l) => l
    .replace(/^(#+|>)\s*/, '').replace(/^[-*+]\s+/, '• ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/(\*\*|__)(.+?)\1/g, '$2').replace(/`([^`]+)`/g, '$1'));
}

/** Where the words of a search were found when the title does not say: the folder or the file
 *  name of its path that has them; '' when the title or `said` does. */
export function whereFound(path: string, title: string, said: string, words: string): string {
  const w = words.trim().toLowerCase();
  if (!w || `${title}\n${said}`.toLowerCase().includes(w) || !path.toLowerCase().includes(w)) return '';
  return path.split('/').find((x) => x.toLowerCase().includes(w)) ?? path;
}

/** Where a work that is being made has got to; '' for a finished one. */
export function stageOf(w: PollinateWork | undefined, t: T): string {
  if (!w?.inProgress) return '';
  if (w.open) return w.open.scope.length ? t('ui.Outputs.revisingPages', { count: w.open.scope.length }) : t('ui.Outputs.revising');
  if (w.kind !== 'video') return t(w.versions.length ? 'ui.Outputs.notPassedYet' : 'ui.Outputs.notCutYet');
  const p = w.progress;
  if (!p?.stage) return t('ui.Outputs.nothingWritten');
  const stage = t(`ui.Outputs.stage_${p.stage}`);
  return p.stage === 'scenes' && p.scenes ? t('ui.Outputs.framed', { stage, framed: p.framed, total: p.scenes }) : t('ui.Outputs.atStage', { stage });
}
