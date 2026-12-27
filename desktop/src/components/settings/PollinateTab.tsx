/**
 * PollinateTab (Settings, Quality) — how well the decks, posters, pages and videos Swarm makes pass their own
 * checks (GET /pollinate/eval): the share of revisions whose first cut passed, 15 days against
 * the 15 before, a bar per day, four numbers, which checks fail most and what the guard
 * stopped. A stopped change opens its work on the Outputs page, when it has a file to show.
 *
 * With no work registered there is nothing to measure, and nothing is asked for.
 *
 * @exports PollinateTab
 */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { OverlayEmpty, OverlayError, OverlayLoading } from '../layout/OverlayState';
import { overlayQuery } from '../layout/overlayQueries';
import { SectionLabel } from '../overlay';
import { pageFiles } from '../places/pageFiles';
import { classifyLoadError } from '../../services/api';
import type { PollinateEval } from '../../services/pollinate';

const muted = 'text-[var(--color-text-muted)]';
const dim = 'text-[var(--color-text-dim)]';

export function PollinateTab({ onOutputs }: {
  /** go to Outputs, at the decks and videos */
  onOutputs?: () => void;
}) {
  const { t } = useTranslation();
  const works = useQuery(overlayQuery.pollinateWorks());
  const any = (works.data?.works.length ?? 0) > 0;
  const q = useQuery({ ...overlayQuery.pollinateEval(), enabled: any });
  const failed = works.isError && !works.data ? works : q.isError && !q.data ? q : null;
  const wayTo = (path: string) => {
    const w = works.data?.works.find((x) => x.path === path);
    const file = w?.inWorkspace ? w.mainOutput : null;
    // Outputs opens with this file beside it, and says the rest about it
    return w && file && onOutputs ? () => { pageFiles.open('outputs', { path: file, title: w.title }); onOutputs(); } : null;
  };
  return (
    <div className="mx-auto max-w-[980px] px-7 pb-16 pt-4" data-testid="eval-pollinate">
      {failed ? <OverlayError testid="pollinate-eval-error" retryTestid="pollinate-eval-retry" message={classifyLoadError(failed.error, 'eval')} onRetry={() => { void failed.refetch(); }} />
        : works.data && !any ? <OverlayEmpty testid="pollinate-eval-empty">{t('ui.PollinateTab.empty')}</OverlayEmpty>
          : q.data ? <Numbers e={q.data} wayTo={wayTo} /> : <OverlayLoading testid="pollinate-eval-loading" />}
    </div>
  );
}

function Numbers({ e, wayTo }: { e: PollinateEval; wayTo: (path: string) => (() => void) | null }) {
  const { t } = useTranslation();
  const max = Math.max(1, ...e.daily.map((d) => d.firstPass + d.later + d.notPassed));
  const half = Math.floor(e.daily.length / 2);
  const cur = e.rate.cur;
  const num = (v: number | null) => (v == null ? '—' : String(Math.round(v * 10) / 10));
  const four: [string, number | null, number | null][] = [
    [t('ui.PollinateTab.works'), e.worksChanged.cur, e.worksChanged.prev],
    [t('ui.PollinateTab.versions'), e.versionsMedian.cur, e.versionsMedian.prev],
    [t('ui.PollinateTab.person'), e.personVersions.cur, e.personVersions.prev],
    [t('ui.PollinateTab.guard'), e.guardBlocks.cur, e.guardBlocks.prev],
  ];
  const top = e.checkHits[0]?.count ?? 1;
  const box = 'so-card rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]';
  return (
    <div data-testid="pollinate-eval">
      <section className={`${box} px-[18px] py-4`}>
        <div className="flex items-baseline gap-3 flex-wrap">
          <span className="text-display font-semibold tabular-nums" data-testid="pollinate-eval-rate">
            {cur ? `${cur.pct}%` : '—'}
            {cur && <span className={`text-title font-normal ${dim}`}> · {cur.passed} / {cur.revisions}</span>}
          </span>
          <span className="flex-1 text-body">{t('ui.PollinateTab.rate', { days: e.days })}</span>
          <span className={`text-small px-2 py-px rounded-full bg-[var(--color-bg-chrome)] ${muted}`}>
            {t('ui.PollinateTab.before', { days: e.days })} {e.rate.prev ? `${e.rate.prev.pct}%` : '—'}
          </span>
        </div>
        <div className="flex items-end gap-[3px] h-[84px] mt-[18px] border-b border-[var(--color-border)]" aria-hidden>
          {e.daily.map((d, i) => {
            const h = (x: number) => `${(x / max) * 80}px`;
            return (
              <div key={d.date} className={`flex-1 flex flex-col justify-end h-full ${i < half ? 'opacity-40' : ''} ${i === half ? 'border-l border-dashed border-[var(--color-border)]' : ''}`}
                title={`${d.date} · ${t('ui.PollinateTab.first')} ${d.firstPass} · ${t('ui.PollinateTab.later')} ${d.later} · ${t('ui.PollinateTab.not')} ${d.notPassed}`}>
                {d.notPassed > 0 && <i className="block" style={{ height: h(d.notPassed), background: 'color-mix(in srgb, var(--color-text-dim) 70%, transparent)' }} />}
                {d.later > 0 && <i className="block" style={{ height: h(d.later), background: 'var(--color-status-warning)' }} />}
                {d.firstPass > 0 && <i className="block rounded-t-[2px]" style={{ height: h(d.firstPass), background: 'var(--color-status-success)' }} />}
              </div>
            );
          })}
        </div>
        <div className={`flex justify-between mt-1 text-meta ${dim}`}>
          <span>{t('ui.PollinateTab.ago', { days: e.days * 2 })}</span><span>{t('ui.PollinateTab.ago', { days: e.days })}</span><span>{t('ui.PollinateTab.today')}</span>
        </div>
        <div className={`flex flex-wrap gap-x-4 gap-y-1 mt-2 text-small ${muted}`}>
          <span><i className="inline-block w-2 h-2 rounded-sm mr-1.5" style={{ background: 'var(--color-status-success)' }} />{t('ui.PollinateTab.first')}</span>
          <span><i className="inline-block w-2 h-2 rounded-sm mr-1.5" style={{ background: 'var(--color-status-warning)' }} />{t('ui.PollinateTab.later')}</span>
          <span><i className="inline-block w-2 h-2 rounded-sm mr-1.5" style={{ background: 'color-mix(in srgb, var(--color-text-dim) 70%, transparent)' }} />{t('ui.PollinateTab.not')}</span>
        </div>
      </section>
      <div className={`grid gap-2.5 mt-2.5 grid-cols-[repeat(auto-fit,minmax(150px,1fr))]`}>
        {four.map(([k, c, p]) => (
          <div key={k} className={`${box} px-3.5 py-3`} data-testid="pollinate-eval-number">
            <div className={`text-small ${muted}`}>{k}</div>
            <div className="text-title font-semibold tabular-nums">{num(c)}</div>
            <div className={`text-small ${dim}`}>{t('ui.PollinateTab.before', { days: e.days })} {num(p)}</div>
          </div>
        ))}
      </div>
      {e.checkHits.length > 0 && (
        <section className={`${box} px-[18px] py-4 mt-2.5`} data-testid="pollinate-eval-hits">
          <div className="flex items-baseline gap-2 mb-2">
            <span className="text-body font-semibold">{t('ui.PollinateTab.hits')}</span>
          </div>
          <div className="flex flex-col gap-[7px]">
            {e.checkHits.map((h, i) => (
              <div key={h.check} className={`grid items-center gap-3 text-body grid-cols-[110px_minmax(0,1fr)_minmax(40px,200px)]`}>
                <span className="font-mono text-small text-[var(--color-text-secondary)]">{h.check}</span>
                <span className="h-1.5 rounded bg-[var(--color-hover)] overflow-hidden">
                  <i className="block h-full" style={{ width: `${(h.count / top) * 100}%`, background: i === 0 ? 'var(--color-status-running)' : 'color-mix(in srgb, var(--color-status-running) 55%, transparent)' }} />
                </span>
                <span className={`text-small truncate ${muted}`}><b className="font-semibold tabular-nums text-[var(--color-text-secondary)]">{h.count}</b>
                  {` · ${h.topTitle} ${h.topCount}`}</span>
              </div>
            ))}
          </div>
        </section>
      )}
      {e.guardList.length > 0 && (
        <section className="mt-8" data-testid="pollinate-eval-guard">
          <SectionLabel right={e.guardList.length}>{t('ui.PollinateTab.guardList')}</SectionLabel>
          {e.guardList.map((g) => <Stopped key={`${g.path}${g.version}`} g={g} onOpen={wayTo(g.path)} />)}
        </section>
      )}
    </div>
  );
}

function Stopped({ g, onOpen }: { g: PollinateEval['guardList'][number]; onOpen: (() => void) | null }) {
  const { t } = useTranslation();
  const row = 'w-full text-left grid grid-cols-[minmax(0,1fr)_auto] gap-3 px-2 py-2 -mx-2 rounded-md text-body';
  const what = (
    <div className="min-w-0">
      <div className="truncate">{g.title} <span className={`text-small tabular-nums ${muted}`}>· {g.version}</span></div>
      {/* the guard did its job: muted, never the attention colour */}
      <div className="text-small text-[var(--color-text-secondary)] truncate" data-testid="pollinate-guard-why">{g.violations.join(' · ')}</div>
    </div>
  );
  if (!onOpen) return <div className={row} data-testid="pollinate-guard">{what}</div>;
  return (
    <button type="button" onClick={onOpen} data-testid="pollinate-guard-open" className={`${row} cursor-pointer hover:bg-[var(--color-hover)]`}>
      {what}<span className={`text-small ${muted}`}>{t('ui.PollinateTab.open')} ›</span>
    </button>
  );
}
