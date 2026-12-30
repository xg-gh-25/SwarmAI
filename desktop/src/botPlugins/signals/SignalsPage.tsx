/**
 * SignalsPage — External Signals: today's picks from the feeds as a front page (one lead, the
 * others beside it), the repositories rising and the new models of the last 7 days, the days
 * before as headlines, and a search over every entry the feeds brought. It has no unread
 * number and nothing to clear: picks change each morning.
 *
 * A pick names what is moving. One that cites a single entry is that entry: its title and
 * "open the original" lead there. One that cites several lists them, each with its own link,
 * and its title leads nowhere.
 *
 * "Less like this" is kept with each entry a pick cites and read by the next day's pick;
 * pressing it again takes it back. "Save to Library" starts the learn-content skill on the link in a chat.
 */
import { useDeferredValue, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { invalidateOverlay } from '../../components/layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { inboxService } from '../../services/inbox';
import { trendsQuery, type RisingItem, type TrendPoint, type TrendSource } from './trends';
import { dayKey, dayLabel, relTime, webUrl } from '../../components/inbox/parts';
import { openExternal } from '../../utils/openExternal';
import { Act, Find, Icon, Open, Section, Tag } from '../../components/look';
import { Calm, clearOnEscape, PageHead, useBots } from '../../components/bots/kit';
import { searchQuery } from './feeds';
import { askPrompt, learnPrompt } from './prompts';
import { feedLabel } from './words';
import './signals.css';

const open = (url: string) => { const to = webUrl(url); if (to) void openExternal(to).catch(() => undefined); };

/** Where an entry comes from: a feed type as its name, a feed's own label as it is. */
const from = (p: { source_label: string }) => (/^[a-z-]+$/.test(p.source_label) ? feedLabel(`feed:${p.source_label}`, p.source_label) : p.source_label);

/** "Sunday, December 27" of a YYYY-MM-DD day, in the app's language. */
function longDay(day: string, lang: string): string {
  const [y, m, d] = day.split('-').map(Number);
  return new Intl.DateTimeFormat(lang.startsWith('zh') ? 'zh-CN' : 'en-US', { month: 'long', day: 'numeric', weekday: 'long' }).format(new Date(y, m - 1, d));
}

/** The entries a pick cites, each its own way out of the app. */
function Sources({ of }: { of: TrendSource[] }) {
  return (
    <ul className="bt-srcs" data-testid="signals-sources">
      {of.map((s, i) => {
        const say = <><span className="lk-cut">{s.title || from(s)}</span>{s.title && <small>{from(s)}</small>}</>;
        return (
          <li key={s.item_id ?? i}>
            {webUrl(s.url) ? <button type="button" className="bt-src" title={s.title} onClick={() => open(s.url)}>{say}<Icon n="arrow_outward" size="xs" /></button>
              : <span className="bt-src">{say}</span>}
          </li>
        );
      })}
    </ul>
  );
}

/** One of the page's two lists; nothing when it is empty. */
function Rising({ title, icon, hue, rows, testid }: { title: string; icon: string; hue: number; rows: RisingItem[]; testid: string }) {
  const { t, i18n } = useTranslation();
  if (rows.length === 0) return null;
  const heat = ({ value, unit }: NonNullable<RisingItem['heat']>) => t(`ui.Bots.heat_${unit}`, { count: value,
    n: value.toLocaleString(i18n.language.startsWith('zh') ? 'zh-CN' : 'en-US', { maximumFractionDigits: value < 10 ? 1 : 0 }) });
  return (
    <section>
      <Section title={title} icon={icon} hue={hue} />
      <div className="lk-card"><div className="lk-rows" data-testid={testid}>
        {rows.map((r, i) => {
          const say = <><span className="lk-say"><b className="lk-cut">{r.title}</b>{r.description && <small className="lk-cut">{r.description}</small>}</span>
            {r.heat && <span className="bt-heat">{heat(r.heat)}</span>}</>;
          return webUrl(r.url) ? (
            <button key={r.url} type="button" className="lk-row text-left" title={r.description} onClick={() => open(r.url)}>
              {say}<span className="lk-chev flex"><Icon n="arrow_outward" size="xs" /></span></button>
          ) : <div key={i} className="lk-row" title={r.description}>{say}</div>;
        })}
      </div></div>
    </section>
  );
}

/** A pick of a day before: one entry opens at once, several open in place. */
function Earlier({ p }: { p: TrendPoint }) {
  const [shown, setShown] = useState(false);
  const say = <span className="lk-say"><span className={shown ? undefined : 'lk-cut'}>{p.title}</span></span>;
  if (p.sources.length > 1) return <Open open={shown} onToggle={() => setShown(!shown)} title={p.why} row={say}><p className="bt-note">{p.why}</p><Sources of={p.sources} /></Open>;
  return webUrl(p.url) ? (
    <button type="button" className="lk-row text-left" title={p.why} onClick={() => open(p.url)}>
      {say}<span className="lk-chev flex"><Icon n="arrow_outward" size="xs" /></span></button>
  ) : <p className="lk-row" title={p.why}>{p.title}</p>;
}

export function SignalsPage() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const { toChat, notify } = useBots();
  const q = useQuery(trendsQuery());
  const [words, setWords] = useState('');
  const [writing, setWriting] = useState(false);
  const asked = useDeferredValue(words.trim());
  const found = useQuery({ ...searchQuery('signals', asked), enabled: asked.length > 1 });

  if (q.isPending) return <OverlayLoading />;
  if (q.isError && !q.data) return <OverlayError testid="inbox-load-error" message={t('ui.InboxOverlay.loadError')} onRetry={() => { void q.refetch(); }} />;
  const { points, day, read_from, earlier, repositories, models } = q.data;
  const [lead, ...others] = points;
  const today = day === dayKey(new Date().toISOString());

  const less = async (p: TrendPoint) => {
    // each entry it cites that is not that way yet: after a failure, pressing again does the rest
    const ids = p.sources.flatMap((s) => (s.item_id && !!s.less === !!p.less ? [s.item_id] : []));
    if (ids.length === 0 || writing) return;
    setWriting(true);
    let failed = 0;
    for (const id of ids) {
      try { await inboxService.action(id, p.less ? 'reopen' : 'dismiss'); } catch { failed += 1; }
    }
    if (failed) notify(t(!p.less && failed < ids.length ? 'ui.Bots.lessPart' : 'ui.InboxOverlay.actionError'));
    else if (!p.less) notify(t('ui.Bots.lessSaid'));
    await invalidateOverlay(qc, 'messages');
    setWriting(false);
  };
  const many = (p: TrendPoint) => p.sources.length > 1;
  const origin = (p: TrendPoint) => (many(p) ? t('ui.Bots.sourcesN', { count: p.sources.length }) : from(p));
  const lessOf = (p: TrendPoint, small: boolean) => {
    const said = p.less ? t('ui.Bots.lessOn') : t('ui.Bots.less');
    return p.sources.some((s) => s.item_id) && <Act icon="thumb_down" small={small} aria-pressed={!!p.less} disabled={writing} onClick={() => { void less(p); }} data-testid="signals-less"
      aria-label={said} title={said}>{small ? undefined : said}</Act>;
  };
  const acts = (p: TrendPoint, small: boolean) => (
    <div className="lk-acts mt-auto pt-2.5">
      {!many(p) && webUrl(p.url) && <Act out small={small} main={!small} onClick={() => open(p.url)} data-testid="signals-open">{t('ui.InboxOverlay.reply.openOriginal')}</Act>}
      <Act icon="bookmark_add" small={small} onClick={() => toChat(learnPrompt(p), true)} data-testid="signals-keep">{t('ui.Bots.toLibrary')}</Act>
      <Act icon="forum" small={small} onClick={() => toChat(askPrompt(p))} data-testid="signals-ask">{t('ui.Bots.ask')}</Act>
      {!small && lessOf(p, false)}
    </div>
  );
  /** The title of a pick that is one entry is its link when it has one. */
  const title = (p: TrendPoint) => (
    <h3>{!many(p) && webUrl(p.url) ? <button type="button" className="bt-headline text-left" onClick={() => open(p.url)}>{p.title}</button> : p.title}</h3>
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
                <Tag icon="star" hue={3}>{t('ui.Bots.topPick')} · {origin(lead)}</Tag>
                {title(lead)}
                <p>{lead.why}</p>
                {many(lead) && <Sources of={lead.sources} />}
                {acts(lead, false)}
              </article>
              <div className="bt-seconds">
                {others.map((p, i) => (
                  <article key={`${i}-${p.title}`} className="lk-card bt-second">
                    <div className="bt-second-top"><Tag>{origin(p)}</Tag>{lessOf(p, true)}</div>
                    {title(p)}
                    <p>{p.why}</p>
                    {many(p) && <Sources of={p.sources} />}
                    {acts(p, true)}
                  </article>
                ))}
              </div>
            </div>
          )}
          {repositories.length + models.length > 0 && (
            <div className="lk-half mt-7">
              <Rising title={t('ui.Bots.risingRepos')} icon="trending_up" hue={1} rows={repositories} testid="signals-repositories" />
              <Rising title={t('ui.Bots.newModels')} icon="deployed_code" hue={2} rows={models} testid="signals-models" />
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
                      {d.points.map((p, i) => <Earlier key={`${i}-${p.title}`} p={p} />)}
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

