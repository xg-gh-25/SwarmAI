/**
 * SignalsPage — External Signals: today's picks from the feeds as a front page (one lead, the
 * others beside it), the days before as headlines, and a search over every entry the feeds
 * brought. It has no unread number and nothing to clear: picks change each morning.
 *
 * "Less like this" is kept with the entry and read by the next day's pick; pressing it again
 * takes it back. "Save to Library" starts the learn-content skill on the link in a chat.
 */
import { useDeferredValue, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { invalidateOverlay, overlayQuery } from '../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../layout/OverlayState';
import { inboxService, type TrendPoint } from '../../services/inbox';
import { inboxAskPrompt, inboxLearnPrompt } from '../inbox/chatPrompt';
import { dayKey, dayLabel, feedLabel, relTime, webUrl } from '../inbox/parts';
import { openExternal } from '../../utils/openExternal';
import { Act, Find, Icon, Section, Tag } from '../look';
import { Calm, clearOnEscape, PageHead, useBots } from './kit';

const open = (url: string) => { const to = webUrl(url); if (to) void openExternal(to).catch(() => undefined); };

/** Where a pick comes from: a feed type as its name, a feed's own label as it is. */
const from = (p: TrendPoint) => (/^[a-z-]+$/.test(p.source_label) ? feedLabel(`feed:${p.source_label}`, p.source_label) : p.source_label);

/** "Sunday, December 27" of a YYYY-MM-DD day, in the app's language. */
function longDay(day: string, lang: string): string {
  const [y, m, d] = day.split('-').map(Number);
  return new Intl.DateTimeFormat(lang.startsWith('zh') ? 'zh-CN' : 'en-US', { month: 'long', day: 'numeric', weekday: 'long' }).format(new Date(y, m - 1, d));
}

export function SignalsPage() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const { toChat, notify } = useBots();
  const q = useQuery(overlayQuery.inboxTrends());
  const [words, setWords] = useState('');
  const [writing, setWriting] = useState<string | null>(null);
  const asked = useDeferredValue(words.trim());
  const found = useQuery({ ...overlayQuery.inboxSearch('signals', 'trend', asked), enabled: asked.length > 1 });

  if (q.isPending) return <OverlayLoading />;
  if (q.isError && !q.data) return <OverlayError testid="inbox-load-error" message={t('ui.InboxOverlay.loadError')} onRetry={() => { void q.refetch(); }} />;
  const { points, day, read_from, earlier } = q.data;
  const [lead, ...others] = points;
  const today = day === dayKey(new Date().toISOString());

  const less = async (p: TrendPoint) => {
    if (!p.item_id || writing) return;
    setWriting(p.item_id);
    try {
      await inboxService.action(p.item_id, p.less ? 'reopen' : 'dismiss');
      if (!p.less) notify(t('ui.Bots.lessSaid'));
    } catch {
      notify(t('ui.InboxOverlay.actionError'));
    }
    await invalidateOverlay(qc, 'inbox');
    setWriting(null);
  };
  const lessOf = (p: TrendPoint, small: boolean) => {
    const said = p.less ? t('ui.Bots.lessOn') : t('ui.Bots.less');
    return p.item_id && <Act icon="thumb_down" small={small} aria-pressed={!!p.less} disabled={writing === p.item_id} onClick={() => { void less(p); }} data-testid="signals-less"
      aria-label={said} title={said}>{small ? undefined : said}</Act>;
  };
  const acts = (p: TrendPoint, small: boolean) => (
    <div className="lk-acts mt-auto pt-2.5">
      {webUrl(p.url) && <Act out small={small} main={!small} onClick={() => open(p.url)} data-testid="signals-open">{t('ui.InboxOverlay.reply.openOriginal')}</Act>}
      <Act icon="bookmark_add" small={small} onClick={() => toChat(inboxLearnPrompt(p), true)} data-testid="signals-keep">{t('ui.Bots.toLibrary')}</Act>
      <Act icon="forum" small={small} onClick={() => toChat(inboxAskPrompt(p))} data-testid="signals-ask">{t('ui.Bots.ask')}</Act>
      {!small && lessOf(p, false)}
    </div>
  );
  /** A pick's title is its link when it has one. */
  const title = (p: TrendPoint) => (
    <h3>{webUrl(p.url) ? <button type="button" className="bt-headline text-left" onClick={() => open(p.url)}>{p.title}</button> : p.title}</h3>
  );

  return (
    <>
      <PageHead title={day ? (today ? '' : `${t('ui.Bots.lastPicked')} `) + longDay(day, i18n.language) : t('ui.Bots.name_signals')}
        sub={points.length > 0 && today && read_from > 0 ? t('ui.Bots.pickedFrom', { count: points.length, total: read_from }) : undefined}>
        <Find value={words} onChange={(e) => setWords(e.target.value)} placeholder={t('ui.Bots.searchAll')}
          onKeyDown={clearOnEscape(words, setWords)} aria-label={t('ui.Bots.searchAll')} data-testid="signals-search" />
      </PageHead>
      {asked.length > 1 ? (
        found.isPending ? <OverlayLoading /> : found.isError ? <OverlayError message={t('ui.InboxOverlay.loadError')} onRetry={() => { void found.refetch(); }} /> : (
          <div data-testid="signals-found">
            {found.data.length === 0 && <p className="bt-note">{t('ui.Bots.searchNone')}</p>}
            {found.data.length > 0 && (
              <div className="lk-card"><div className="lk-rows">
                {found.data.map((x) => (
                  <button key={x.id} type="button" className="lk-row text-left" onClick={() => open(x.url)}>
                    <span className="lk-say"><span className="lk-cut2">{x.ask || x.excerpt}</span><small>{feedLabel(x.source_kind, x.channel_label)} · {relTime(x.received_at, t)}</small></span>
                    <Icon n="arrow_outward" />
                  </button>
                ))}
              </div></div>
            )}
          </div>
        )
      ) : (
        <>
          {!lead ? <Calm icon="newspaper" title={t('ui.Bots.noPicks')} sub={t('ui.Bots.noPicksSub')} /> : (
            <div data-testid="signals-front">
              <article className="lk-focus bt-lead" data-hue={3}>
                <Tag icon="star" hue={3}>{t('ui.Bots.topPick')} · {from(lead)}</Tag>
                {title(lead)}
                <p>{lead.why}</p>
                {acts(lead, false)}
              </article>
              <div className="bt-seconds">
                {others.map((p, i) => (
                  <article key={`${i}-${p.title}`} className="lk-card bt-second">
                    <div className="bt-second-top"><Tag>{from(p)}</Tag>{lessOf(p, true)}</div>
                    {title(p)}
                    <p>{p.why}</p>
                    {acts(p, true)}
                  </article>
                ))}
              </div>
            </div>
          )}
          {earlier.length > 0 && (
            <section className="mt-7">
              <Section title={t('ui.Bots.earlierDays')} icon="history" hue={3} />
              <div className="bt-seconds" data-testid="signals-earlier">
                {earlier.map((d) => (
                  <section key={d.day} className="lk-card">
                    <h5 className="bt-day-name">{dayLabel(d.day, t, i18n.language)}</h5>
                    <div className="lk-rows">
                      {d.points.map((p, i) => (webUrl(p.url) ? (
                        <button key={`${i}-${p.title}`} type="button" className="lk-row text-left" title={p.why} onClick={() => open(p.url)}>
                          <span className="lk-say"><span className="lk-cut">{p.title}</span></span><span className="lk-chev"><Icon n="arrow_outward" size="xs" /></span></button>
                      ) : <p key={`${i}-${p.title}`} className="lk-row" title={p.why}>{p.title}</p>))}
                    </div>
                  </section>
                ))}
              </div>
            </section>
          )}
        </>
      )}
    </>
  );
}

