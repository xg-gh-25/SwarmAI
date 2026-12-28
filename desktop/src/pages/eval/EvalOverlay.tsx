/**
 * Quality, a page of Settings: five views, one question each. Overview (can this version be used,
 * and what did the checks find), Cases (the golden set with each case's latest result and the run
 * history), Live sessions (the owner's real sessions, scored), Decks and videos (how often what
 * Pollinate makes passes its own checks), Method (the Eval-First guide and the judges). Design:
 * docs/design/2026-10-26-eval-as-product.md §8.
 *
 * "Let Swarm look" and "open the session" go through the page host's bridges
 * (OverlayRenderCtx.dispatchPrompt / resumeSession) and close the page; one that did not land
 * says so on it.
 */
import { useCallback, useMemo, useRef, useState } from 'react';
import { PollinateTab } from '../../components/settings/PollinateTab';
import { SURFACE_PANEL, SurfaceFrame, type View } from '../../components/settings/SurfaceFrame';
import { Said } from '../../components/settings/SurfacePanel';
import { chatService } from '../../services/chat';
import { useGoldenSet, useSessionQuality } from './api';
import { notPassing } from './derive';
import { CasesTab } from './CasesTab';
import { MethodTab } from './MethodTab';
import { OnlineTab } from './OnlineTab';
import { OverviewTab } from './OverviewTab';
import { EvalActionsContext, GoContext, useLang, type EvalActions, type TabId } from './ui';

export interface EvalOverlayProps {
  /** Land a prompt in a chat tab (returns false when it could not). */
  dispatchPrompt?: (prompt: string) => boolean;
  /** Resume a session in a chat tab. */
  resumeSession?: (session: unknown) => boolean;
  close?: () => void;
  /** Go to the Outputs page, at the decks and videos. */
  onOutputs?: () => void;
  /** The view it opens on (a deep link); Overview by default. */
  initialTab?: TabId;
}

export default function EvalOverlay({ dispatchPrompt, resumeSession, close, onOutputs, initialTab }: EvalOverlayProps) {
  const { t } = useLang();
  const [tab, setTab] = useState<TabId>(initialTab ?? 'overview');
  const [notice, setNotice] = useState<string | null>(null);
  /** What a cross-link points at inside the view it opens (an anchor id, or ``case:<id>``). */
  const [focus, setFocus] = useState<string | undefined>(undefined);
  const page = useRef<HTMLDivElement>(null);
  const gs = useGoldenSet();
  const online = useSessionQuality();

  const go = useCallback((to: TabId, anchor?: string) => {
    setTab(to);
    setFocus(anchor);
    if (page.current) page.current.scrollTop = 0;
  }, []);
  /** A way pressed inside a view: its button may be gone with that view, so the keyboard goes
   *  where the way leads. A case opens its panel, and the panel takes the keyboard. */
  const follow = useCallback((to: TabId, anchor?: string) => {
    const section = anchor && anchor !== 'history' && !anchor.startsWith('case:') ? anchor : null;
    if (to !== tab || !section) go(to, anchor);
    if (anchor?.startsWith('case:')) return;
    const view = document.getElementById(SURFACE_PANEL);
    view?.focus({ preventScroll: true });
    // The section may still be loading (the judges are read when Method opens): looked for on
    // each frame for about a second, unless the person went on meanwhile.
    const arrive = (framesLeft: number) => requestAnimationFrame(() => {
      if (!section || document.activeElement !== view) return;
      const target = document.getElementById(section);
      if (!target) { if (framesLeft > 0) arrive(framesLeft - 1); return; }
      target.focus({ preventScroll: true });
      target.scrollIntoView?.({ behavior: 'smooth' });
    });
    arrive(60);
  }, [go, tab]);

  const actions = useMemo<EvalActions>(() => ({
    askSwarm: (prompt) => {
      if (dispatchPrompt?.(prompt)) close?.();
      else setNotice(t('No chat tab could take it right now: every tab is busy.', '现在没有能接的聊天标签：都在忙。'));
    },
    openSession: (sessionId) => {
      void (async () => {
        try {
          const session = await chatService.getSession(sessionId);
          if (session && resumeSession?.(session)) { close?.(); return; }
        } catch { /* deleted or unknown session */ }
        setNotice(t(`Session ${sessionId} could not be opened (it may have been deleted).`, `会话 ${sessionId} 打不开（可能已删除）。`));
      })();
    },
  }), [dispatchPrompt, resumeSession, close, t]);

  const views: View<TabId>[] = [
    { key: 'overview', testid: 'eval-tab-overview', label: t('Overview', '概览') },
    { key: 'cases', testid: 'eval-tab-cases', label: t('Cases', '考题'), count: (gs.data?.cases ?? []).filter(notPassing).length },
    { key: 'online', testid: 'eval-tab-online', label: t('Live sessions', '真实会话'), count: online.data?.low_details?.length },
    { key: 'works', testid: 'eval-tab-works', label: t('Decks and videos', '演示和视频') },
    { key: 'method', testid: 'eval-tab-method', label: t('Method', '方法') },
  ];

  return (
    <EvalActionsContext.Provider value={actions}>
      <GoContext.Provider value={follow}>
        <SurfaceFrame page="eval" testid="eval-overlay" scrollRef={page} views={{ items: views, value: tab, onChange: go, label: t('Quality', '质量') }}>
          {notice && <Said onDismiss={() => setNotice(null)}>{notice}</Said>}
          {tab === 'overview' && <OverviewTab />}
          {tab === 'cases' && <CasesTab focus={focus} />}
          {tab === 'online' && <OnlineTab />}
          {tab === 'works' && <PollinateTab onOutputs={onOutputs} />}
          {tab === 'method' && <MethodTab />}
        </SurfaceFrame>
      </GoContext.Provider>
    </EvalActionsContext.Provider>
  );
}
