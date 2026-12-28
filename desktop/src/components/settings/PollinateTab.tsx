/**
 * PollinateTab (Settings, Quality) — how well the decks, posters, pages and videos Swarm makes
 * pass their own checks (GET /pollinate/eval). On top the share of revisions whose first cut
 * passed, 15 days against the 15 before, with a bar per day; then four numbers, which checks fail
 * most and what the guard stopped. A stopped change opens its work on the Outputs page, when it
 * has a file to show.
 *
 * With no work registered there is nothing to measure, and nothing is asked for.
 *
 * @exports PollinateTab
 */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { OverlayEmpty, OverlayError, OverlayLoading } from '../layout/OverlayState';
import { overlayQuery } from '../layout/overlayQueries';
import { Chevron, Section } from '../look';
import { pageFiles } from '../places/pageFiles';
import { Stale, whyUnread } from './SurfaceFrame';
import './surface.css';
import './pollinate.css';
import type { PollinateEval } from '../../services/pollinate';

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
    <div data-testid="eval-pollinate">
      {!failed && <Stale q={[works, q]} />}
      {failed ? <OverlayError testid="pollinate-eval-error" retryTestid="pollinate-eval-retry" message={whyUnread(failed.error, t('ui.navTable.osEval'), t)} onRetry={() => { void failed.refetch(); }} />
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
  const prev = e.rate.prev;
  return (
    <div data-testid="pollinate-eval">
      <section className="lk-focus sf-answer" data-hue={!cur || !prev ? 'off' : cur.pct < prev.pct ? 'soon' : 'good'}>
        <h3 data-testid="pollinate-eval-rate">{cur ? `${cur.pct}%` : '—'}{cur && <small> · {cur.passed} / {cur.revisions}</small>}</h3>
        <p className="sf-body">{t('ui.PollinateTab.rate', { days: e.days })}</p>
        <p className="sf-note">{t('ui.PollinateTab.before', { days: e.days })} {prev ? `${prev.pct}%` : '—'}</p>
        <div className="po-bars" aria-hidden>
          {e.daily.map((d, i) => (
            <div key={d.date} data-before={i < half || undefined}
              title={`${d.date} · ${t('ui.PollinateTab.first')} ${d.firstPass} · ${t('ui.PollinateTab.later')} ${d.later} · ${t('ui.PollinateTab.not')} ${d.notPassed}`}>
              {([['off', d.notPassed], ['soon', d.later], ['good', d.firstPass]] as const).map(([hue, x]) => x > 0 && <i key={hue} data-hue={hue} style={{ height: `${(x / max) * 100}%` }} />)}
            </div>
          ))}
        </div>
        <ul className="sr-only">
          {e.daily.map((d) => <li key={d.date}>{`${d.date}: ${t('ui.PollinateTab.first')} ${d.firstPass}, ${t('ui.PollinateTab.later')} ${d.later}, ${t('ui.PollinateTab.not')} ${d.notPassed}`}</li>)}
        </ul>
        <p className="sf-note po-axis"><span>{t('ui.PollinateTab.ago', { days: e.days * 2 })}</span><span>{t('ui.PollinateTab.ago', { days: e.days })}</span><span>{t('ui.PollinateTab.today')}</span></p>
        <p className="sf-note po-legend">
          <span><i data-hue="good" />{t('ui.PollinateTab.first')}</span><span><i data-hue="soon" />{t('ui.PollinateTab.later')}</span><span><i data-hue="off" />{t('ui.PollinateTab.not')}</span>
        </p>
      </section>
      <div className="po-four">
        {four.map(([k, c, p]) => (
          <div key={k} className="lk-card" data-testid="pollinate-eval-number">
            <span className="sf-note">{k}</span><b>{num(c)}</b><span className="sf-note">{t('ui.PollinateTab.before', { days: e.days })} {num(p)}</span>
          </div>
        ))}
      </div>
      {e.checkHits.length > 0 && (
        <section data-testid="pollinate-eval-hits">
          <Section icon="rule" hue={0} title={t('ui.PollinateTab.hits')} />
          <div className="lk-card sf-pad po-hits">
            {e.checkHits.map((h) => (
              <div key={h.check}>
                <span title={h.check}>{t(`ui.PollinateTab.check_${h.check}`, { defaultValue: h.check })}</span><b>{h.count}</b>
                <span className="po-hit" data-hue="run"><i style={{ width: `${(h.count / top) * 100}%` }} /></span>
                <span className="sf-note">{`${h.topTitle} ${h.topCount}`}</span>
              </div>
            ))}
          </div>
        </section>
      )}
      {e.guardList.length > 0 && (
        <section data-testid="pollinate-eval-guard">
          {/* the guard did its job: never the attention colour */}
          <Section icon="shield" hue={5} title={t('ui.PollinateTab.guardList')} count={e.guardList.length} />
          <div className="lk-card"><div className="lk-rows">
            {e.guardList.map((g) => <Stopped key={`${g.path}${g.version}`} g={g} onOpen={wayTo(g.path)} />)}
          </div></div>
        </section>
      )}
    </div>
  );
}

function Stopped({ g, onOpen }: { g: PollinateEval['guardList'][number]; onOpen: (() => void) | null }) {
  const what = (
    <span className="lk-say"><span className="lk-cut2">{g.title} <small className="po-version">{g.version}</small></span>
      <small className="lk-cut2" data-testid="pollinate-guard-why">{g.violations.join(' · ')}</small></span>
  );
  return onOpen
    ? <button type="button" className="lk-row text-left" onClick={onOpen} data-testid="pollinate-guard-open">{what}<Chevron /></button>
    : <div className="lk-row" data-testid="pollinate-guard">{what}</div>;
}
