/**
 * OneBrain — one Brain's page: its name, what it is, its level (./BrainLevel), the search in it
 * and adding to it in one card; what was decided last and what it is made of (./Parts), and beside them its files
 * (./BrainFiles). An unfinished setup
 * has a banner that goes on with it, and what of the Brain waits for the person is one line that
 * leads to Needs You, where it is decided. What is asked for less often is a row of tiles at the
 * end, each opened in place: all it learned, how it runs, its Project Agent, the evaluation,
 * distribution, its repositories.
 *
 * @exports OneBrain, BrainHead, LastDecided
 */
import { useMemo, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { useBrainDetail, useBrainEval, type BrainSummary, type OneBrainRecent, type SectionKey } from '../../../services/ddd';
import { buildResumeSetupPrompt } from '../../../utils/newBrainDispatch';
import { Calm, StopLine } from '../../bots/kit';
import { bornText, waitsOf } from '../../layout/brainMapModel';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { isApiError } from '../../../services/api';
import { Act, Icon, Section, Tag } from '../../look';
import { PlacePage, PlaceSearch, Quiet } from '../kit';
import { AddKnowledge } from './AddKnowledge';
import { AllKnowledge } from './AllKnowledge';
import { BrainFiles } from './BrainFiles';
import { BrainLevel } from './BrainLevel';
import { FileOrder } from './FileOrder';
import { useBrainPage } from './brainPageApi';
import { entriesOf, HOME, type ViewKey } from './brainRows';
import { Distribution } from './Distribution';
import { Evaluation, healthPct } from './Evaluation';
import { HowItRuns } from './HowItRuns';
import { docsOf, KnowledgeEntries } from './KnowledgeEntry';
import { Parts, partFiles } from './Parts';
import { ProjectAgent } from './ProjectAgent';
import { Repositories } from './Repositories';
import { SearchBrains, searching } from './SearchBrains';
import { errorText } from './betterParts';

type Fold = 'knowledge' | 'map' | 'agent' | 'eval' | 'distribute' | 'repos';

/** The main card of a Brain's page: what it is, and under that the search in it and what can be
 *  done. `title`: its name and, while the list is folded, the way to another (BrainList
 *  `Switch`). */
export function BrainHead({ title, tag, about, facts, level, search, children }: {
  title: ReactNode; tag?: string; about: ReactNode; facts?: string; level?: ReactNode; search: ReactNode; children?: ReactNode;
}) {
  return (
    <header className="lk-focus br-head" data-hue={1}>
      <div className="br-who">
        <span className="lk-mark"><Icon n="hexagon" size="md" /></span>
        <div>
          <h2 tabIndex={-1} data-testid="place-title">{title}</h2>
          <div className="br-about" data-testid="brain-about">{about}</div>
          {(tag || facts) && <p className="br-facts" data-testid="brain-status">{tag && <Tag hue={1}>{tag}</Tag>}{facts}</p>}
          {level}
        </div>
      </div>
      <div className="lk-acts lk-foot">{search}<span className="lk-gap" />{children}</div>
    </header>
  );
}

/** The last decisions of a Brain, whenever they were made. */
export function LastDecided({ data, error, onRetry, within, brain }: {
  data: OneBrainRecent | undefined; error: boolean; onRetry: () => void; within: ViewKey; brain: string;
}) {
  const { t } = useTranslation();
  return (
    <section data-testid="brain-last">
      <Section icon="gavel" hue={0} title={t('ui.BrainPage.lastDecided')} />
      {data ? (data.decisions.length ? <KnowledgeEntries card key={brain} hits={data.decisions} first={6} within={within} testid="brain-decisions" />
        : <p className="pl-quiet" data-testid="brain-decisions-none">{t('ui.BrainPage.lastDecidedNone')}</p>)
        : error ? <OverlayError compact testid="brain-last-error" message={t('ui.BrainPage.recentFailed')} onRetry={onRetry} /> : <OverlayLoading />}
    </section>
  );
}

export function OneBrain({ name, summary, listed, self, clash, title }: {
  name: string;
  /** its row of the list, once that was read; `listed`: it was */
  summary: BrainSummary | undefined; listed: boolean;
  /** Swarm's own Brain */
  self: boolean;
  /** its name is the built-in General Brain's */
  clash: boolean;
  title: ReactNode;
}) {
  const { t } = useTranslation();
  const { go, toChat } = useBrainPage();
  const detailQ = useBrainDetail(name);
  // asked for by its name, these lists are the built-in Brain's: not shown as this one's
  const recent = useQuery({ ...overlayQuery.brainRecentOf(name), enabled: !clash });
  const evalQ = useBrainEval(name);
  const detail = detailQ.data ?? null, ev = evalQ.data ?? null;
  const [words, setWords] = useState('');
  const [adding, setAdding] = useState(false);
  const [fold, setFold] = useState<Fold | null>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const page = useRef<HTMLDivElement>(null);
  const waits = waitsOf(detail?.pendingBySource ?? summary?.pendingBySource, summary?.health?.pending);
  const found = !clash && searching(words);

  // in reading order: the decisions' documents, then the parts; named as the parts name them
  const files = useMemo(() => {
    const parts = partFiles(detail, t);
    const decided = docsOf(recent.data?.decisions ?? []).map((f) => parts.find((p) => p.path === f.path) ?? f);
    return [...decided, ...parts.filter((p) => !decided.some((d) => d.path === p.path))];
  }, [detail, recent.data, t]);

  if (listed && !summary && detailQ.isError && isApiError(detailQ.error) && detailQ.error.statusCode === 404) {
    return (
      <PlacePage testid="one-brain"><Calm icon="search_off" title={t('ui.BrainPage.noSuchBrain', { name })}>
        <div className="lk-acts br-acts justify-center"><Act icon="arrow_back" onClick={() => go(HOME)} data-testid="brain-back">{t('ui.BrainPage.toOverview')}</Act></div></Calm></PlacePage>
    );
  }

  /** A group opens under the tiles at the end of the page: gone to, so what opened is seen. */
  const show = (key: Fold) => {
    setFold(key);
    requestAnimationFrame(() => {
      const chip = page.current?.querySelector<HTMLElement>(`[data-testid="brain-more-${key}"]`);
      chip?.focus({ preventScroll: true });
      chip?.scrollIntoView?.({ block: 'start' });
    });
  };
  /** One of the six parts named on the map: its row, unfolded when it holds several. */
  const showPart = (key: SectionKey) => {
    const row = page.current?.querySelector<HTMLElement>(`[data-testid="part-${key}"]`);
    const button = row?.querySelector<HTMLElement>('button');
    if (button?.getAttribute('aria-expanded') === 'false') button.click();
    (button ?? row)?.focus({ preventScroll: true });
    row?.scrollIntoView?.({ block: 'center' });
  };
  const all = summary?.typeCounts ? entriesOf(summary) : undefined;
  const week = summary?.learnedWeek ?? null;
  const facts = [all != null && t('ui.BrainPage.entries', { count: all, n: all.toLocaleString() }), !!week && t('ui.BrainPage.fromThisWeek', { n: week.toLocaleString() })].filter(Boolean).join(t('ui.BrainPage.comma'));
  const settingUp = (detail?.setupState ?? summary?.setupState) === 'setting-up';
  const problem = detail ? !!detail.projectAgent?.problems.length : summary?.projectAgentStatus === 'invalid';
  const aim = `Projects/${name}/aim.json`;

  return (
    <PlacePage width={undefined} testid="one-brain" scrollRef={page}>
      <BrainHead title={title} tag={self ? t('ui.BrainPage.selfTag') : undefined} facts={facts}
        about={summary?.description ?? (summary && <>{t('ui.BrainPage.noDescription')} <Act small icon="edit" onClick={() => toChat(t('ui.BrainPage.describePrompt', { name, file: aim }), false)} data-testid="brain-describe">{t('ui.BrainPage.describe')}</Act></>)}
        level={detail?.level && <BrainLevel name={name} level={detail.level} />}
        search={!clash && <PlaceSearch value={words} onChange={setWords} label={t('ui.BrainPage.searchIn', { name })} testid="brain-search-in" />}>
        <Act ref={addButton} icon="add" aria-expanded={adding} onClick={() => setAdding(!adding)} data-testid="bm-add-open">{t('ui.BrainPage.addKnowledge')}</Act>
      </BrainHead>
      {clash && <p className="bt-note" data-tone="soon" data-testid="brain-clash">{t('ui.BrainPage.markName')}</p>}
      {settingUp && (
        <StopLine testid="bm-setup" action={t('ui.BrainPage.setupResume')} onAction={() => toChat(buildResumeSetupPrompt(name), true)}>
          <b>{t('ui.BrainPage.setupTitle')}</b> {bornText(summary?.setupProgress, summary?.setupParked, t) || t('ui.BrainPage.setupBody')}</StopLine>
      )}
      {waits.total > 0 && (
        <StopLine testid="brain-waits" action={t('ui.BrainPage.toNeedsYou')} onAction={() => window.dispatchEvent(new CustomEvent('swarm:show-needs-you'))}>
          {t('ui.BrainPage.waits', { what: [waits.jobs && t('ui.BrainPage.waitsJobs', { count: waits.jobs }),
            waits.other && t('ui.BrainPage.waitsOther', { count: waits.other })].filter(Boolean).join(t('ui.BrainPage.comma')) })}</StopLine>
      )}
      {adding && (
        <section className="lk-card br-add" data-testid="bm-add-card" aria-label={t('ui.BrainPage.addKnowledge')}
          onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); e.stopPropagation(); setAdding(false); addButton.current?.focus(); } }}>
          <AddKnowledge name={name} />
        </section>
      )}
      {found ? <SearchBrains words={words} brain={name} within={name} /> : (
        <>
          <FileOrder files={files} />
          <div className="pl-columns br-one">
            <BrainFiles root={`Projects/${name}`} />
            {!clash && <LastDecided data={recent.data} error={recent.isError} onRetry={() => { void recent.refetch(); }} within={name} brain={name} />}
            <section>
              <Section icon="category" hue={1} title={t('ui.BrainPage.madeOf')} />
              {detail ? <Parts detail={detail} weekByDoc={recent.data?.week_by_doc ?? {}} />
                : detailQ.isError ? <OverlayError compact testid="brain-detail-error" message={t('ui.BrainPage.brainFailed', { error: errorText(detailQ.error) })} onRetry={() => { void detailQ.refetch(); }} />
                  : <OverlayLoading testid="brain-detail-loading" />}
            </section>
          </div>
          <Quiet testid="brain-more" title={t('ui.BrainPage.seeMore')} openKey={fold} onOpenKey={(k) => (k ? show(k as Fold) : setFold(null))} groups={[
            ...(clash ? [] : [{ key: 'knowledge', icon: 'library_books', hue: 0 as const, label: t('ui.BrainPage.allKnowledge'), count: all || undefined, body: () => <AllKnowledge name={name} inAll={all} /> }]),
            { key: 'map', icon: 'hub', hue: 2, label: t('ui.BrainPage.howItRuns'), body: () => (
              <HowItRuns name={name} detail={detail} week={week} waits={waits.total} ev={ev} onPart={(part, section) => (part === 'need' ? window.dispatchEvent(new CustomEvent('swarm:show-needs-you'))
                : section ? showPart(section) : show(part === 'agent' ? 'agent' : part === 'eval' ? 'eval' : 'knowledge'))} />) },
            { key: 'agent', icon: 'smart_toy', hue: problem ? 'soon' : 1, label: t('ui.BrainPage.projectAgent'), count: problem ? t('ui.BrainPage.hasProblem') : undefined, body: () => (detail
              ? <ProjectAgent name={name} agent={detail.projectAgent} delivery={detail.sections.find((s) => s.key === 'delivery')?.members.map((m) => m.path) ?? []} /> : <OverlayLoading />) },
            { key: 'eval', icon: 'fact_check', hue: 3, label: t('ui.BrainPage.evaluation'), count: healthPct(ev), body: () => <Evaluation name={name} ev={ev} failed={evalQ.isError} onRetry={() => { void evalQ.refetch(); }} /> },
            { key: 'distribute', icon: 'ios_share', hue: 5, label: t('ui.BrainPage.distribution'), body: () => <Distribution name={name} /> },
            { key: 'repos', icon: 'code', hue: 5, label: t('ui.BrainPage.repositories'), body: () => <Repositories name={name} hasGraph={detail?.hasCodeIntel === true} hasDocs={detail?.hasSpecs === true} /> },
          ]} />
        </>
      )}
    </PlacePage>
  );
}
