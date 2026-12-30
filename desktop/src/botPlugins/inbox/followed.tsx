/**
 * followed — what became of messages after they arrived, on the Inbox page (backend
 * bot_plugins/inbox/follow_up.py and groups.py; docs/design/2026-12-27-bots-redesign.md):
 *
 *   `checkedText`   when an item was last checked, or that its channel cannot be read now
 *   `AnsweredRow`   an item the person answered outside the app: where, when, the way there, and
 *                   "Still open", which puts it back; the same answer never closes it again
 *   `GroupsLately`  the groups the person is in, one row each: who spoke, how many messages, the
 *                   lines on the last day. Nobody waits there: it is in no number.
 *
 * @exports checkedText, howAnswered, AnsweredRow, GroupsLately
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { useQueryClient } from '@tanstack/react-query';
import { invalidateOverlay } from '../../components/layout/overlayQueries';
import { inboxService, type ItemOut } from '../../services/inbox';
import type { GroupOut } from './queries';
import { clockTime, relTime } from '../../components/inbox/parts';
import { Act, Go, Icon, Section } from '../../components/look';
import { LineRow, OpenLink, Quote, reasonOf, useBots } from '../../components/bots/kit';

/** Rows of groups shown before "more". */
const GROUPS = 4;

export function checkedText(item: ItemOut, t: TFunction): string {
  const when = relTime(item.checked_at ?? item.received_at, t);
  return item.source_down ? t('ui.Bots.cannotRead', { channel: item.channel_label, when }) : t('ui.Bots.checked', { when });
}

export function howAnswered(item: ItemOut, t: TFunction): string {
  const { how, where, emoji } = item.answered ?? { how: 'thread', where: '', emoji: '' };
  return t(how === 'group' && !where ? 'ui.Bots.answered_thread' : `ui.Bots.answered_${how}`, { who: item.author, where, emoji });
}

export function AnsweredRow({ zone, item }: { zone: string; item: ItemOut }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { notify } = useBots();
  const [busy, setBusy] = useState(false);
  const how = howAnswered(item, t);
  const stillOpen = async () => {
    setBusy(true);
    try {
      await inboxService.action(item.id, 'reopen');
      notify(t('ui.Bots.stillOpenSaid'));
    } catch (e) {
      notify(`${t('ui.InboxOverlay.actionError')} ${reasonOf(e)}`.trim());
    } finally {
      await invalidateOverlay(qc, 'messages');
      setBusy(false);
    }
  };
  return (
    <LineRow zone={zone} id={item.id} who={item.author} what={item.ask || item.excerpt} when={relTime(item.answered?.at, t)}>
      <Quote text={item.excerpt} small />
      <p className="bt-note" data-testid="inbox-answered-how">{[how, clockTime(item.answered?.at)].filter(Boolean).join(' · ')}</p>
      <div className="bt-acts">
        <Act small icon="undo" disabled={busy} onClick={() => { void stillOpen(); }} title={t('ui.Bots.stillOpenHint')} data-testid="inbox-still-open">{t('ui.Bots.stillOpen')}</Act>
        <OpenLink small url={item.answered?.url || item.url} label={t('ui.Bots.openAnswer')} />
      </div>
    </LineRow>
  );
}

export function GroupsLately({ groups, onSeen }: { groups: GroupOut[]; onSeen: (g: GroupOut) => void }) {
  const { t } = useTranslation();
  const [all, setAll] = useState(false);
  if (!groups.length) return null;
  const shown = all ? groups : groups.slice(0, GROUPS);
  return (
    <section className="bt-part" data-testid="inbox-groups">
      <Section title={t('ui.Bots.groupsLately')} icon="groups" hue={5} />
      <div className="lk-card">
        <div className="lk-rows">
          {shown.map((g) => <GroupRow key={g.id} group={g} onSeen={() => onSeen(g)} />)}
        </div>
        {groups.length > shown.length && (
          <div className="bt-more"><Go down onClick={() => setAll(true)} data-testid="inbox-groups-more">{t('ui.Bots.moreN', { count: groups.length - shown.length })}</Go></div>
        )}
      </div>
    </section>
  );
}

function GroupRow({ group: g, onSeen }: { group: GroupOut; onSeen: () => void }) {
  const { t } = useTranslation();
  const people = g.people.slice(0, 3).join(t('ui.Bots.listSep')) + (g.people.length > 3 ? ` +${g.people.length - 3}` : '');
  const behind = !!g.summary && !!g.summary_until && g.summary_until < g.received_at;
  return (
    <div className="lk-row bt-group" data-testid="inbox-group" data-item-id={g.id}>
      <span className="lk-mark" data-hue={5}><Icon n="forum" size="xs" /></span>
      <span className="lk-say">
        <b className="lk-cut font-semibold" title={g.name}>{g.name}</b>
        <small>{[people !== g.name && people, t('ui.Bots.messagesN', { count: g.messages }), relTime(g.received_at, t),
          behind && t('ui.Bots.linesUntil', { time: clockTime(g.summary_until) }),
          g.source_down && t('ui.Bots.cannotReadShort', { channel: g.channel_label })].filter(Boolean).join(' · ')}</small>
        <span className="bt-group-said">{g.summary || t('ui.Bots.noLines')}</span>
      </span>
      <span className="lk-acts">
        <Act small icon="check" onClick={onSeen} aria-label={`${t('ui.Bots.seen')}: ${g.name}`} data-testid="inbox-group-seen">{t('ui.Bots.seen')}</Act>
        <OpenLink small url={g.url} label={t('ui.Bots.openIn', { channel: g.channel_label })} />
      </span>
    </div>
  );
}
