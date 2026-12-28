/**
 * GeneralBrain — the built-in General Brain (design
 * docs/design/2026-10-29-default-brains-and-project-agent-standard.md §3.2): what belongs to no
 * project. It is no project of the person's: its knowledge is the Library's documents, and its
 * Project Agent is the Runner Agent, which decides whether a task that belongs to no Brain can go
 * out. So its page has no parts, no distribution and no repositories, and it is opened as itself,
 * never by its name (a project may carry the same one).
 *
 * @exports GeneralBrain
 */
import { useMemo, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { useRunnerAgent, type GeneralBrain as General } from '../../../services/ddd';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { Chevron, Icon, Section } from '../../look';
import { PlacePage, PlaceSearch, Quiet, Rows } from '../kit';
import { AllKnowledge } from './AllKnowledge';
import { BrainFiles } from './BrainFiles';
import { FileOrder } from './FileOrder';
import { useBrainPage } from './brainPageApi';
import { GENERAL, LIBRARY } from './brainRows';
import { docsOf } from './KnowledgeEntry';
import { BrainHead, LastDecided } from './OneBrain';
import { Definition } from './ProjectAgent';
import { SearchBrains, searching } from './SearchBrains';

/** As the API names it. */
const NAME = 'General';

export function GeneralBrain({ general, title }: { general: General | null; title: ReactNode }) {
  const { t } = useTranslation();
  const { go } = useBrainPage();
  const recent = useQuery(overlayQuery.brainRecentOf(NAME));
  const [words, setWords] = useState('');
  const files = useMemo(() => docsOf(recent.data?.decisions ?? []), [recent.data]);
  const documents = general?.library.files ?? null, week = general?.learnedWeek ?? 0;
  const facts = [general?.entries && t('ui.BrainPage.entries', { count: general.entries, n: general.entries.toLocaleString() }), week > 0 && t('ui.BrainPage.fromThisWeek', { n: week.toLocaleString() })]
    .filter(Boolean).join(t('ui.BrainPage.comma'));
  const bad = general && general.projectAgentStatus !== 'ready';
  return (
    <PlacePage testid="general-brain">
      <BrainHead title={title} tag={t('ui.BrainPage.builtIn')} facts={facts} about={general?.description || t('ui.BrainPage.generalIs')}
        search={<PlaceSearch value={words} onChange={setWords} label={t('ui.BrainPage.searchIn', { name: t('ui.BrainPage.general') })} testid="brain-search-in" />} />
      {searching(words) ? <SearchBrains words={words} brain={NAME} within={GENERAL} /> : (
        <>
          <FileOrder files={files} />
          <div className="pl-columns br-one">
            <BrainFiles root="Knowledge/Library" />
            <LastDecided data={recent.data} error={recent.isError} onRetry={() => { void recent.refetch(); }} within={GENERAL} brain={NAME} />
            <section>
              <Section icon="category" hue={1} title={t('ui.BrainPage.madeOf')} />
              <Rows>
                <button type="button" className="lk-row text-left" onClick={() => go(LIBRARY)} data-testid="general-open-library">
                  <span className="lk-mark" data-hue={0}><Icon n="menu_book" size="xs" /></span>
                  <span className="lk-say"><b>{t('ui.BrainPage.library')}</b>
                    <small data-testid="general-library-count">{documents === null ? t('ui.BrainPage.libraryIs') : t('ui.BrainPage.libraryCount', { count: documents })}</small></span><Chevron />
                </button>
                <div className="lk-row"><span className="lk-mark" data-hue={5}><Icon n="badge" size="xs" /></span>
                  <span className="lk-say"><b>{t('ui.BrainPage.generalWhat')}</b><small>{t('ui.BrainPage.generalWhatIs')}</small></span></div>
              </Rows>
            </section>
          </div>
          <Quiet testid="brain-more" title={t('ui.BrainPage.seeMore')} groups={[
            { key: 'knowledge', icon: 'library_books', hue: 0, label: t('ui.BrainPage.allKnowledge'), count: general?.entries || undefined, body: () => <AllKnowledge name={NAME} /> },
            { key: 'agent', icon: 'smart_toy', hue: bad ? 'soon' : 1, label: t('ui.BrainPage.runnerAgent'), count: bad ? t(general.projectAgentStatus ? 'ui.BrainPage.hasProblem' : 'ui.BrainPage.notThere') : undefined, body: () => <div className="br-pad"><Runner /></div> },
          ]} />
        </>
      )}
    </PlacePage>
  );
}

/** Being read, unreadable and not there are three things: only the last says there is none. */
function Runner() {
  const { t } = useTranslation();
  const { toChat } = useBrainPage();
  const { data: agent, isLoading, isError, refetch } = useRunnerAgent();
  if (isLoading) return <OverlayLoading testid="general-agent-loading" />;
  if (isError) return <OverlayError compact testid="general-agent-error" retryTestid="general-agent-retry" message={t('ui.BrainPage.runnerError')} onRetry={() => { void refetch(); }} />;
  if (!agent) return <p className="pl-quiet" data-testid="general-no-agent">{t('ui.BrainPage.runnerNone')}</p>;
  return <Definition brain={null} agent={agent}
    onRevise={(note) => toChat(`Change the Runner Agent (Knowledge/Library/project-agent.yaml): ${note}\nEdit it, check it with project_agent.validate, and tell me what you changed.`, true)} />;
}
