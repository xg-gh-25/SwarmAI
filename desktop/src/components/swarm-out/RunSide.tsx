/**
 * What stands at the side of a run, on its page and in its pop-up, under the rest where there is
 * no room: the run's way with its times, what it was asked once it ended (``task``), and as tiles
 * the automatic checks, opened in place (open from the start when one is missing), and its
 * records, each opened in the main column. It never says the state again: what the run waits for
 * is its card's (./RunStateBar).
 *
 * @exports RunSide
 */
import { lazy, Suspense, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutAsk, SwarmOutDecision, SwarmOutOwner, SwarmOutResult, SwarmOutOpenRun } from '../../services/swarmOut';
import { Icon, Tile, type Hue } from '../look';
import { PopSection } from './popParts';
import { checkGroups, runProgress } from './runProgress';
import type { RecordKey } from './RunRecord';

// only a merged run shows it: kept out of the startup chunk
const ShipChip = lazy(() => import('../ship/ShipChip').then((m) => ({ default: m.ShipChip })));

const STEP_ICON = { done: 'check_circle', on: 'pending', ahead: 'radio_button_unchecked' };
const RECORD_ICON: Record<RecordKey, string> = { autonomy: 'balance', process: 'footprint', cost: 'payments', lessons: 'school', timings: 'schedule_send' };

export function RunSide({ r, res, hue, owner, decisions, task, records, open, onOpen, asks, now }: {
  r: SwarmOutOpenRun; res: SwarmOutResult | null;
  /** whose turn it is: what marks the step the run stands at */
  hue?: Hue;
  owner: SwarmOutOwner | null | undefined; decisions: SwarmOutDecision[] | null;
  task?: ReactNode;
  records: { key: RecordKey; figure: string }[]; open: RecordKey | null; onOpen: (k: RecordKey) => void;
  asks: SwarmOutAsk[];
  now: number;
}) {
  const { t } = useTranslation();
  const steps = runProgress(t, r, now, { owner, decisions, asks });
  const checks = checkGroups(res);
  return (
    <>
      <PopSection title={t('swarmOut.pop.progress')}>
        <ol className="rp-steps" data-testid="swarm-out-card-track">
          {steps.map((s) => (
            <li key={s.key} data-hue={s.state === 'on' ? hue : undefined} aria-current={s.state === 'on' ? 'step' : undefined} data-testid="swarm-out-card-station" data-station={s.key} data-state={s.state}>
              <Icon n={STEP_ICON[s.state]} size="xs" />
              <span>{s.label}</span>
              {s.detail && <small>{s.detail}</small>}
              {/* a merged run: where its change stands after that (pushed, CI, shipped) */}
              {s.key === 'land' && r.settle?.code === 'landed' && (
                <Suspense fallback={null}>
                  <span className="rp-ship">
                    <ShipChip owner={{ kind: 'dispatch', id: r.dispatch_id }} landedAt={r.settle.settled?.at ?? null}
                      repoNames={(r.repos ?? []).map((x) => x.name || x.dir.split(/[\\/]/).filter(Boolean).pop() || x.dir)} testid="swarm-out-card-ship" />
                  </span>
                </Suspense>
              )}
            </li>
          ))}
        </ol>
      </PopSection>
      {task}
      {(checks.length > 0 || records.length > 0) && (
        <PopSection title={t('swarmOut.pop.record.title')}>
          <div className="rp-tiles">
            {checks.length > 0 && <Checks key={r.dispatch_id} groups={checks} res={res} />}
            {records.length > 0 && (
              <div className="rp-tiles" data-testid="swarm-out-review-records">
                {records.map((x) => (
                  <Tile key={x.key} icon={RECORD_ICON[x.key]} hue={5} label={t(`swarmOut.pop.record.${x.key}`)} count={x.figure || undefined}
                    onClick={() => onOpen(x.key)} aria-pressed={open === x.key} data-testid={`swarm-out-review-tab-${x.key}`} />
                ))}
              </div>
            )}
          </div>
        </PopSection>
      )}
    </>
  );
}

function Checks({ groups, res }: { groups: ReturnType<typeof checkGroups>; res: SwarmOutResult | null }) {
  const { t } = useTranslation();
  const missed = groups.some((c) => c.missed);
  const [pick, setPick] = useState<boolean | null>(null);
  const open = pick ?? missed;
  // the ones not run again on the newest upstream, by the commit they ran on
  const carried = new Map<string, { ids: string[]; came: number }>();
  for (const c of res?.checks ?? []) {
    if (c.status !== 'ran' || !c.carried) continue;
    const at = c.carried.commit?.slice(0, 9) ?? '';
    carried.set(`${at} ${c.carried.came}`, { came: c.carried.came, ids: [...(carried.get(`${at} ${c.carried.came}`)?.ids ?? []), c.id] });
  }
  const count = (ok: boolean) => groups.reduce((n, c) => n + (ok && c.missed ? 0 : c.ids.length), 0);
  // how they are known is read with the number, opened or not
  const known = res?.checks_inferred === true ? <small data-testid="swarm-out-review-checks-inferred">{t('swarmOut.review.check.inferred')}</small>
    : res?.checks_from_record === true ? <small data-testid="swarm-out-review-checks-recorded">{t('swarmOut.review.check.fromRecord')}</small> : null;
  return (
    <div data-testid="swarm-out-review-acceptance">
      <Tile icon="fact_check" hue={missed ? 'soon' : 5} label={<>{t('swarmOut.pop.checks.title')}{known}</>} count={`${count(true)} / ${count(false)}`} open={open} onClick={() => setPick(!open)} data-testid="swarm-out-review-checks" />
      {open && (
        <div className="rp-checks">
          {groups.map((c) => (
            <div key={c.status} data-testid="swarm-out-review-check" data-status={c.status} data-ok={!c.missed} data-hue={c.missed ? 'soon' : undefined} title={c.missed ? undefined : c.ids.join(', ')}>
              <span>{t(`swarmOut.pop.checks.${c.status}`)}</span><span>{t('swarmOut.pop.checks.n', { count: c.ids.length })}</span>
              {c.missed && <small>{c.ids.join(', ')}</small>}
              {c.status === 'ran' && [...carried].map(([key, x]) => (
                <small key={key} data-testid="swarm-out-review-check-carried">
                  {t(key.startsWith(' ') ? 'swarmOut.pop.checks.carriedOpen' : 'swarmOut.pop.checks.carried', { ids: x.ids.join(', '), commit: key.split(' ')[0], count: x.came })}
                </small>
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
