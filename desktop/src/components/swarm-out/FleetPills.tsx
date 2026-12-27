/**
 * FleetPills — where tasks can run, in the Swarm Out header (design: Knowledge/Mockups/
 * 2026-11-23-swarm-out-dashboard-redesign-v6.html; the calm redesign of the run view §7).
 * Each place is Elastic Workers (AgentCore), a Hive (EC2) or an SSH machine, in its tone
 * (./places.placeOf).
 *  - A place that cannot take a task (amber or red) is a pill of its own, first: its name,
 *    its carrier, its state on hover. The bar holds one line: with little room the names are
 *    cut, and their hover and the summary's list have them whole.
 *  - Every other place is counted in one summary, "N places ready" and one small dot per
 *    place in its tone; hovering or focusing it shows a popover that lists each place (its
 *    shown name, carrier and state, the raw name where an alias is shown); Escape, a click
 *    or leaving closes it, and it keeps to the edge the header row is set against.
 * Each machine is named by the alias the person gave it (./where machineName). A click opens
 * the Swarm Out settings, where a place is fixed. There is no pill for how many Hives the
 * account has: no count is wanted, so none can be short.
 */
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutFleet } from '../../services/swarmOut';
import { openSwarmOutSettings } from '../common/settingsEvents';
import { useEscape } from '../../hooks/useLayer';
import { blockedPlace, placeOf } from './places';
import { TONE_VAR } from './tone';
import { carrierLabelKey, machineName, machineRawName } from './where';

/** Focus that came from the keyboard (``:focus-visible``); a browser that cannot say counts
 *  every focus as one. */
function keyboardFocus(el: Element): boolean {
  try { return el.matches(':focus-visible'); } catch { return true; }
}

export function FleetPills({ fleet, failed, align = 'right' }: {
  fleet: SwarmOutFleet | null; failed: boolean;
  /** which edge of the summary the popover keeps to: the side the header row is set against
   *  (right in the wide layout, left in the compact one, where the row starts at the left) */
  align?: 'left' | 'right';
}) {
  const { t } = useTranslation();
  const popId = useId();
  // shown on hover or keyboard focus; Escape, a click or leaving closes it
  const [pop, setPop] = useState(false);
  // Escape closes it, through the one layer stack (hooks/useLayer), however it opened
  useEscape(pop, () => setPop(false));
  if (!fleet) return failed ? <span className="text-small text-[var(--color-text-muted)]" data-testid="so-fleet-failed">{t('swarmOut.fleet.failed')}</span> : null;
  const places = fleet.hives.map((h) => ({ h, p: placeOf(h, t), name: machineName(h), raw: machineRawName(h) }));
  const bad = places.filter((x) => blockedPlace(x.p));
  const rest = places.filter((x) => !blockedPlace(x.p));
  return (
    <div className="flex items-center gap-1.5 min-w-0" role="list" aria-label={t('swarmOut.board.fleetTitle')} data-testid="so-fleet">
      {bad.map(({ h, p, name, raw }) => (
        <span key={h.name} role="listitem" className="inline-flex min-w-0"><button type="button" onClick={openSwarmOutSettings}
          title={raw ? `${raw} · ${p.tip}` : p.tip}
          className="inline-flex items-center gap-1.5 min-w-0 max-w-[220px] pl-2 pr-2.5 py-[3px] rounded-full text-small whitespace-nowrap"
          style={{ color: TONE_VAR[p.tone], background: `color-mix(in srgb, ${TONE_VAR[p.tone]} 10%, transparent)` }}
          data-testid="so-fleet-pill" data-tone={p.tone} data-carrier={h.carrier ?? 'ec2'}>
          <span aria-hidden className="w-[7px] h-[7px] rounded-full flex-none" style={{ background: TONE_VAR[p.tone] }} />
          <span className="truncate" data-testid="so-fleet-pill-name">{name}</span>
          {name !== t(carrierLabelKey(h.carrier)) && <span className="opacity-60">{t(carrierLabelKey(h.carrier))}</span>}
          <span className="sr-only">{p.tip}</span>
        </button></span>
      ))}
      {rest.length > 0 && (
        <span role="listitem" className="relative inline-flex flex-none"
          onMouseEnter={() => setPop(true)} onMouseLeave={() => setPop(false)}>
          <button type="button" onClick={() => { setPop(false); openSwarmOutSettings(); }} aria-describedby={popId}
            onFocus={(e) => { if (keyboardFocus(e.currentTarget)) setPop(true); }} onBlur={() => setPop(false)}
            className="inline-flex items-center gap-2 pl-2.5 pr-2.5 py-[3px] rounded-full text-small whitespace-nowrap"
            style={{ color: 'var(--color-text-secondary)', background: 'var(--color-bg-chrome)' }}
            data-testid="so-fleet-summary">
            <span>{t('swarmOut.fleet.summary', { count: rest.length })}</span>
            <span aria-hidden className="inline-flex gap-[3px]">
              {rest.map(({ h, p }) => <span key={h.name} className="w-[6px] h-[6px] rounded-full" style={{ background: TONE_VAR[p.tone] }}
                data-testid="so-fleet-dot" data-tone={p.tone} />)}
            </span>
          </button>
          {/* the places, on hover or focus (every place, the blocked ones too) */}
          <div id={popId} role="tooltip"
            className={`${pop ? 'block' : 'hidden'} absolute ${align === 'left' ? 'left-0' : 'right-0'} top-full z-20 mt-1.5 min-w-[240px] max-w-[320px] p-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] shadow-lg text-small`}
            data-testid="so-fleet-popover" data-open={pop || undefined}>
            {places.map(({ h, p, name, raw }) => (
              <div key={h.name} className="flex items-baseline gap-2 px-1.5 py-1 min-w-0" data-testid="so-fleet-place" data-name={name} data-tone={p.tone} data-carrier={h.carrier ?? 'ec2'}>
                <span aria-hidden className="w-[6px] h-[6px] rounded-full flex-none translate-y-[-1px]" style={{ background: TONE_VAR[p.tone] }} />
                <span className="font-semibold text-[var(--color-text)] whitespace-nowrap">{name}</span>
                <span className="text-[var(--color-text-dim)] whitespace-nowrap">{t(carrierLabelKey(h.carrier))}</span>
                <span className="ml-auto pl-2 text-right text-[var(--color-text-muted)] min-w-0 break-words">
                  {p.tip}{raw && <span className="block text-[var(--color-text-dim)]">{raw}</span>}
                </span>
              </div>
            ))}
          </div>
        </span>
      )}
    </div>
  );
}
