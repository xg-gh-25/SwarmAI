/**
 * homeParts — what a section of the overview (./HomePage) is made of, for the shared ones and a
 * Bot plugin's (`BotPlugin.Waiting`): the section of a kind, and what stands there while its rows
 * are not to be had.
 *
 * @exports ROWS, HomePart, NoRows
 */
import { useEffect, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { overlayQuery } from '../layout/overlayQueries';
import { Go, Section } from '../look';
import type { WaitKind } from './waits';
import type { BotRow } from './roster';
import { useBots } from './kit';

/** Rows a section lists before "more". */
export const ROWS = 3;

/** One section of a kind: its heading leads to the Bot; `more` is what is not listed. */
export function HomePart({ r, of, more = 0, plain, beside, children }: { r: BotRow; of: WaitKind; more?: number; plain?: boolean; /** next to a part of the same Bot, which leads there */ beside?: boolean; children: ReactNode }) {
  const { t } = useTranslation();
  const { go } = useBots();
  return (
    <section className="bt-part" data-kind={of.kind} data-testid={`bots-part-${of.kind}-${r.key}`}>
      <Section title={of.text('sec', 0, t)} icon={of.look?.icon} hue={of.look?.hue}>
        {!beside && <Go onClick={() => go(r.key)} data-testid={`bots-part-go-${of.kind}-${r.key}`}>{t('ui.Bots.goTo', { name: r.name })}</Go>}
      </Section>
      {plain ? children : (
        <div className="lk-card">
          <div className="lk-rows">{children}</div>
          {more > 0 && <div className="bt-more"><Go onClick={() => go(r.key)}>{t('ui.Bots.moreN', { count: more })}</Go></div>}
        </div>
      )}
    </section>
  );
}

/** No row for a number above: they are being read, could not be, or went meanwhile. For the
 *  last the numbers are read again, once. */
export function NoRows({ q }: { q: { isPending: boolean; isError: boolean } }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const went = !q.isPending && !q.isError;
  useEffect(() => { if (went) void qc.invalidateQueries({ queryKey: overlayQuery.botsRoster().queryKey }); }, [went, qc]);
  return <p className="bt-note px-3 py-2" role="status" data-testid="bots-part-unread">{t(q.isError ? 'ui.Bots.partUnread' : went ? 'ui.Bots.partWent' : 'ui.Bots.partReading')}</p>;
}
