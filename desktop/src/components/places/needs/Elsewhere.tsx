/**
 * Elsewhere — nothing is to be decided here, and things do wait for the person in Bots or in
 * Swarm Out: the page's one tinted card then says how many, with the way there, and beside it one
 * row per Bot that has something, each opening it. Counts and words only, never the things themselves: each is shown and decided on its own page. The
 * Bots are read (GET /bots/roster asks every Bot's machine) only while this is on screen; until
 * then, or when that fails, the number and the way there are enough.
 */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../../layout/overlayQueries';
import { openBot } from '../../common/settingsEvents';
import { Mark } from '../../bots/kit';
import { rosterRows, waitsLong } from '../../bots/roster';
import { Act, Chevron } from '../../look';

export function Elsewhere({ bots, swarmOut, onBots, onSwarmOut }: { bots: number; swarmOut: number; onBots: () => void; onSwarmOut: () => void }) {
  const { t } = useTranslation();
  const roster = useQuery({ ...overlayQuery.botsRoster(), enabled: bots > 0 });
  const waiting = bots > 0 ? rosterRows(roster.data?.bots, undefined, t).map((r) => ({ r, what: r.row ? waitsLong(r.row, t) : '' })).filter((x) => x.what || x.r.count > 0) : [];
  return (
    <div className="lk-focus ny-else" data-hue="soon" data-testid="needs-you-elsewhere">
      {bots > 0 && (
        <section data-testid="needs-you-elsewhere-bots">
          <Count n={bots} label={t('ui.NeedsPage.inBots', { count: bots })}><Act main icon="arrow_forward" onClick={onBots} data-testid="needs-you-open-bots">{t('ui.NeedsPage.goBots')}</Act></Count>
          <div>
            {waiting.map(({ r, what }) => (
              <button key={r.key} type="button" className="lk-row text-left" onClick={() => openBot(r.key)} data-testid={`needs-you-bot-${r.key}`}>
                <Mark icon={r.icon} hue={r.hue} small tone={r.tone} label={r.toneLabel} />
                <span className="lk-say"><b>{r.name}</b><small>{what || t('ui.NeedsPage.botCount', { count: r.count })}</small></span><Chevron />
              </button>
            ))}
          </div>
        </section>
      )}
      {swarmOut > 0 && (
        <section data-testid="needs-you-elsewhere-swarmOut">
          <Count n={swarmOut} label={t('ui.NeedsPage.inSwarmOut', { count: swarmOut })} />
          <div>
            <button type="button" className="lk-row text-left" onClick={onSwarmOut} data-testid="needs-you-open-swarm-out">
              <Mark icon="hive" small /><span className="lk-say"><b>{t('ui.navTable.swarmOut')}</b><small>{t('ui.NeedsPage.swarmOutWhat')}</small></span><Chevron />
            </button>
          </div>
        </section>
      )}
    </div>
  );
}

function Count({ n, label, children }: { n: number; label: string; children?: ReactNode }) {
  return <div><p><b className="lk-fig">{n.toLocaleString()}</b><span>{label}</span></p>{children}</div>;
}
