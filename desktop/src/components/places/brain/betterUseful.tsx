/**
 * betterUseful — how much of what was written down is useful, in BetterView: the share as the
 * section's name with 7 or 30 days beside it; in its card how it stands against its target,
 * its weeks and the last check, then each place it was written to as one bar (useful, weak,
 * should be withdrawn; a tick at that place's target). A place opens on the entries
 * that were read for it, each with why, and the person's own verdict on them (PUT
 * /ingestion/cognition-health/verdicts). A second model only scores; nothing here removes an
 * entry. A place with too few read is never called low.
 *
 * @exports BetterUseful, MIN_SCORED, isLow
 */
import { useState, type ReactNode } from 'react';
import { useMutation, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ingestionService, type CognitionHealth, type HealthDestination, type HealthVerdict, type HealthWindow } from '../../../services/ingestion';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { agoText } from '../../layout/needYouParts';
import { Act, Open, Section, Tag } from '../../look';
import { Choice, Legend, Split, Unfold, errorText, toast } from './betterParts';

export const MIN_SCORED = 10;
const VERDICTS = ['useful', 'weak', 'withdraw'] as const;
const TINT: Record<HealthVerdict, string> = {
  useful: 'color-mix(in srgb, var(--color-status-success) 66%, transparent)',
  weak: 'color-mix(in srgb, var(--color-status-warning) 66%, transparent)',
  withdraw: 'color-mix(in srgb, var(--color-status-error) 62%, transparent)',
};
const TONE: Record<HealthVerdict, string> = { useful: 'good', weak: 'soon', withdraw: 'bad' };
const STALE_MS = 24 * 3600 * 1000;
const pct = (v: number) => Math.round(v * 100);
const enough = (d: HealthDestination) => d.rate != null && d.scored >= MIN_SCORED;
/** Below its target, with enough read to say so. */
export const isLow = (d: HealthDestination) => enough(d) && (d.rate ?? 0) < d.target;

export function BetterUseful({ q, window, onWindow }: { q: UseQueryResult<CognitionHealth>; window: HealthWindow; onWindow: (w: HealthWindow) => void }) {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const recheck = useMutation({ mutationFn: () => ingestionService.recheckHealth(), onError: (e) => toast(errorText(e), 'warning'),
    onSettled: () => { void qc.invalidateQueries({ queryKey: ['ingestion', 'cognition-health'] }); } });
  // which places are open stays, whichever days are shown
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  const turn = (key: string) => setOpen((s) => new Set(s.has(key) ? [...s].filter((k) => k !== key) : [...s, key]));
  const data = q.data;
  const running = !!data?.running || recheck.isPending;
  const rate = data?.value.rate ?? null;
  const gap = data && rate != null ? pct(data.value.target) - Math.round(rate * 1000) / 10 : 0;
  return (
    <section className="bv-below" data-testid="better-useful">
      <Section icon={gap > 0 ? 'flag' : 'verified'} hue={rate == null ? 5 : gap > 0 ? 'soon' : 1} title={<span data-testid="better-useful-line">
        {!data ? t('ui.BetterView.usefulName') : rate == null ? t('cogHealth.line.notEnough') : t('ui.BetterView.useful', { pct: Math.round(rate * 1000) / 10 })}</span>}>
        <Choice<HealthWindow> value={window} onChange={onWindow} label={t('ui.BetterView.usefulName')} testid="better-window"
          items={[{ key: '7d', label: t('cogHealth.w7d') }, { key: '30d', label: t('cogHealth.w30d') }]} />
      </Section>
      {!data && (q.isError
        ? <OverlayError testid="better-health-error" retryTestid="better-health-retry" message={t('cogHealth.loadFailed')} onRetry={() => { void q.refetch(); }} />
        : <OverlayLoading testid="better-health-loading" />)}
      {data && (
        <div className="lk-card">
          <div className="bv-under">
            {rate != null && <span data-testid="better-target"><Tag icon={gap > 0 ? 'south' : 'check'} hue={gap > 0 ? 'soon' : 'good'}>
              {gap > 0 ? t('cogHealth.below', { pts: gap.toFixed(1).replace(/\.0$/, '') }) : t('cogHealth.onTarget')}{' · '}{t('cogHealth.target', { pct: pct(data.value.target) })}</Tag>
              {' '}{t('cogHealth.scored', { n: data.value.scored })}</span>}
            <Trend weeks={data.value.trend} target={data.value.target} />
            <span className="lk-gap" />
            <Stamp at={data.generatedAt} lang={i18n.language} />
            <Act small icon="refresh" disabled={running} onClick={() => recheck.mutate()} data-testid="better-recheck">{running ? t('cogHealth.running') : t('cogHealth.recheck')}</Act>
          </div>
          <div className="lk-rows">
          {[...data.value.destinations].sort((a, b) => Number(enough(b)) - Number(enough(a)) || (enough(a) ? (b.rate ?? 0) - (a.rate ?? 0) : b.scored - a.scored))
            .map((d) => <Place key={d.key} d={d} open={open.has(d.key)} onToggle={() => turn(d.key)} />)}
          </div>
          <Reading data={data}><Legend testid="better-verdict-legend" parts={VERDICTS.map((v) => ({ key: v, size: 0, tint: TINT[v], label: t(`cogHealth.verdict.${v}`) }))} /></Reading>
        </div>
      )}
    </section>
  );
}

function Stamp({ at, lang }: { at: string | null; lang: string }) {
  const { t } = useTranslation();
  if (!at) return <span data-testid="better-stamp">{t('cogHealth.neverRun')}</span>;
  const when = new Date(at).toLocaleString(lang, { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  const ago = agoText(t, at);
  const stale = Date.now() - new Date(at).getTime() > STALE_MS;
  return <span className="bv-tone" data-tone={stale ? 'soon' : undefined} data-stale={stale} data-testid="better-stamp">{ago ? t('cogHealth.stamp', { at: when, ago }) : t('cogHealth.stampAt', { at: when })}</span>;
}

/** The share week by week, from 70% up: below that a bar is only its stub. */
function Trend({ weeks, target }: { weeks: CognitionHealth['value']['trend']; target: number }) {
  if (weeks.length < 2) return null;
  const say = (w: typeof weeks[number]) => `${w.week} ${w.rate == null ? '—' : `${pct(w.rate)}%`} (${w.scored})`;
  return (
    <span className="bv-spark" role="img" aria-label={weeks.map(say).join(', ')} data-testid="better-useful-weeks">
      {weeks.map((w) => <i key={w.week} title={say(w)} data-low={(w.rate != null && w.rate < target) || undefined} style={{ height: w.rate == null ? 2 : Math.max(3, ((w.rate - 0.7) / 0.3) * 18) }} />)}
    </span>
  );
}

function Place({ d, open, onToggle }: { d: HealthDestination; open: boolean; onToggle: () => void }) {
  const { t } = useTranslation();
  const name = t(`cogHealth.dest.${d.key}`, { defaultValue: d.key });
  const said = VERDICTS.map((v) => `${t(`cogHealth.verdict.${v}`)} ${d[v]}`).join(' · ');
  return (
    <Open className="bv-place" open={open} onToggle={onToggle} buttonTestid={`better-place-${d.key}`} data-few={enough(d) ? undefined : ''}
      row={<>
        <span>{name}</span>
        <Split label={said} tick={d.target} parts={VERDICTS.map((v) => ({ key: v, size: d[v], tint: TINT[v] }))} />
        <b className="bv-tone" data-tone={isLow(d) ? 'soon' : undefined}>{enough(d) ? `${pct(d.rate ?? 0)}%` : t('cogHealth.fewSamples')}</b>
        <small>{t('cogHealth.scored', { n: d.scored })}</small>
      </>}>
      <div data-testid={`better-samples-${d.key}`}>
        <p className="pl-quiet">{[t(`cogHealth.group.${d.group}`), t('cogHealth.target', { pct: pct(d.target) }), said, t('ui.BetterView.written', { count: d.written, n: d.written.toLocaleString() })].join(' · ')}</p>
        {d.samples.length ? d.samples.map((s) => <Sample key={s.unitId} s={s} />) : <p className="bv-none">{t('cogHealth.value.noSamples')}</p>}
      </div>
    </Open>
  );
}

function Sample({ s }: { s: HealthDestination['samples'][number] }) {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const zh = (i18n.language || '').startsWith('zh');
  const set = useMutation({ mutationFn: (v: HealthVerdict) => ingestionService.setHealthVerdict(s.unitId, v), onError: (e) => toast(errorText(e), 'warning'),
    onSettled: () => { void qc.invalidateQueries({ queryKey: ['ingestion', 'cognition-health'] }); } });
  const shown = s.userVerdict ?? s.verdict;
  return (
    <article className="bv-sample" data-testid={`better-sample-${s.unitId}`}>
      <p><b>{s.title}</b>{s.project && <span> · {s.project}</span>}</p>
      <p><span className="bv-tone" data-tone={TONE[shown]}>{t(`cogHealth.verdict.${shown}`)}</span>{' · '}
        {s.userVerdict && <>{t('cogHealth.value.judgeSaid', { verdict: t(`cogHealth.verdict.${s.verdict}`) })} · </>}
        {s.klass && s.verdict === 'withdraw' && <>{t(`cogHealth.klass.${s.klass}`)} · </>}{zh ? s.reasonZh || s.reasonEn : s.reasonEn || s.reasonZh}</p>
      <div className="lk-acts">
        <span className="pl-quiet">{t('ui.BetterView.yourVerdict')}</span>
        <Choice<HealthVerdict> value={s.userVerdict ?? null} onChange={(v) => set.mutate(v)} disabled={set.isPending} label={t('ui.BetterView.yourVerdict')} testid={`better-verdict-${s.unitId}`}
          items={VERDICTS.map((v) => ({ key: v, label: t(`cogHealth.verdict.${v}`) }))} />
      </div>
    </article>
  );
}

/** What the model that scored them says about them, on what it rests, and how often the person
 *  agreed; opened under the line it stands on (`children`: what the colours mean). */
function Reading({ data, children }: { data: CognitionHealth; children: ReactNode }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  if (!data.reading) return <div className="bv-reading">{children}</div>;
  const part = (i18n.language || '').startsWith('zh') ? data.reading.zh : data.reading.en;
  const { rate, judgedByPerson: n } = data.agreement;
  return (
    <div className="bv-reading" data-testid="better-reading">
      <div>{children}<Unfold open={open} onClick={() => setOpen(!open)} testid="better-reading-toggle">{t('cogHealth.reading.title')}</Unfold></div>
      {open && <div className="bv-said">
      {[...part.seen, ...part.why].map((p, i) => <p key={i}>{p}</p>)}
      {part.suggest.length > 0 && <ol className="bv-list">{part.suggest.map((p, i) => <li key={i}>{p}</li>)}</ol>}
      <p className="pl-quiet">{t('cogHealth.reading.basis', { scored: data.reading.basis.scored, checks: data.reading.basis.checks })}{' '}
        {rate == null ? t('cogHealth.reading.noAgreement', { n }) : t('cogHealth.reading.agreement', { pct: pct(rate), n })}</p>
      </div>}
    </div>
  );
}
