/**
 * IdleHero — the run view when nothing runs (the calm redesign of the run view §6): one
 * block in place of the Running section, its verdict line and the empty box.
 *  - Left: a honeycomb, one pointy-top hexagon per place in the fleet (each EC2 Hive, each
 *    SSH machine, Elastic Workers: the header's places, ./places.placeOf), two per row and
 *    the next row offset by half a cell, so they tile without overlap. Each cell names the
 *    machine (where.machineName) with its carrier word under it, and takes the place's tone
 *    (green ready, amber or red when it cannot take a task, grey when stopped). The cells
 *    breathe in turn (index.css ``so-hex-cell``, none under reduced motion): the one
 *    animation of the run view while idle. Past six places: six cells and "+N".
 *  - Right: the headline, a muted line (how many places are free, or which ones cannot
 *    take a task), three numbers from the same pieces as Recently done (accepted and
 *    discarded in 72 hours, the last end with its title) and one line in the primary colour
 *    saying where to ask for work. It is text, not a button: the chat is beside it.
 * Background: a 6% tint of the agent's colour over the card colour, a tinted 1 px border.
 */
import { useTranslation } from 'react-i18next';
import type { SwarmOutFleet } from '../../services/swarmOut';
import { blockedPlace, placeOf } from './places';
import { donePieceTitle, type DoneDay, type DonePiece } from './runGroups';
import { TONE_VAR } from './tone';
import { carrierLabelKey, machineName } from './where';

const AGENT = 'var(--line-judge)';
const MAX_CELLS = 6;
const BOX = { w: 200, h: 158 };

/** The cells' centres and radius for *n* cells (n ≤ 6) in a box of about 200 × 158. */
function honeycomb(n: number): { r: number; w: number; h: number; at: { x: number; y: number }[] } {
  const rows = Math.max(1, Math.ceil(n / 2));
  const across = n > 1 ? (rows > 1 ? 2.5 : 2) : 1;
  const r = Math.min(40, BOX.h / (2 + 1.5 * (rows - 1)), BOX.w / across / Math.sqrt(3));
  const cw = Math.sqrt(3) * r;                       // a pointy-top hexagon's width
  const pad = 2;
  const at = Array.from({ length: n }, (_x, i) => {
    const row = Math.floor(i / 2), col = i % 2;
    return { x: pad + cw / 2 + col * cw + (row % 2 ? cw / 2 : 0), y: pad + r + row * 1.5 * r };
  });
  return { r, w: pad * 2 + across * cw, h: pad * 2 + 2 * r + (rows - 1) * 1.5 * r, at };
}

const hexPoints = (x: number, y: number, r: number): string => Array.from({ length: 6 }, (_v, k) => {
  const a = (Math.PI / 180) * (60 * k - 90);
  return `${(x + r * Math.cos(a)).toFixed(2)},${(y + r * Math.sin(a)).toFixed(2)}`;
}).join(' ');

/** A wide character (CJK, full-width) takes about two Latin characters' room. */
const wide = (c: string): boolean => /[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe4f\uff00-\uff60\uffe0-\uffe6]/.test(c);

/** *s* cut to *n* Latin-character widths, "…" at its end when cut. */
function cut(s: string, n: number): string {
  const chars = [...s];
  const width = (c: string) => (wide(c) ? 2 : 1);
  if (chars.reduce((w, c) => w + width(c), 0) <= n) return s;
  let w = 0, out = '';
  for (const c of chars) {
    if (w + width(c) > n - 1) break;
    out += c; w += width(c);
  }
  return `${out || chars[0]}…`;
}

const pad2 = (n: number) => String(n).padStart(2, '0');

function Honeycomb({ fleet }: { fleet: SwarmOutFleet }) {
  const { t } = useTranslation();
  const shown = fleet.hives.slice(0, MAX_CELLS);
  const more = fleet.hives.length - shown.length;
  const g = honeycomb(shown.length);
  // the characters a 12 px label fits across a cell
  const fits = Math.max(4, Math.floor((Math.sqrt(3) * g.r - 10) / 6.6));
  // what a screen reader hears: every place with its state (colour alone says nothing)
  const label = [t('swarmOut.board.fleetTitle'), ...fleet.hives.map((h) => `${machineName(h)} ${t(carrierLabelKey(h.carrier))} · ${placeOf(h, t).tip}`)].join('; ');
  return (
    <div className="relative flex-none" style={{ width: BOX.w, minHeight: Math.min(BOX.h, g.h) }} data-testid="so-honeycomb">
      <svg viewBox={`0 0 ${g.w.toFixed(1)} ${g.h.toFixed(1)}`} width={g.w} height={g.h} role="img"
        aria-label={label} className="block mx-auto overflow-visible">
        {shown.map((h, i) => {
          const p = placeOf(h, t);
          const c = TONE_VAR[p.tone];
          const { x, y } = g.at[i];
          const name = machineName(h);
          return (
            <g key={h.name} data-testid="so-hex" data-name={name} data-tone={p.tone}>
              <title>{`${name} · ${p.tip}`}</title>
              <polygon points={hexPoints(x, y, g.r - 1.5)} className="so-hex-cell" fill={c} stroke={c} strokeWidth={1.25}
                strokeOpacity={0.7} style={{ animationDelay: `${(i * 0.8).toFixed(1)}s` }} />
              <text x={x} y={y - 2} textAnchor="middle" className="text-small font-semibold" fill="var(--color-text)">{cut(name, fits)}</text>
              <text x={x} y={y + 14} textAnchor="middle" className="text-small" fill="var(--color-text-muted)">{t(carrierLabelKey(h.carrier))}</text>
            </g>
          );
        })}
      </svg>
      {more > 0 && <span className="absolute right-0 bottom-0 text-small font-semibold text-[var(--color-text-muted)]" data-testid="so-hex-more">+{more}</span>}
    </div>
  );
}

function Figure({ value, label, color, testId, title }: { value: string; label: string; color?: string; testId: string; title?: string }) {
  return (
    <div className="min-w-0" title={title}>
      <div className="text-figure font-semibold tabular-nums truncate" style={color ? { color } : undefined} data-testid={testId}>{value}</div>
      <div className="mt-0.5 text-small text-[var(--color-text-muted)] truncate">{label}</div>
    </div>
  );
}

export function IdleHero({ fleet, days, done, now }: {
  fleet: SwarmOutFleet | null;
  /** Recently done by day (runGroups.doneDays) and its pieces, the latest first */
  days: DoneDay[]; done: DonePiece[]; now: number;
}) {
  const { t } = useTranslation();
  const accepted = days.reduce((n, d) => n + d.accepted, 0);
  const discarded = days.reduce((n, d) => n + d.discarded, 0);
  const last = done[0] ?? null;
  const lastTitle = last ? donePieceTitle(last) : null;
  // the number is the time of day; another day than today goes in its label
  const lastDay = (() => {
    if (!last || last.endAt <= 0) return null;
    const d = new Date(last.endAt); const today = new Date(now);
    if (d.toDateString() === today.toDateString()) return null;
    const y = new Date(now); y.setDate(y.getDate() - 1);
    return d.toDateString() === y.toDateString() ? t('swarmOut.board.day.yesterday') : `${pad2(d.getMonth() + 1)}/${pad2(d.getDate())}`;
  })();
  const places = (fleet?.hives ?? []).map((h) => ({ name: machineName(h), p: placeOf(h, t) }));
  const blocked = places.filter((x) => blockedPlace(x.p));
  const free = places.length - blocked.length;
  const placesLine = !fleet || places.length === 0 ? null
    : blocked.length === 0 ? t('swarmOut.board.idle.free', { count: free })
      : free === 0 ? t('swarmOut.board.idle.blockedOnly', { names: blocked.map((x) => x.name).join(t('sessionRuns.wakeSep')) })
        : t('swarmOut.board.idle.blocked', { names: blocked.map((x) => x.name).join(t('sessionRuns.wakeSep')), count: free });
  return (
    <section className="flex flex-wrap items-center gap-x-8 gap-y-5 rounded-2xl px-7 py-[26px]"
      style={{ background: `color-mix(in srgb, ${AGENT} 6%, var(--color-card))`, border: `1px solid color-mix(in srgb, ${AGENT} 24%, var(--color-border))` }}
      data-testid="so-idle-hero">
      {fleet && fleet.hives.length > 0 && <Honeycomb fleet={fleet} />}
      <div className="flex-1 min-w-[15rem]">
        <h3 className="m-0 text-display font-semibold">{t('swarmOut.board.idle.title')}</h3>
        {placesLine && <p className="mt-1 mb-0 text-body text-[var(--color-text-muted)]" data-testid="so-idle-places">{placesLine}</p>}
        <div className="mt-5 grid grid-cols-3 gap-6 max-w-[30rem]">
          <Figure value={String(accepted)} label={t('swarmOut.board.idle.accepted')} color={TONE_VAR.ok} testId="so-idle-accepted" />
          <Figure value={String(discarded)} label={t('swarmOut.board.idle.discarded')} testId="so-idle-discarded" />
          <Figure value={last && last.endAt > 0 ? `${pad2(new Date(last.endAt).getHours())}:${pad2(new Date(last.endAt).getMinutes())}` : '—'} testId="so-idle-last"
            title={lastTitle ?? undefined}
            label={lastTitle ? [lastDay, t('swarmOut.board.idle.last', { title: cut(lastTitle, 18) })].filter(Boolean).join(' · ') : t('swarmOut.board.idle.lastNone')} />
        </div>
        <p className="mt-5 mb-0 text-body font-semibold text-[var(--color-primary)]">{t('swarmOut.board.idle.ask')}</p>
      </div>
    </section>
  );
}
