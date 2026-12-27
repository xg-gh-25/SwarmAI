/**
 * betterLearned — what was learned in 24 hours, 7 or 30 days, under BetterView's quiet line:
 * how much against the time before and where most of it came from; a bar for each day (hour)
 * split by source; the files every reply carries and what got into them; the Brains, most
 * first; then every unit (betterUnits). A file or a Brain chosen shows its units, whatever
 * their age. At the end how the store is doing (betterAudit).
 *
 * @exports BetterLearned
 */
import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { IngestionWindow, LandedOverview, SourceGroup } from '../../../services/ingestion';
import { Segmented } from '../../overlay';
import { fmt } from '../../layout/cdfText';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { BetterAudit } from './betterAudit';
import { Legend, Split } from './betterParts';
import { SOURCE_ORDER, SOURCE_TINT, bucketLabel, buildBrains, sourcesOf, verdictSentence, type Focus } from './betterLearnedData';
import { BetterUnits } from './betterUnits';

const EVERY_TURN_SHOWN = ['EVOLUTION', 'TIMELINE', 'MEMORY'];
/** shown only when something got into them */
const EVERY_TURN_MORE = ['STEERING', 'USER', 'TOOLS'];

export function BetterLearned() {
  const { t } = useTranslation();
  const [window, setWindow] = useState<IngestionWindow>('7d');
  const [focus, setFocus] = useState<Focus>({});
  const q = useQuery(overlayQuery.learned(window));
  const pick = (next: Focus) => setFocus((now) => (now.label === next.label ? {} : next));
  return (
    <div data-testid="better-learned">
      <div role="group" aria-label={t('ui.BetterView.learnedName')}><Segmented value={window} onChange={(w) => { setWindow(w); setFocus({}); }}
        options={(['24h', '7d', '30d'] as const).map((key) => ({ key, label: t(`cdf.w${key}`), testid: `better-learned-${key}` }))} /></div>
      {!q.data && (q.isError
        ? <OverlayError compact className="my-4" testid="better-learned-error" message={t('ingestion.loadFailed')} onRetry={() => { void q.refetch(); }} />
        : <OverlayLoading testid="better-learned-loading" />)}
      {q.data && <><Summary data={q.data} window={window} /><EveryTurn data={q.data} focus={focus} onPick={pick} /><Brains data={q.data} focus={focus} onPick={pick} /></>}
      <BetterUnits window={window} focus={focus} onClearFocus={() => setFocus({})} />
      <BetterAudit overview={q.data} window={window} />
    </div>
  );
}

function Summary({ data, window }: { data: LandedOverview; window: IngestionWindow }) {
  const { t } = useTranslation();
  const learned = data.totals.new + data.totals.adds;
  const prev = data.previous?.learned ?? null;
  const bySource = sourcesOf(data);
  const { series, steps } = data;
  const max = Math.max(1, ...series.map((p) => p.learned));
  const change = prev ? Math.round(((learned - prev) / prev) * 100) : 0;
  const was = prev == null ? t('cdf.dash.noPrevious') : `${change ? `${change > 0 ? '▲' : '▼'} ${Math.abs(change)}% · ` : ''}${t(`cdf.dash.was${window}`, { n: fmt(prev) })}`;
  const sentence = verdictSentence(t, data, window);
  const facts = [['reinforced', data.totals.reinforced], ['known', steps.known], ['notKept', Math.max(0, data.totals.notKept - steps.known)], ['moved', steps.moved]] as const;
  const named = (i: number) => window === '7d' || i === 0 || i === series.length - 1 || i === Math.floor(series.length / 2);
  return (
    <div className="bv-block" data-testid="better-learned-summary">
      <p className="bv-lead"><b data-testid="better-learned-count">{fmt(learned)}</b> {t(`cdf.dash.learnedIn${window}`)}<small data-testid="better-learned-was">{was}</small></p>
      {sentence && <p className="bv-text" data-testid="better-learned-sentence">{sentence}</p>}
      <p className="bv-facts" data-testid="better-learned-facts">{facts.map(([k, n]) => <span key={k}>{t(`cdf.fact.${k}`)} <b>{fmt(n)}</b></span>)}</p>
      <div className="bv-hist" role="group" aria-label={t('cdf.dash.barsLabel')}>
        {series.map((p, i) => {
          const split = p.learnedBySource ?? ({} as Record<SourceGroup, number>);
          const parts = SOURCE_ORDER.filter((s) => (split[s] ?? 0) > 0);
          const tip = [t('cdf.dash.barTipLearned', { when: bucketLabel(p.bucket, window), learned: fmt(p.learned) }), ...parts.map((s) => `${t(`cdf.src.${s}`)} ${fmt(split[s])}`)].join(' · ');
          return (
            <div key={p.bucket} role="img" aria-label={tip} title={tip} data-testid="better-learned-bar">
              <span>{parts.map((s) => <i key={s} data-source={s} style={{ height: `${Math.max(2, (split[s] / max) * 100)}%`, background: SOURCE_TINT[s] }} />)}</span>
              <small>{named(i) ? bucketLabel(p.bucket, window) : ''}</small>
            </div>
          );
        })}
      </div>
      <Legend testid="better-learned-legend" parts={SOURCE_ORDER.filter((s) => bySource[s] > 0).map((s) => ({ key: s, size: bySource[s], value: fmt(bySource[s]), tint: SOURCE_TINT[s], label: t(`cdf.src.${s}`) }))} />
    </div>
  );
}

function EveryTurn({ data, focus, onPick }: { data: LandedOverview; focus: Focus; onPick: (f: Focus) => void }) {
  const { t } = useTranslation();
  const into = (store: string) => {
    const rows = data.landed.filter((r) => r.store === store);
    return { n: rows.reduce((s, r) => s + r.written, 0), path: rows.find((r) => r.path)?.path ?? `.context/${store}.md` };
  };
  return (
    <section className="bv-block" data-testid="better-learned-every">
      <h4 className="bv-label">{t('cdf.zone.everyTurn')}</h4>
      {[...EVERY_TURN_SHOWN, ...EVERY_TURN_MORE.filter((s) => into(s).n > 0)].map((store) => {
        const { n, path } = into(store);
        const label = t(`cdf.store.${store}`, { defaultValue: store });
        return (
          <button key={store} type="button" className="pl-file" data-open={focus.label === label || undefined} aria-pressed={focus.label === label}
            onClick={() => onPick({ path, label })} data-testid={`better-every-${store}`}>
            <span>{label}<span className="bv-role">{t(`cdf.everyTurn.${store}`)}</span></span><small>{fmt(n)}</small></button>
        );
      })}
      {data.steps.moved > 0 && <p className="bv-none" data-testid="better-moved">{t('cdf.movedNote', { n: fmt(data.steps.moved) })}</p>}
    </section>
  );
}

function Brains({ data, focus, onPick }: { data: LandedOverview; focus: Focus; onPick: (f: Focus) => void }) {
  const { t } = useTranslation();
  const { rows, idle } = useMemo(() => buildBrains(t, data), [t, data]);
  const max = Math.max(1, ...rows.map((r) => r.count));
  return (
    <section className="bv-block" data-testid="better-learned-brains">
      <h4 className="bv-label">{t('cdf.zone.brains')}</h4>
      {rows.length === 0 && <p className="bv-none">{t('cdf.landedEmpty')}</p>}
      {rows.map((r) => (
        <button key={r.key} type="button" className="bv-row" data-row data-open={focus.label === r.focus.label || undefined} aria-pressed={focus.label === r.focus.label}
          onClick={() => onPick(r.focus)} data-testid={`better-brain-${r.key}`}>
          <span>{r.name}<small data-testid="better-brain-files">{[r.sub, ...r.items.map((x) => `${x.label} ${fmt(x.n)}`)].filter(Boolean).join(' · ')}{r.more > 0 && ` · ${t('cdf.brains.moreSubjects', { count: r.more })}`}</small></span>
          <Split thin of={max} parts={[{ key: 'n', size: r.count, tint: 'color-mix(in srgb, var(--color-zone-cognitive) 75%, transparent)' }]} /><b>{fmt(r.count)}</b>
        </button>
      ))}
      {idle.length > 0 && <p className="bv-none" data-testid="better-brains-idle">{t('cdf.brains.idle', { count: idle.length, names: idle.join(' · ') })}</p>}
    </section>
  );
}
