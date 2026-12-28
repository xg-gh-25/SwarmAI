/**
 * CapabilitiesOverlay — Capabilities, a page of Settings: what Swarm can do, in four views.
 * Apps (AppsView), Skills (SkillsView), Experts (ExpertsView) and Connections (ConnectionsView),
 * each in ./capabilities. It opens on `swarm:show-capabilities` too (ALL_SHOW_EVENTS).
 *
 * This holds what outlives a view: which one is shown, the words searched for, the skill that is
 * open and an install that is going on. Each view's data is read when the view is first shown
 * and kept (overlayQueries); whether skills work, and the experts, never fail the page.
 *
 * "Teach Swarm a new skill" puts the request into a chat and closes the page once it landed.
 *
 * @exports CapabilitiesContent
 */
import './capabilities/capabilities.css';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import type { Skill, SkillHealthMap } from '../../types';
import { Stale, SurfaceFrame, whyUnread } from '../settings/SurfaceFrame';
import { Said } from '../settings/SurfacePanel';
import { AppsView } from './capabilities/AppsView';
import { ConnectionsView, useConnections } from './capabilities/ConnectionsView';
import { ExpertsView } from './capabilities/ExpertsView';
import { SkillPanel } from './capabilities/SkillPanel';
import { SkillsView } from './capabilities/SkillsView';
import { overlayQuery } from './overlayQueries';
import { OverlayError, OverlayLoading } from './OverlayState';

export interface CapabilitiesContentProps {
  /** Puts a prompt into a chat tab; true once it landed. */
  onDispatch: (prompt: string) => boolean;
  close: () => void;
}

type ViewKey = 'apps' | 'skills' | 'experts' | 'connections';

const NOTHING_KNOWN: SkillHealthMap = {};
const TEACH = 'I want to teach you a new skill. Ask me what it should do, then use s_skill-builder to create it.';

export function CapabilitiesContent({ onDispatch, close }: CapabilitiesContentProps) {
  const { t } = useTranslation();
  const [view, setView] = useState<ViewKey>('apps');
  const [words, setWords] = useState('');
  const [open, setOpen] = useState<Skill | null>(null);
  /** No chat took the request to teach a skill. */
  const [busy, setBusy] = useState(false);
  const connections = useConnections();
  const appsQ = useQuery(overlayQuery.capabilitiesApps());
  const mainQ = useQuery({ ...overlayQuery.capabilities(), enabled: view === 'skills' || view === 'connections' });
  const healthQ = useQuery({ ...overlayQuery.capabilitiesHealth(), enabled: view === 'skills' });
  const expertsQ = useQuery({ ...overlayQuery.capabilitiesExperts(), enabled: view === 'experts' });
  const q = view === 'apps' ? appsQ : view === 'experts' ? expertsQ : mainQ;
  const noConnections = view === 'connections' ? mainQ.data?.mcpsError : undefined;
  const health = healthQ.data ?? NOTHING_KNOWN;
  const main = { loading: mainQ.isFetching };

  return (
    <SurfaceFrame page="capabilities" testid="capabilities-overlay"
      views={{ label: t('ui.navTable.capabilities'), value: view, onChange: setView, items: [
        { key: 'apps', label: t('ui.CapabilitiesOverlay.viewApps'), testid: 'cap-view-apps' },
        { key: 'skills', label: t('ui.CapabilitiesOverlay.viewSkills'), testid: 'cap-view-skills' },
        { key: 'experts', label: t('ui.CapabilitiesOverlay.viewExperts'), testid: 'cap-view-experts' },
        { key: 'connections', label: t('ui.CapabilitiesOverlay.viewConnections'), testid: 'cap-view-connections' }] }}>
      {!q.data ? (q.isError
        ? <OverlayError testid="cap-error" retryTestid="cap-retry" message={whyUnread(q.error, t(view === 'apps' ? 'ui.CapabilitiesOverlay.viewApps' : view === 'skills' ? 'ui.CapabilitiesOverlay.viewSkills' : 'ui.CapabilitiesOverlay.viewConnections'), t)} onRetry={() => { void q.refetch(); }} />
        : <OverlayLoading />)
        : (
          <div data-testid={`cap-${view}-view`}>
            <Stale q={noConnections ? { isError: true, data: mainQ.data?.mcps.length, isFetching: q.isFetching, refetch: q.refetch } : q} />
            {view === 'apps' && appsQ.data && <AppsView apps={appsQ.data.apps} profile={appsQ.data.currentProfile} loading={appsQ.isFetching} />}
            {view === 'skills' && mainQ.data && <SkillsView {...main} skills={mainQ.data.skills} health={health} healthRead={!healthQ.isPending} words={words} onWords={setWords} onOpen={setOpen}
              onTeach={() => { if (onDispatch(TEACH)) close(); else setBusy(true); }} />}
            {view === 'experts' && expertsQ.data && <ExpertsView experts={expertsQ.data} read={!expertsQ.isFetching} onRetry={() => { void expertsQ.refetch(); }} />}
            {view === 'connections' && mainQ.data && <ConnectionsView {...main} mcps={mainQ.data.mcps} unread={noConnections} at={connections} onRetry={() => { void mainQ.refetch(); }} />}
          </div>
        )}
      {busy && <Said onDismiss={() => setBusy(false)}>{t('ui.CapabilitiesOverlay.teachBusy')}</Said>}
      <SkillPanel skill={open} health={health} onClose={() => setOpen(null)} />
    </SurfaceFrame>
  );
}
