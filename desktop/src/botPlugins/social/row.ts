/**
 * row: the Social Bot where it is one among others: its mark, its name, the line in the roster and
 * what the overview says. All of it is words: it adds nothing to a number.
 *
 * @exports MARK, line, useHome
 */
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import type { HomeLine } from '../../components/bots/botPlugin';
import type { T } from '../../components/layout/botsText';
import type { RosterRow } from '../../services/bots';
import { cards } from './model';
import { botQuery } from './queries';

export const MARK = { icon: 'campaign', hue: 4 };
const TODAY = ['writing', 'done', 'none'];
const NONE: ReadonlySet<string> = new Set();

/** `status_params`: `ready` posts, those the review `sent_back`, open `questions`, `comments` worth answering, `today`,
 *  `moved` when what an older Bot kept is not over yet. */
export function line(r: RosterRow, t: T): string {
  const p = r.status_params ?? {};
  const n = (k: string) => Number(p[k] ?? 0) || 0;
  if (p.moved) return t('ui.Social.row_moved');
  const parts = [n('uploading') && t('ui.Social.row_uploading'), n('ready') && t('ui.Social.row_ready', { count: n('ready') }), n('sent_back') && t('ui.Social.head_back', { count: n('sent_back') }), n('questions') && t('ui.Social.asksOf', { count: n('questions') })].filter(Boolean);
  if (parts.length) return parts.join(' · ');
  if (TODAY.includes(String(p.today))) return t(`ui.Social.row_${String(p.today)}`);
  return n('comments') ? t('ui.Social.row_comments', { count: n('comments') }) : '';
}

/** Only what the person can do something with, with the title of the topic that is ready. */
export function useHome(r: RosterRow): HomeLine {
  const { t } = useTranslation();
  const p = r.status_params ?? {};
  const has = Number(p.ready) > 0;
  const { data } = useQuery({ ...botQuery(), enabled: has });
  if (p.moved || !has) return { text: p.moved || p.questions ? line(r, t) : '', sub: '' };
  const first = data && cards(data, NONE)[0];
  return first ? { text: first.title, sub: line(r, t) } : { text: line(r, t), sub: '' };
}
