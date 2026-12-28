/**
 * WorkPanel — what a Pollinate work holds besides the file on screen, read from one record
 * (GET /pollinate/works/view, core/pollinate_works.work_view): where it is now, the newest
 * version's checks, and one list at a time: its pages (the ones the open revision changes
 * outlined) or a video's scenes, the checks' findings, the brief, the versions, the outputs.
 * A page, a scene or an output opens in the file's place. It writes nothing.
 *
 * A failed check, a failed version or a stopped change is the agent's to fix, never the
 * person's: muted marks, never the attention or error colour.
 *
 * @exports WorkPanel
 */
import { useLayoutEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { assetThumbUrl, type PollinateWork, type PollinateWorkView } from '../../../services/pollinate';
import { Act, Chevron } from '../../look';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { overlayQuery } from '../../layout/overlayQueries';
import { Tabs } from '../../overlay';
import { lengthOf, plainLines, stageOf, stampOf, versionName, type T } from './words';

type Tab = 'pages' | 'scenes' | 'checks' | 'brief' | 'versions' | 'outputs';

function bytes(n: number | null): string {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

interface PartProps { view: PollinateWorkView; onFile: (path: string) => void }

export function WorkPanel({ work, onFile }: { work: PollinateWork; onFile: (path: string) => void }) {
  const { t } = useTranslation();
  const q = useQuery(overlayQuery.pollinateWork(work.path));
  const [picked, setPicked] = useState<Tab | null>(null);
  const view = q.data;
  // the way to try again goes with the message: the first list has the focus then
  const box = useRef<HTMLDivElement>(null);
  const again = useRef(false);
  useLayoutEffect(() => {
    if (!view || !again.current) return;
    again.current = false;
    if (document.activeElement === document.body) box.current?.querySelector('button')?.focus();
  }, [view]);
  if (!view) {
    return (
      <div className="ou-panel" data-testid="work-panel">
        {q.isPending ? <OverlayLoading testid="work-loading" /> : q.isError
          ? <OverlayError compact testid="work-error" retryTestid="work-retry" message={t('ui.Outputs.workFailed')} onRetry={() => { again.current = true; void q.refetch(); }} />
          : <p className="pl-quiet" data-testid="work-gone">{t('ui.Outputs.workGone')}</p>}
      </div>
    );
  }
  const w = view.work;
  const video = w.kind === 'video';
  const tabs: Array<{ key: Tab; label: string; count?: number }> = [
    ...(w.kind === 'deck' ? [{ key: 'pages' as const, label: t('ui.Outputs.tabPages'), count: view.slides.length }] : []),
    ...(video ? [{ key: 'scenes' as const, label: t('ui.Outputs.tabScenes'), count: view.scenes.length }] : []),
    ...(video ? [] : [{ key: 'versions' as const, label: t('ui.Outputs.tabVersions'), count: view.versions.length },
      { key: 'checks' as const, label: t('ui.Outputs.tabChecks'), count: view.findings.length }]),
    ...(view.brief ? [{ key: 'brief' as const, label: t('ui.Outputs.tabBrief') }] : []),
    { key: 'outputs' as const, label: t('ui.Outputs.tabOutputs'), count: view.outputs.length },
  ];
  const tab = tabs.find((x) => x.key === picked)?.key ?? tabs[0].key;
  const stage = stageOf(w, t);
  return (
    <div ref={box} className="ou-panel" data-testid="work-panel">
      <div className="ou-panel-top">
        <Tabs items={tabs.map((x) => ({ ...x, testid: `work-tab-${x.key}` }))} value={tab} onChange={setPicked} label={t('ui.Outputs.workParts')} />
        <Act small icon="refresh" onClick={() => { void q.refetch(); }} title={t('ui.Outputs.readAgain')} aria-label={t('ui.Outputs.readAgain')} data-testid="work-refresh" />
      </div>
      {(stage || w.open?.note) && <p className="pl-quiet" data-testid="work-now">{[stage, w.open?.note].filter(Boolean).join(' · ')}</p>}
      {tab === 'pages' && <Frames view={view} onFile={onFile} testid="work-pages"
        all={view.slides.map((s) => ({ id: s.id, image: s.image, name: t('ui.Outputs.page', { n: s.n }), changed: s.changed }))} />}
      {tab === 'scenes' && <Frames view={view} onFile={onFile} testid="work-scenes"
        all={view.scenes.map((s) => ({ id: s.id, image: s.image, name: [s.title ?? s.id, lengthOf(s.startS)].join(' · '), changed: false }))} />}
      {tab === 'versions' && <Versions view={view} t={t} />}
      {tab === 'checks' && <Checks view={view} t={t} />}
      {tab === 'brief' && <div className="ou-brief" data-testid="work-brief">{plainLines(view.brief ?? '').map((l, i) => <p key={i}>{l}</p>)}</div>}
      {tab === 'outputs' && (view.outputs.length ? (
        <ul className="ou-rows" data-testid="work-outputs">
          {view.outputs.map((o) => {
            const opens = !!o.path && w.inWorkspace && o.files == null;
            return (
              <li key={o.name}><button type="button" className="text-left" disabled={!opens} onClick={() => o.path && onFile(o.path)}>
                <span>{o.name}</span><small>{o.files != null ? t('ui.Outputs.files', { count: o.files }) : bytes(o.bytes)}</small>{opens && <Chevron />}</button></li>
            );
          })}
        </ul>
      ) : <p className="pl-quiet">{t('ui.Outputs.nothingRendered')}</p>)}
    </div>
  );
}

function Frames({ view, all, onFile, testid }: PartProps & { all: Array<{ id: string; image: string | null; name: string; changed: boolean }>; testid: string }) {
  const { t } = useTranslation();
  const shown = view.work.inWorkspace;
  if (!all.length) return <p className="pl-quiet" data-testid={testid}>{t('ui.Outputs.nothingRendered')}</p>;
  return (
    <div className="ou-frames" data-testid={testid}>
      {all.map((s) => (
        <button key={s.id} type="button" disabled={!s.image || !shown} onClick={() => s.image && onFile(s.image)} data-changed={s.changed || undefined}
          title={s.changed ? t('ui.Outputs.changing', { name: s.name }) : s.name} data-testid="work-frame">
          <span>{s.image && shown && <img src={assetThumbUrl(s.image)} alt="" loading="lazy" />}</span>
          <small>{s.name}</small>
        </button>
      ))}
    </div>
  );
}

function Versions({ view, t }: { view: PollinateWorkView; t: T }) {
  const { i18n } = useTranslation();
  if (!view.versions.length) return <p className="pl-quiet">{t('ui.Outputs.noVersions')}</p>;
  return (
    <ul className="ou-rows" data-testid="work-versions">
      {[...view.versions].reverse().map((v) => {
        const fails = Object.entries(v.failCounts).map(([c, n]) => `${c} ${n}`);
        const how = v.status === 'ok' ? t('ui.Outputs.passed')
          : v.status === 'failed' ? [t('ui.Outputs.notPassed'), v.guardOk === false && t('ui.Outputs.guard'), fails.join(', ')].filter(Boolean).join(' · ') : '';
        return (
          <li key={v.id} data-testid="work-version" data-status={v.status ?? ''} data-by={v.by}>
            <b>{versionName(v.id, t)}</b>
            <span>{[t(v.by !== 'user' ? 'ui.Outputs.bySwarm' : v.foundOnDisk ? 'ui.Outputs.byYouHand' : 'ui.Outputs.byYou'),
              v.scope.length > 0 && t('ui.Outputs.changes', { count: v.scope.length }), v.note, v.at && stampOf(v.at, Date.now(), i18n.language)].filter(Boolean).join(' · ')}</span>
            <small>{[how, v.id === view.work.current && t('ui.Outputs.current')].filter(Boolean).join(' · ')}</small>
          </li>
        );
      })}
    </ul>
  );
}

/** The newest version's checks: what was stopped, then each finding; with none, how it did. */
function Checks({ view, t }: { view: PollinateWorkView; t: T }) {
  const stopped = view.guard && !view.guard.ok ? view.guard.violations : [];
  if (!view.findings.length && !stopped.length) {
    const newest = view.versions[view.versions.length - 1];
    return <p className="pl-quiet" data-testid="work-checks">{t(!newest ? 'ui.Outputs.noVersions' : newest.status === 'ok' ? 'ui.Outputs.checksPassed'
      : newest.status === 'failed' ? 'ui.Outputs.newestNotPassed' : 'ui.Outputs.notChecked')}</p>;
  }
  return (
    <ul className="ou-rows" data-testid="work-checks">
      {stopped.map((x, i) => <li key={`g${i}`} data-testid="work-stopped"><b>{t('ui.Outputs.stopped')}</b><span>{x.detail ?? x.kind}</span></li>)}
      {view.findings.map((f, i) => (
        <li key={i} data-testid="work-finding" data-carried={f.carried || undefined}>
          <b>{f.check}</b><span>{[f.slide, f.msg, f.carried && t('ui.Outputs.carried')].filter(Boolean).join(' · ')}</span>
        </li>
      ))}
    </ul>
  );
}
