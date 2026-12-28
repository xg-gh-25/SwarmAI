/**
 * Largest — what cost most: sessions, pipeline runs, scheduled jobs, Hive runs. A row opens what
 * it names: the chat, the run's report, the jobs, Swarm Out's machines; one with nothing to open
 * has no chevron and is no button.
 *
 * @exports Largest
 */
import { useState, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import { useOverlay } from '../../contexts/OverlayContext';
import { chatService } from '../../services/chat';
import type { UsageGroup, UsageReport, UsageTop } from '../../services/usage';
import { useShortTitles } from '../../pages/chat/shortTitle';
import { openSwarmOutSettings } from '../common/settingsEvents';
import { Chevron, Section } from '../look';
import { Views } from '../settings/SurfaceFrame';
import { money, rowCost } from './format';

const KINDS: UsageTop[] = ['sessions', 'runs', 'jobs', 'hive'];

export function Largest({ r, at, which, onWhich, close, resumeSession }: {
  r: UsageReport; at: RefObject<HTMLElement | null>; which: UsageTop; onWhich: (k: UsageTop) => void;
  close?: () => void; resumeSession?: (session: unknown) => boolean;
}) {
  const { t } = useTranslation();
  const { openOverlay } = useOverlay();
  const [notice, setNotice] = useState<string | null>(null);
  const rows = r.top[which];
  const names = useShortTitles(which === 'sessions' ? rows.map((g) => g.key).filter((k): k is string => !!k) : []);
  const nameOf = (g: UsageGroup) => (which === 'sessions' && g.key ? names[g.key] : null) || g.title || (which === 'hive' ? g.machine : null) || g.key || t('usage.none');

  const openChat = async (id: string) => {
    setNotice(null);
    try {
      const s = await chatService.getSession(id);
      if (s && resumeSession?.(s)) { close?.(); return; }
    } catch { /* deleted or unknown */ }
    setNotice(t('usage.top.gone'));
  };
  const way = (g: UsageGroup): (() => void) | null => {
    const { key, report_path: path } = g;
    if (which === 'sessions') return key && resumeSession ? () => { void openChat(key); } : null;
    if (which === 'runs') return path ? () => { close?.(); document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path } })); } : null;
    if (which === 'jobs') return () => openOverlay('jobs');
    return () => { close?.(); openSwarmOutSettings(); };
  };

  return (
    <section ref={at} tabIndex={-1} className="us-largest" data-testid="usage-top" aria-label={t('usage.top.title')}>
      <Section icon="trending_up" hue="soon" title={t('usage.top.title')}>
        <Views label={t('usage.top.title')} testid="usage-top-kind" value={which} onChange={(k) => { onWhich(k); setNotice(null); }}
          items={KINDS.map((x) => ({ key: x, label: t(`usage.top.${x}`), testid: `usage-top-${x}` }))} />
      </Section>
      {notice && <p className="sf-note us-notice" data-tone="error" role="alert">{notice}</p>}
      {rows.length === 0 ? <p className="sf-note">{t('usage.top.empty')}</p> : (
        <div className="lk-card"><div className="lk-rows">
          {rows.map((g) => {
            const go = way(g);
            const cost = rowCost(g);
            const each = cost != null && g.calls ? money(g.cost_usd / g.calls) : null;
            const times = t(which === 'sessions' ? 'usage.top.turns' : 'usage.top.calls', { count: g.calls, n: g.calls.toLocaleString('en-US') });
            const row = (
              <>
                <span className="lk-say"><span className="lk-cut2">{nameOf(g)}</span>
                  <small>{each ? t(which === 'sessions' ? 'usage.top.perTurn' : 'usage.top.perCall', { times, v: each }) : times}</small></span>
                <b className="us-cost">{cost ?? t('usage.costUnknown')}</b>
              </>
            );
            return go
              ? <button key={g.key ?? ''} type="button" className="lk-row text-left" onClick={go} title={g.title ?? undefined} data-testid="usage-top-open">{row}<Chevron /></button>
              : <div key={g.key ?? ''} className="lk-row" data-testid="usage-top-row">{row}</div>;
          })}
        </div></div>
      )}
    </section>
  );
}
