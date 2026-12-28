/**
 * DayList — chats by day, the day at the left as a calendar leaf; or, for what a search found,
 * best first under how many there are, each with its own date (those of a group at the end
 * without: its tile has the number).
 *
 * It says which chats it shows (`onShown`) while it is there, so ↑ and ↓ walk the files of the
 * list on screen (ChatsPage).
 *
 * @exports DayList
 */
import { useEffect, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { ChatSession } from '../../../types';
import { DateTile, Section } from '../../look';
import { byDay, clock, dayTile, whenText } from './chatDays';

export type RowOf = (c: ChatSession, when: string) => ReactNode;

export function DayList({ chats, group, found, row, onShown }: {
  chats: ChatSession[]; group: string; found?: boolean; row: RowOf; onShown: (group: string, chats: ChatSession[] | null) => void;
}) {
  const { t, i18n } = useTranslation();
  useEffect(() => { onShown(group, chats); return () => onShown(group, null); }, [group, chats, onShown]);
  if (found) {
    return (
      <section data-testid="chats-found">
        {group === 'main' && <Section icon="search" hue={5} title={`${chats.length} ${t('ui.ChatsPage.found', { count: chats.length })}`} />}
        <div className="ch-rows">{chats.map((c) => row(c, whenText(c.lastAccessedAt, i18n.language)))}</div>
      </section>
    );
  }
  return (
    <>
      {byDay(chats).map((d) => {
        const { full, year, ...tile } = dayTile(d.key, i18n.language, t('ui.ChatsPage.today'));
        return (
          <section key={d.key} className="ch-day" data-testid="chats-day">
            <h3 title={full}><span aria-hidden><DateTile {...tile} />{year && <small>{year}</small>}</span><span className="ch-full sr-only">{full}</span></h3>
            <div className="ch-rows">{d.chats.map((c) => row(c, clock(c.lastAccessedAt)))}</div>
          </section>
        );
      })}
    </>
  );
}
