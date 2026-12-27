/**
 * Repositories — the checkouts a Brain reads: who declared each and whether its code is read,
 * where shipping it stands (components/ship/RepoShip), and taking one back; the code graph of
 * each with its age and "index again"; the documents the repositories hold themselves.
 *
 * The graph and the documents are read only once they are unfolded: a graph is a large read.
 *
 * @exports Repositories
 */
import { useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { getLocalRoots, removeLocalRoot, useBrainSpecDoc, useBrainSpecs, type LocalRoot, type SpecDoc, type SpecRepo } from '../../../services/ddd';
import { getCodeIntelGraphs, getCodeIntelSummary, triggerReindex, type CodeIntelSummary } from '../../../services/codeIntel';
import { CodeGraph } from '../../code-intel/CodeGraph';
import { RepoShip } from '../../ship/RepoShip';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { relativeTime } from '../time';
import { agoText } from './when';
import { errorText } from './betterParts';

export function Repositories({ name, hasGraph, hasDocs }: { name: string; hasGraph: boolean; hasDocs: boolean }) {
  return (
    <div data-testid="brain-repositories">
      <LocalRoots name={name} />
      {hasDocs && <RepoDocuments name={name} />}
      {hasGraph && <Graph name={name} />}
    </div>
  );
}

/** Who declared a repository. */
const ROOT_SOURCE: Record<string, string> = {
  'new-brain': 'ui.BrainPage.rootFromNewBrain', agent: 'ui.BrainPage.rootFromAgent', migrated: 'ui.BrainPage.rootFromTech',
};

function LocalRoots({ name }: { name: string }) {
  const { t } = useTranslation();
  const [roots, setRoots] = useState<LocalRoot[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [asked, setAsked] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let alive = true;
    setFailed(false);
    getLocalRoots(name).then((r) => { if (alive) setRoots(r); }, () => { if (alive) setFailed(true); });
    return () => { alive = false; };
  }, [name, asked]);
  const remove = (path: string) => {
    setBusy(path); setError('');
    removeLocalRoot(name, path).then(setRoots, (e: unknown) => setError(errorText(e) || t('ui.BrainPage.didNotWork'))).finally(() => setBusy(null));
  };
  if (failed) return <OverlayError compact testid="local-roots-error" message={t('ui.BrainPage.rootsFailed')} onRetry={() => setAsked(asked + 1)} />;
  if (!roots) return <OverlayLoading />;
  if (!roots.length) return <p className="pl-quiet" data-testid="local-roots-none">{t('ui.BrainPage.rootsNone')}</p>;
  return (
    <div data-testid="local-roots-card">
      {roots.map((r) => (
        <div key={r.path} className="br-root" data-testid="local-root">
          <div>
            <b>{r.path.split('/').filter(Boolean).pop() ?? r.path}</b>
            <small>{t(r.graphBuilt ? 'ui.BrainPage.readIntoBrain' : 'ui.BrainPage.buildingGraph')}</small>
            <button type="button" className="btn-sm btn-ghost" disabled={busy === r.path} onClick={() => remove(r.path)} data-testid="local-root-remove">{t('ui.BrainPage.remove')}</button>
          </div>
          <p className="pl-quiet br-path">{r.path}</p>
          <p className="pl-quiet">{t('ui.BrainPage.rootNote', { source: t(ROOT_SOURCE[r.source ?? ''] ?? 'ui.BrainPage.rootFromMachine') })}</p>
          <RepoShip path={r.path} />
        </div>
      ))}
      {error && <p className="bt-note" data-tone="error" role="alert" data-testid="local-root-refused">{error}</p>}
    </div>
  );
}

/** What is large is read once it is unfolded. */
function Fold({ title, testid, children, side }: { title: string; testid: string; side?: ReactNode; children: () => ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="br-fold" data-testid={testid}>
      <button type="button" className="br-part text-left" data-row aria-expanded={open} onClick={() => setOpen(!open)} data-testid={`${testid}-toggle`}><b>{title}</b>{side && <small>{side}</small>}</button>
      {open && <div className="br-fold-body">{children()}</div>}
    </section>
  );
}

function Graph({ name }: { name: string }) {
  const { t } = useTranslation();
  return <Fold title={t('ui.BrainPage.codeGraph')} side={t('ui.BrainPage.codeGraphIs')} testid="codegraph">{() => <GraphBody name={name} />}</Fold>;
}

/** Several repositories with a graph: one is picked; the status and the graph follow it. */
function GraphBody({ name }: { name: string }) {
  const { t } = useTranslation();
  const [repos, setRepos] = useState<string[] | null>(null);
  const [picked, setPicked] = useState<string | undefined>(undefined);
  useEffect(() => {
    let alive = true;
    getCodeIntelGraphs(name).then((r) => { if (alive) setRepos(r); }, () => { if (alive) setRepos([]); });
    return () => { alive = false; };
  }, [name]);
  if (!repos) return <OverlayLoading />;
  // one graph: no choice and no name asked for (the endpoints default to it)
  const repo = repos.length > 1 ? picked ?? repos[0] : undefined;
  return (
    <>
      {repo && (
        <label className="pl-quiet">{t('ui.BrainPage.repository')}{' '}
          <select data-testid="codegraph-repo" value={repo} onChange={(e) => setPicked(e.target.value)} className="br-select">{repos.map((r) => <option key={r} value={r}>{r}</option>)}</select>
        </label>
      )}
      <GraphStatus key={`status-${repo ?? ''}`} name={name} repo={repo} />
      <div className="br-graph" data-testid="codegraph-panel"><CodeGraph key={`graph-${repo ?? ''}`} project={name} repo={repo} inline /></div>
    </>
  );
}

function indexedAge(iso: string | null, t: TFunction): string {
  if (!iso) return t('ui.BrainPage.neverIndexed');
  // stored as UTC without a zone
  const age = relativeTime(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  if (!age) return t('ui.BrainPage.indexedUnknown');
  if (age === 'now') return t('ui.BrainPage.indexedJustNow');
  return /^\d+[mhd]$/.test(age) ? t('ui.BrainPage.indexedAgo', { age: agoText(`${age} ago`, t) }) : t('ui.BrainPage.indexedOn', { date: age });
}

/** Indexing again runs in the background: its state is read again after this. */
const REREAD_MS = 5000;

function GraphStatus({ name, repo }: { name: string; repo?: string }) {
  const { t } = useTranslation();
  const [summary, setSummary] = useState<CodeIntelSummary | null>(null);
  const [indexing, setIndexing] = useState(false);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    let alive = true;
    (repo ? getCodeIntelSummary(name, repo) : getCodeIntelSummary(name)).then((s) => { if (alive) setSummary(s); }, () => { if (alive) setSummary(null); });
    return () => { alive = false; };
  }, [name, repo, again]);
  useEffect(() => {
    if (!indexing) return undefined;
    const id = setTimeout(() => { setIndexing(false); setAgain((n) => n + 1); }, REREAD_MS);
    return () => clearTimeout(id);
  }, [indexing]);
  const [error, setError] = useState('');
  const reindex = () => { setError(''); setIndexing(true); triggerReindex(name).catch((e: unknown) => { setIndexing(false); setError(errorText(e)); }); };
  if (!summary) return null;
  return (
    <div className="bt-acts" data-testid="codeintel-status">
      <span className="pl-quiet flex-1">{t('ui.BrainPage.symbols', { count: summary.symbolCount, n: summary.symbolCount.toLocaleString() })}
        <span data-tone={summary.freshnessStatus === 'stale' ? 'soon' : undefined} data-testid="codeintel-age"> · {summary.freshnessStatus === 'rebuilding' ? t('ui.BrainPage.rebuilding') : indexedAge(summary.lastIndexedAt, t)}</span>
      </span>
      <button type="button" className="btn-sm btn-secondary" disabled={indexing} onClick={reindex} data-testid="codeintel-reindex">{t(indexing ? 'ui.BrainPage.indexing' : 'ui.BrainPage.reindex')}</button>
      {error && <p className="bt-note" data-tone="error" role="alert">{error}</p>}
    </div>
  );
}

/** What is not read first, each behind its own line. */
const LATER: Array<{ tier: SpecDoc['tier']; labelKey: string }> = [
  { tier: 2, labelKey: 'ui.BrainPage.specDesign' }, { tier: 3, labelKey: 'ui.BrainPage.specConventions' }, { tier: 4, labelKey: 'ui.BrainPage.specOther' },
];

function RepoDocuments({ name }: { name: string }) {
  const { t } = useTranslation();
  return <Fold title={t('ui.BrainPage.repoDocuments')} side={t('ui.BrainPage.repoDocumentsIs')} testid="specs">{() => <Documents name={name} />}</Fold>;
}

function Documents({ name }: { name: string }) {
  const { t } = useTranslation();
  const [shown, setShown] = useState<{ repo: string; path: string } | null>(null);
  const { data: specs, error, refetch } = useBrainSpecs(name, true);
  if (error) return <OverlayError compact message={t('ui.BrainPage.specsLoadFailed')} onRetry={() => { void refetch(); }} />;
  if (!specs) return <OverlayLoading />;
  if (!specs.available) return <p className="pl-quiet">{t('ui.BrainPage.notSurveyed')}</p>;
  return (
    <>
      {specs.repos.map((r) => <RepoList key={r.repo} repo={r} named={specs.repos.length > 1} shown={shown?.repo === r.repo ? shown.path : null} onShow={(path) => setShown({ repo: r.repo, path })} />)}
      {shown && <DocumentText key={`${shown.repo}/${shown.path}`} name={name} {...shown} onClose={() => setShown(null)} />}
    </>
  );
}

function RepoList({ repo, named, shown, onShow }: { repo: SpecRepo; named: boolean; shown: string | null; onShow: (path: string) => void }) {
  const { t } = useTranslation();
  const row = (path: string, side?: ReactNode, flags?: string[] | null) => (
    <li key={path}>
      <button type="button" className="pl-file font-mono" data-open={shown === path || undefined} data-testid="spec-doc" onClick={() => onShow(path)}
        title={flags?.length ? t('ui.BrainPage.flaggedTitle', { flags: flags.join(', ') }) : path}>
        <span>{path}</span>{side}
        {!!flags?.length && <span className="material-symbols-outlined icon-xs" aria-label={t('ui.BrainPage.flagged')}>warning</span>}
      </button>
    </li>
  );
  const first = repo.docs.filter((d) => d.tier === 1);
  return (
    <div data-testid="spec-repo">
      {named && <h5 className="br-h">{repo.repo}</h5>}
      {first.length ? <ul>{first.map((d) => row(d.path, undefined, d.flags))}</ul> : <p className="pl-quiet">{t('ui.BrainPage.noReadme')}</p>}
      {LATER.map(({ tier, labelKey }) => {
        const docs = repo.docs.filter((d) => d.tier === tier);
        return docs.length > 0 && <details key={tier} data-testid={`spec-tier-${tier}`}><summary className="pl-quiet">{t(labelKey)} ({docs.length})</summary><ul>{docs.map((d) => row(d.path, undefined, d.flags))}</ul></details>;
      })}
      {repo.api_contracts.length > 0 && (
        <details data-testid="spec-api"><summary className="pl-quiet">{t('ui.BrainPage.apiContracts')} ({repo.api_contracts.length})</summary>
          <ul>{repo.api_contracts.map((a) => row(a.path, <small>{a.format}, {a.items}</small>))}</ul>
        </details>
      )}
    </div>
  );
}

/** A repository's file is not one of the workspace: it is read here, as plain text. */
function DocumentText({ name, repo, path, onClose }: { name: string; repo: string; path: string; onClose: () => void }) {
  const { t } = useTranslation();
  const { data: text, error, refetch } = useBrainSpecDoc(name, repo, path);
  return (
    <div className="br-doc" data-testid="spec-doc-view">
      <div className="bt-acts"><b className="font-mono text-small flex-1">{path}</b><button type="button" className="btn-sm btn-ghost" onClick={onClose} data-testid="spec-doc-close">{t('common.button.close')}</button></div>
      <p className="pl-quiet">{t('ui.BrainPage.plainText')}</p>
      {error ? <OverlayError compact message={t('ui.BrainPage.docOpenFailed')} onRetry={() => { void refetch(); }} /> : text === undefined ? <OverlayLoading /> : <pre>{text}</pre>}
    </div>
  );
}
