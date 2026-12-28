/**
 * Evaluation — is the Brain's knowledge healthy, and was it used (GET /ddd/brains/{name}/eval,
 * backend core/brain_eval): two numbers, then what each rests on and what there is to look at
 * (duplicates, uses that were missed, the runs that cited it). What nobody measured says so, a
 * sample too small says how small, never 0.
 *
 * @exports Evaluation, healthLine, healthPct
 */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { BrainEvalReport } from '../../../services/ddd';
import { openOverlayAt } from '../../../utils/overlayTarget';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { Chevron } from '../../look';
import { useOpenDoc } from './brainPageApi';
import { inALine } from './Prose';

const pct = (x: number) => `${Math.round(x * 100)}%`;
const day = (iso: string | null) => (iso ? iso.slice(5, 10) : '—');
const openRun = (id: string) => openOverlayAt('pipeline', id);

/** The share judged useful as it stands on the page's line, or undefined when there is none. */
export const healthPct = (ev: BrainEvalReport | null | undefined): string | undefined => (ev?.health.rate != null ? pct(ev.health.rate) : undefined);

/** The same in a sentence (the map's Eval part). */
export function healthLine(ev: BrainEvalReport, t: TFunction): string {
  const h = ev.health;
  if (h.scored == null) return t('ui.BrainPage.notMeasured');
  return h.rate == null ? t('ui.BrainPage.tooFew', { n: h.scored }) : t('ui.BrainPage.usefulShare', { pct: pct(h.rate) });
}

type Tone = 'good' | 'soon' | undefined;
/** The two headline numbers: what they are, and what they compare to. */
function headlines(ev: BrainEvalReport, t: TFunction): { health: [string, string, Tone]; used: [string, string, Tone] } {
  const h = ev.health, u = ev.used;
  return {
    health: h.scored == null ? ['—', t('ui.BrainPage.notMeasured'), undefined]
      : h.rate == null ? ['—', t('ui.BrainPage.tooFew', { n: h.scored }), undefined]
        : [pct(h.rate), t('ui.BrainPage.healthyVs', { target: pct(h.target), n: h.scored, since: day(h.since) }), h.rate >= h.target ? 'good' : 'soon'],
    used: u.runs === 0 ? ['—', t('ui.BrainPage.usedNoRuns'), undefined]
      : [`${u.citing} / ${u.runs}`, u.rate == null ? t('ui.BrainPage.usedVsFew', { n: u.runs }) : t('ui.BrainPage.usedVs', { pct: pct(u.rate) }), undefined],
  };
}

/** `name`: the Brain's; the places it reports are inside that Brain. */
export function Evaluation({ name, ev, failed, onRetry }: { name: string; ev: BrainEvalReport | null; failed: boolean; onRetry: () => void }) {
  const { t } = useTranslation();
  const doc = useOpenDoc();
  if (!ev) return failed ? <OverlayError compact testid="bm-eval-failed" message={t('ui.BrainPage.evalUnreadable')} onRetry={onRetry} /> : <OverlayLoading label={t('ui.BrainPage.evalReading')} />;
  const { health, used } = headlines(ev, t);
  const inBrain = (rel: string) => `Projects/${name}/${rel}`;
  const h = ev.health, u = ev.used, wu = u.written_used;
  const none = t('ui.BrainPage.notMeasured');
  const wuText = wu == null ? none : wu.mature_written === 0 ? t('ui.BrainPage.writtenUsedYoung', { days: wu.window_days })
    : wu.rate == null ? t('ui.BrainPage.tooFew', { n: wu.mature_written }) : `${pct(wu.rate)} (${wu.mature_used} / ${wu.mature_written})`;
  return (
    <div className="br-eval br-pad" data-testid="bm-eval">
      <section data-testid="bm-eval-health">
        <Top q={t('ui.BrainPage.qHealthy')} v={health} testid="bm-eval-top-health" />
        <p className="pl-quiet">{t('ui.BrainPage.healthHow', { min: h.min_sample })}</p>
        <Fact label={t('ui.BrainPage.factEntries')} value={h.entries == null ? none : h.entries.toLocaleString()} />
        <Fact label={t('ui.BrainPage.factDuplicates')} value={h.duplicates == null ? none : String(h.duplicates.extra)} testid="bm-eval-dups" />
        {h.duplicates && h.duplicates.shown.length > 0 && (
          <Look title={t('ui.BrainPage.dupList', { n: h.duplicates.groups })} testid="bm-eval-duplist">
            {h.duplicates.shown.map((d) => (
              <LookRow key={d.head + d.places[0].rel} title={d.head} sub={d.places.map((p) => `${p.rel.split('/').pop()}:${p.line}`).join(' · ')}
                open={doc.path === inBrain(d.places[0].rel)} onOpen={() => doc.open(inBrain(d.places[0].rel))} />
            ))}
          </Look>
        )}
      </section>
      <section data-testid="bm-eval-used">
        <Top q={t('ui.BrainPage.qUsed')} v={used} testid="bm-eval-top-used" />
        <p className="pl-quiet">{t('ui.BrainPage.usedHow', { days: ev.window_days })}</p>
        <Fact label={t('ui.BrainPage.factWrittenUsed', { days: wu?.window_days ?? 14 })} value={wuText} testid="bm-eval-written-used" />
        <Fact label={t('ui.BrainPage.factMissed')} value={u.missed_total == null ? none : String(u.missed_total)} />
        {u.missed && u.missed.length > 0 && (
          <Look title={t('ui.BrainPage.missedList', { n: u.missed_total ?? u.missed.length })} testid="bm-eval-missed">
            {u.missed.map((m) => <LookRow key={m.unit_id} title={m.title} onOpen={() => openRun(m.run_id)} />)}
          </Look>
        )}
        {u.shown.length > 0 && (
          <Look title={t('ui.BrainPage.runsCited', { n: u.runs })} testid="bm-eval-runs">
            {u.shown.map((r) => (
              <LookRow key={r.run_id} title={r.requirement || r.run_id} testid={`bm-eval-run-${r.run_id}`} onOpen={() => openRun(r.run_id)}
                sub={r.cited.length ? `${t('ui.BrainPage.cited', { n: r.cited.length })} · ${r.cited.map((c) => inALine(c.head).replace(/^\[\w+\]\s*/, '')).join(' · ')}` : t('ui.BrainPage.citedNone')} />
            ))}
          </Look>
        )}
      </section>
    </div>
  );
}

function Top({ q, v: [big, vs, tone], testid }: { q: string; v: [string, string, Tone]; testid: string }) {
  return <div data-testid={testid}><h4 className="br-h">{q}</h4><b className="lk-fig">{big}</b><p className="br-vs" data-tone={tone}>{vs}</p></div>;
}

function Fact({ label, value, testid }: { label: string; value: string; testid?: string }) {
  return <p className="br-fact" data-testid={testid}><span>{label}</span><b>{value}</b></p>;
}

/** What there is to look at under a number. */
function Look({ title, children, testid }: { title: string; children: ReactNode; testid: string }) {
  return <div className="br-look" data-testid={testid}><h5 className="br-h">{title}</h5>{children}</div>;
}

/** A run's request and what it cites can be a page long: two lines of each, the rest on hover. */
function LookRow({ title, sub, open, onOpen, testid }: { title: string; sub?: string; open?: boolean; onOpen: () => void; testid?: string }) {
  return (
    <button type="button" className="lk-row pl-file text-left" data-open={open || undefined} title={[title, sub].filter(Boolean).join('\n')} onClick={onOpen} data-testid={testid}>
      <span className="lk-say"><span className="lk-cut2">{title}</span>{sub && <small className="lk-cut2">{sub}</small>}</span><Chevron />
    </button>
  );
}
