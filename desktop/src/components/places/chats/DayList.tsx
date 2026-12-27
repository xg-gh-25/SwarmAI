/**
 * DayList — chats by day, the date at the left; or, for what a search found, best first, how
 * many at the left and each with its own date.
 *
 * It says which chats it shows (`onShown`) while it is there, so ↑ and ↓ walk the files of the
 * list on screen (ChatsPage).
 *
 * @exports DayList
 */
import { useEffect, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { ChatSession } from '../../../types';
import { byDay, clock, dayName, whenText } from './chatDays';

export type RowOf = (c: ChatSession, when: string) => ReactNode;

export function DayList({ chats, group, found, row, onShown }: {
  chats: ChatSession[]; group: string; found?: boolean; row: RowOf; onShown: (group: string, chats: ChatSession[] | null) => void;
}) {
  const { t, i18n } = useTranslation();
  useEffect(() => { onShown(group, chats); return () => onShown(group, null); }, [group, chats, onShown]);
  if (found) {
    return (
      <section className="ch-day" data-testid="chats-found">
        <h3><b>{chats.length}</b><span>{t('ui.ChatsPage.found', { count: chats.length })}</span></h3>
        <div>{chats.map((c) => row(c, whenText(c.lastAccessedAt, i18n.language)))}</div>
      </section>
    );
  }
  return (
    <>
      {byDay(chats).map((d) => {
        const { big, small } = dayName(d.key, i18n.language, t('ui.ChatsPage.today'));
        return (
          <section key={d.key} className="ch-day" data-testid="chats-day">
            <h3><b>{big}</b><span>{small}</span></h3>
            <div>{d.chats.map((c) => row(c, clock(c.lastAccessedAt)))}</div>
          </section>
        );
      })}
    </>
  );
}
