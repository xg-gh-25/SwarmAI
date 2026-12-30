/**
 * Waiting — the Inbox on the overview of Bots: who waits for an answer, the first one large with
 * its draft, and what is due within the week.
 */
import { useTranslation } from 'react-i18next';
import { dueTile } from '../../components/bots/agenda';
import { checkedText } from '../../components/bots/followed';
import { HomePart, NoRows, ROWS } from '../../components/bots/homeParts';
import { useInboxItems } from '../../components/bots/inboxItems';
import { useBots } from '../../components/bots/kit';
import { useDiscuss, useDraft } from '../../components/bots/reply';
import type { BotRow } from '../../components/bots/botPlugin';
import { waitsOf } from '../../components/bots/waits';
import { channelIcon, relTime } from '../../components/inbox/parts';
import { Act, Chevron, DateTile, Face, Go, Icon } from '../../components/look';
import { inboxService, type ItemOut } from '../../services/inbox';
import { DUE, REPLY } from './kinds';

export function Waiting({ row: r }: { row: BotRow }) {
  const { t, i18n } = useTranslation();
  const { go } = useBots();
  const { reply, aware, replies, week } = useInboxItems();
  const [first, ...others] = replies;
  const waits = waitsOf(r.row?.waits, REPLY) > 0;
  const dues = waitsOf(r.row?.waits, DUE) > 0;
  return (
    <div className="bt-two" data-even>
      {waits && (
        <HomePart r={r} of={REPLY} plain>
          {!first ? <div className="lk-card"><NoRows q={reply} /></div> : (
            <>
              <First key={first.id} bot={r.key} item={first} />
              {others.length > 0 && (
                <div className="lk-card mt-2.5">
                  <div className="lk-rows">
                    {others.slice(0, ROWS - 1).map((x) => (
                      <button key={x.id} type="button" className="lk-row text-left" onClick={() => go(r.key, { zone: 'reply', id: x.id })} data-testid="bots-card-thing">
                        <Face name={x.author} small />
                        <span className="lk-say"><span className="lk-cut2">{x.ask || x.excerpt}</span><small className="lk-cut">{x.author}</small></span><Chevron />
                      </button>
                    ))}
                  </div>
                  {others.length > ROWS - 1 && <div className="bt-more"><Go onClick={() => go(r.key)}>{t('ui.Bots.moreN', { count: others.length - ROWS + 1 })}</Go></div>}
                </div>
              )}
            </>
          )}
        </HomePart>
      )}
      {dues && (
        <HomePart r={r} of={DUE} beside={waits} more={week.length - ROWS}>
          {!week.length && <NoRows q={aware} />}
          {week.slice(0, ROWS).map(({ item }) => (
            <button key={item.id} type="button" className="lk-row text-left" onClick={() => go(r.key, { zone: 'week', id: item.id })} data-testid="bots-card-thing">
              <DateTile {...dueTile(item, i18n.language, t)} />
              <span className="lk-say"><span className="lk-cut2">{item.ask || item.excerpt}</span><small className="lk-cut">{item.author}</small></span><Chevron />
            </button>
          ))}
        </HomePart>
      )}
    </div>
  );
}

/** Who has waited for an answer, with the whole draft. It is changed and sent in the Inbox, or
 *  worked out in a chat first. */
function First({ bot, item }: { bot: string; item: ItemOut }) {
  const { t } = useTranslation();
  const { go, putAway } = useBots();
  const { text, making } = useDraft(item);
  const discuss = useDiscuss(item);
  const open = () => go(bot, { zone: 'reply', id: item.id });
  return (
    <article className="lk-focus" data-hue={0} data-testid="bots-first" data-item-id={item.id}>
      <div className="bt-from">
        <Face name={item.author} badge={channelIcon(item.source_kind)} />
        <div className="min-w-0">
          <b className="truncate">{item.author}</b>
          <span className="bt-from-meta">{[item.author_role, item.where || item.channel_label, relTime(item.received_at, t), checkedText(item, t)].filter(Boolean).join(' · ')}</span>
        </div>
      </div>
      <h3 className="bt-ask bt-ask-cut">{item.ask || item.excerpt}</h3>
      <div className="bt-paper" data-testid="bots-first-draft">
        <div className="bt-paper-head"><Icon n="edit_note" />{t(text.trim() ? 'ui.Bots.hasDraft' : 'ui.Bots.draft')}</div>
        <p>{text.trim() ? text : t(making ? 'ui.InboxOverlay.reply.drafting' : 'ui.Bots.noDraft')}</p>
      </div>
      <div className="lk-acts mt-3.5">
        <Act main icon="rate_review" onClick={open} data-testid="bots-first-open">{t(text.trim() ? 'ui.Bots.readDraft' : 'ui.Bots.openIt')}</Act>
        <Act icon="forum" onClick={discuss} data-testid="bots-first-discuss">{t('ui.Bots.discuss')}</Act>
        <Act icon="check" title={t('ui.Bots.doneElsewhere')} data-testid="bots-first-done"
          // the next one stands here at once: the second click of a double click is not for it
          onClick={(e) => e.detail < 2 && putAway({ ids: [item.id], write: (asOf) => inboxService.action(item.id, 'dismiss', undefined, asOf), said: t('ui.Bots.done'), counted: { bot, kind: REPLY.kind } })}>
          {t('ui.Bots.done')}</Act>
      </div>
    </article>
  );
}
