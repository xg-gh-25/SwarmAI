/**
 * Elsewhere — nothing is to be decided here, and things do wait for the person in Bots or in
 * Swarm Out: how many, large, and one line per Bot that has something, each opening it. Counts
 * and words only, never the things themselves: each is shown and decided on its own page. The
 * Bots are read (GET /bots/roster asks every Bot's machine) only while this is on screen; until
 * then, or when that fails, the number and the way there are enough.
 */
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../../layout/overlayQueries';
import { openBot } from '../../common/settingsEvents';
import { Ic, Mark } from '../../bots/kit';
import { rosterRows, waitsLong } from '../../bots/roster';

export function Elsewhere({ bots, swarmOut, onBots, onSwarmOut }: { bots: number; swarmOut: number; onBots: () => void; onSwarmOut: () => void }) {
  const { t } = useTranslation();
  const roster = useQuery({ ...overlayQuery.botsRoster(), enabled: bots > 0 });
  const waiting = bots > 0 ? rosterRows(roster.data?.bots, undefined, t).map((r) => ({ r, what: r.row ? waitsLong(r.row, t) : '' })).filter((x) => x.what || x.r.count > 0) : [];
  return (
    <div className="ny-else" data-testid="needs-you-elsewhere">
      {bots > 0 && (
        <section data-testid="needs-you-elsewhere-bots">
          <Big n={bots} label={t('ui.NeedsPage.inBots', { count: bots })} onOpen={onBots} testid="needs-you-open-bots" />
          <div>
            {waiting.map(({ r, what }) => (
              <button key={r.key} type="button" className="ny-else-line text-left" onClick={() => openBot(r.key)} data-testid={`needs-you-bot-${r.key}`}>
                <Mark icon={r.icon} hue={r.hue} small tone={r.tone} label={r.toneLabel} /><b>{r.name}</b>
                <span>{what || t('ui.NeedsPage.botCount', { count: r.count })}</span><Ic n="arrow_forward" />
              </button>
            ))}
          </div>
        </section>
      )}
      {swarmOut > 0 && (
        <section data-testid="needs-you-elsewhere-swarmOut">
          <Big n={swarmOut} label={t('ui.NeedsPage.inSwarmOut', { count: swarmOut })} onOpen={onSwarmOut} testid="needs-you-open-swarm-out" />
          <div>
            <button type="button" className="ny-else-line text-left" onClick={onSwarmOut}>
              <Mark icon="hive" small /><b>{t('ui.navTable.swarmOut')}</b><span>{t('ui.NeedsPage.swarmOutWhat')}</span><Ic n="arrow_forward" />
            </button>
          </div>
        </section>
      )}
    </div>
  );
}

function Big({ n, label, onOpen, testid }: { n: number; label: string; onOpen: () => void; testid: string }) {
  return <button type="button" className="ny-big text-left" onClick={onOpen} data-testid={testid}><b>{n.toLocaleString()}</b><span>{label}</span></button>;
}
