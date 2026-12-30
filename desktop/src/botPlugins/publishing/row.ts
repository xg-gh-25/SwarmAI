/**
 * row: a publishing Bot where it is one among others: its mark, its name, the line in the
 * roster and what the overview says. All of it is words: it adds nothing to a number.
 *
 * @exports MARK, nameOf, line, useHome
 */
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import type { RosterRow } from '../../services/bots';
import type { T } from '../../components/layout/botsText';
import type { HomeLine } from '../../components/bots/botPlugin';
import { mainOf } from './model';
import { pageQuery } from './queries';

export const MARK = { icon: 'auto_stories', hue: 4 };
export const nameOf = (platform: string, t: T): string => t(`ui.Publish.name_${platform}`);

export function line(r: RosterRow, t: T): string {
  const p = r.status_params ?? {};
  const n = (k: string) => Number(p[k] ?? 0) || 0;
  if (n('uploading')) return t('ui.Publish.row_uploading');
  const comments = n('comments') > 0 && t('ui.Publish.row_comments', { count: n('comments') });
  if (n('ready')) return [t('ui.Publish.row_ready', { count: n('ready') }), comments].filter(Boolean).join(' · ');
  if (p.today === 'writing' || p.today === 'done' || p.today === 'none') return t(`ui.Publish.row_${p.today}`);
  return comments || '';
}

/** Only what the person can do something with; that today's is out is said on its row. */
export function useHome(r: RosterRow): HomeLine {
  const { t } = useTranslation();
  const p = r.status_params ?? {};
  const has = !!(p.ready || p.uploading);
  // the title of the note it has ready
  const { data } = useQuery({ ...pageQuery(r.id), enabled: has });
  if (!has) return { text: p.comments ? t('ui.Publish.row_comments', { count: Number(p.comments) }) : '', sub: '' };
  const main = data && mainOf(data, null);
  const what = p.uploading ? t('ui.Publish.row_uploading') : t('ui.Publish.head_ready', { count: Number(p.ready) });
  return main && 'note' in main ? { text: main.note.title, sub: what } : { text: what, sub: '' };
}
