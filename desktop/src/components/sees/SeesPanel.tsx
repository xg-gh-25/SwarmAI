/**
 * SeesPanel — "What Swarm sees in this chat": one page that answers, in this order, how much
 * was given and does it matter, what was looked up for this message, what else is only in
 * this chat, what is in every chat; and, in the reader, what a part says
 * (docs/design/2026-12-29-what-swarm-sees.md; look: components/look).
 *
 * One tinted card: what was looked up, unless something is wrong (a part that did not go in,
 * a key in the text), which is then red and first.
 *
 * @exports SeesPanel
 */
import '../look/look.css';
import './sees.css';
import { useCallback, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import type { PartGroup, PromptPart, RecallSnapshot, SystemPromptMetadata } from '../../types';
import { isRemote } from '../../services/remoteSession';
import { Act, Chevron, Go, Icon } from '../look';
import { SeesReader, type ReadAt } from './SeesReader';
import { dayOf, factOf, GROUPS, groupOf, HIT_ICON, nameOf, sentences, sizeOf, useSees, whereOf, type Sees } from './seesData';

/** From this share of what the model can read, the number says so: a long chat is summed up sooner. */
const MUCH_PCT = 40;
/** Addresses named beside the count; the rest is counted. */
const EMAILS_NAMED = 2;

export interface SeesPanelProps {
  sessionId: string;
  /** The parts as the last turn's event named them. */
  named: SystemPromptMetadata | null;
  /** What the ring beside the message box says. */
  ringPct?: number | null;
  /** Restart the chat with a summary (the refresh beside the ring); absent where there is none. */
  onRestart?: () => void;
  /** Swarm is answering: the chat cannot be restarted now. */
  busy?: boolean;
  /** It cannot be restarted now for another reason (no connection, a restart going on). */
  restartOff?: boolean;
  onClose: () => void;
}

export function SeesPanel({ sessionId, named, ringPct, onRestart, busy, restartOff, onClose }: SeesPanelProps) {
  const { t } = useTranslation();
  const sees = useSees(sessionId, named);
  const [at, setAt] = useState<ReadAt | null>(null);
  const body = useRef<HTMLDivElement>(null);
  const [more, setMore] = useState(false);
  const { meta } = sees;
  const parts = meta?.parts ?? [];
  const read = useCallback((where: ReadAt) => setAt(where), []);

  // whether there is more below: the fade at the panel's foot says so
  const measure = useCallback(() => {
    const el = body.current;
    if (el) setMore(el.scrollTop + el.clientHeight < el.scrollHeight - 4);
  }, []);
  useLayoutEffect(measure);
  useLayoutEffect(() => {
    if (typeof ResizeObserver === 'undefined' || !body.current) return undefined;
    const seen = new ResizeObserver(measure);
    seen.observe(body.current);
    return () => seen.disconnect();
  }, [measure]);

  const openBrain = () => { onClose(); window.dispatchEvent(new CustomEvent('swarm:show-context')); };
  const first = parts.find((p) => p.group === 'works' && !p.missing) ?? parts.find((p) => !p.missing);
  return (
    <>
      <header className="sw-head">
        <h2>{t('ui.WhatSwarmSees.title')}</h2>
        {first && sees.metaLoad !== 'failed' && <Act small icon="menu_book" onClick={() => read({ part: first.id })}>{t('ui.WhatSwarmSees.readAll')}</Act>}
        <button type="button" className="icon-btn" onClick={onClose} aria-label={t('common.button.close')}><Icon n="close" /></button>
      </header>
      <div className="sw-body" ref={body} onScroll={measure} data-more={more || undefined} data-testid="sees-body">
        {parts.length === 0 || sees.metaLoad === 'failed'
          ? <Empty sees={sees} />
          : <Given sees={sees} parts={parts} meta={meta!} ringPct={ringPct} onRead={read} onBrain={openBrain} box={body}
              onRestart={onRestart && (() => { onClose(); onRestart(); })} busy={busy} restartOff={restartOff} />}
      </div>
      {at && <SeesReader parts={parts} recall={sees.recall} secrets={sees.scan?.secrets ?? []} at={at} local={!isRemote(sessionId)}
        onClose={() => setAt(null)} onLeave={() => { setAt(null); onClose(); }} onBrain={() => { setAt(null); openBrain(); }} />}
    </>
  );
}

function Empty({ sees }: { sees: Sees }) {
  const { t } = useTranslation();
  if (sees.metaLoad === 'loading') return <p className="sw-quiet" role="status">{t('ui.WhatSwarmSees.reading')}</p>;
  const failed = sees.metaLoad === 'failed';
  return (
    <div className="lk-focus sw-text" data-hue={failed ? 'error' : 5} data-testid={failed ? 'sees-failed' : 'sees-none'}>
      <h3>{t(failed ? 'ui.WhatSwarmSees.failed' : 'ui.WhatSwarmSees.noneYet')}</h3>
      <p>{t(failed ? 'ui.WhatSwarmSees.failedWhy' : 'ui.WhatSwarmSees.noneYetWhy')}</p>
      {failed && <Act main icon="refresh" onClick={sees.retry}>{t('ui.WhatSwarmSees.retry')}</Act>}
    </div>
  );
}

function Given({ sees, parts, meta, ringPct, onRead, onBrain, onRestart, busy, restartOff, box }: {
  sees: Sees; parts: PromptPart[]; meta: SystemPromptMetadata; ringPct?: number | null; onRead: (at: ReadAt) => void;
  onBrain: () => void; onRestart?: () => void; busy?: boolean; restartOff?: boolean; box: RefObject<HTMLDivElement | null>;
}) {
  const { t } = useTranslation();
  const missing = parts.filter((p) => p.missing);
  const secrets = sees.scan?.secrets ?? [];
  const wrong = missing.length > 0 || !!meta.degraded || secrets.length > 0;
  const tiles = parts.filter((p) => p.group === 'chat' && p.id !== 'looked' && !p.missing).sort((a, b) => tileRank(a.id) - tileRank(b.id));
  // scrolled to, and lit for a moment: when it is in view already nothing else would show
  const goTo = (g: PartGroup) => {
    const group = box.current?.querySelector<HTMLElement>(`[data-sees-group="${g}"]`);
    if (!group) return;
    group.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    group.focus({ preventScroll: true });
    group.removeAttribute('data-told');
    void group.offsetWidth;               // so a second press lights it again
    group.setAttribute('data-told', '');
  };
  return (
    <>
      <div>
        <Verdict meta={meta} complete={!missing.length && !meta.degraded} ringPct={ringPct} />
        <div className="sw-bar" data-testid="sees-bar">
          {GROUPS.map((g) => ({ ...g, tokens: sum(parts, g.key), name: t(`ui.WhatSwarmSees.group_${g.key}`) })).filter((g) => g.tokens > 0).map((g) => (
            <button key={g.key} type="button" className="text-left" data-hue={g.hue} style={{ flexGrow: g.tokens }} onClick={() => goTo(g.key)}
              aria-label={t('ui.WhatSwarmSees.goTo', { name: g.name, size: sizeOf(g.tokens) })} data-testid={`sees-bar-${g.key}`}>
              <span>{g.name}</span><em>{sizeOf(g.tokens)}</em><Icon n="expand_more" size="xs" />
            </button>
          ))}
        </div>
        <Safety sees={sees} parts={parts} />
      </div>
      {(missing.length > 0 || meta.degraded) && <Missing missing={missing} onRestart={onRestart} busy={busy} restartOff={restartOff} />}
      {secrets.length > 0 && <Key sees={sees} parts={parts} onRead={onRead} />}
      <div className="sw-chat" data-hue={groupOf('chat').hue} data-sees-group="chat" tabIndex={-1}><Looked sees={sees} plain={wrong} given={parts.some((p) => p.id === 'looked')} onRead={onRead} /></div>
      {tiles.length > 0 && (
        <section>
          <h3 className="sw-title">{t('ui.WhatSwarmSees.alsoOnly')}</h3>
          <div className="sw-tiles">{tiles.map((p) => <PartTile key={p.id} part={p} onRead={onRead} />)}</div>
        </section>
      )}
      <section>
        <h3 className="sw-title">{t('ui.WhatSwarmSees.everyChat')}</h3>
        <div className="sw-groups">
          <Group of="works" parts={parts} onRead={onRead} />
          <Group of="you" parts={parts} onRead={onRead}><Go onClick={onBrain}>{t('ui.WhatSwarmSees.changeAll')}</Go></Group>
          <Group of="learned" parts={parts} onRead={onRead}><Go onClick={onBrain}>{t('ui.WhatSwarmSees.seeAll')}</Go></Group>
        </div>
      </section>
    </>
  );
}

const sum = (parts: PromptPart[], g: PartGroup) => parts.reduce((n, p) => n + (p.group === g ? p.tokens : 0), 0);

/** The number, and in a sentence whether it matters. */
function Verdict({ meta, complete, ringPct }: { meta: SystemPromptMetadata; complete: boolean; ringPct?: number | null }) {
  const { t, i18n } = useTranslation();
  const share = meta.window > 0 ? Math.round((meta.totalTokens / meta.window) * 100) : null;
  const pct = share === null ? '' : share < 1 ? t('ui.WhatSwarmSees.pctUnder') : t('ui.WhatSwarmSees.pct', { n: share });
  const much = share !== null && share >= MUCH_PCT;
  const said = share === null ? [t('ui.WhatSwarmSees.tokensFirst')] : much ? [t('ui.WhatSwarmSees.tokensMuch', { pct })] : [t('ui.WhatSwarmSees.tokensOf', { pct })];
  if (!much) {
    if (complete) said.push(t('ui.WhatSwarmSees.notCut'));
    // a ring still behind this turn would say that more counts to less
    if (ringPct != null && Math.round(ringPct) >= (share ?? 0)) said.push(t('ui.WhatSwarmSees.ring', { n: Math.round(ringPct) }));
  }
  return (
    <div className="sw-verdict" data-much={much || undefined} data-testid="sees-verdict">
      <b>{sizeOf(meta.totalTokens)}</b><p>{sentences(said, i18n.language)}</p>
    </div>
  );
}

/** Whether a password or a key is in it, and how it was put together. */
function Safety({ sees, parts }: { sees: Sees; parts: PromptPart[] }) {
  const { t, i18n } = useTranslation();
  const [how, setHow] = useState(false);
  const { scan, scanLoad } = sees;
  const emails = scan?.emails ?? [];
  const named = emails.slice(0, EMAILS_NAMED).join(t('ui.WhatSwarmSees.listJoin'));
  const addresses = { count: emails.length, list: emails.length > EMAILS_NAMED ? t('ui.WhatSwarmSees.emailsMore', { list: named, count: emails.length - EMAILS_NAMED }) : named };
  let icon = 'policy', tone: string | undefined, said: ReactNode;
  if (scan && scan.secretCount > 0) {
    icon = 'error'; tone = 'error';
    said = [t('ui.WhatSwarmSees.keys', { count: scan.secretCount }), emails.length > 0 && t('ui.WhatSwarmSees.emailsBeside', addresses)].filter(Boolean).join(t('ui.WhatSwarmSees.listJoin'));
  } else if (scan?.scanned) {
    icon = 'verified_user'; tone = 'good';
    said = sentences([t('ui.WhatSwarmSees.clean'), emails.length > 0 && t('ui.WhatSwarmSees.emails', addresses)], i18n.language);
  } else if (scanLoad === 'failed') {
    icon = 'warning'; tone = 'soon';
    said = <>{t('ui.WhatSwarmSees.scanFailed')} <Act small icon="refresh" onClick={sees.retry}>{t('ui.WhatSwarmSees.retry')}</Act></>;
  } else said = t('ui.WhatSwarmSees.scanning');
  const went = parts.filter((p) => p.file && !p.missing);
  const has = (id: string) => went.some((p) => p.id === id);
  const inEvery = sentences([t('ui.WhatSwarmSees.how1b', { count: went.length }), has('evolution') && t('ui.WhatSwarmSees.how1bRules'),
    has('timeline') && t('ui.WhatSwarmSees.how1bEvents')], i18n.language);
  return (
    <>
      <div className="sw-foot">
        <span className="sw-safety" data-hue={tone} role="status" data-testid="sees-safety"><Icon n={icon} />{said}</span>
        <Act small aria-expanded={how} onClick={() => setHow((o) => !o)} data-testid="sees-how">{t('ui.WhatSwarmSees.how')}<Icon n={how ? 'expand_less' : 'expand_more'} /></Act>
      </div>
      {how && (
        <ol className="sw-how">
          {[1, 2, 3, 4].map((n) => <li key={n}><b>{t(`ui.WhatSwarmSees.how${n}`)}</b> {n === 1 ? inEvery : t(`ui.WhatSwarmSees.how${n}b`)}</li>)}
        </ol>
      )}
    </>
  );
}

function Missing({ missing, onRestart, busy, restartOff }: { missing: PromptPart[]; onRestart?: () => void; busy?: boolean; restartOff?: boolean }) {
  const { t, i18n } = useTranslation();
  const one = missing.length === 1 ? missing[0] : null;
  const title = one ? t('ui.WhatSwarmSees.missingOne', { name: nameOf(one, t) })
    : missing.length ? t('ui.WhatSwarmSees.missingMany', { count: missing.length }) : t('ui.WhatSwarmSees.missingUnnamed');
  const why = one?.id === 'resume' ? t('ui.WhatSwarmSees.missingResume')
    : one?.file ? t('ui.WhatSwarmSees.missingFile', { file: bare(one.file) })
      : missing.length > 1 ? t('ui.WhatSwarmSees.missingNames', { names: missing.map((p) => nameOf(p, t)).join(t('ui.WhatSwarmSees.listJoin')) }) : t('ui.WhatSwarmSees.missingSome');
  return (
    <div className="lk-focus sw-text" data-hue="error" data-testid="sees-missing">
      <div className="sw-line-head"><span className="lk-mark"><Icon n="warning" /></span><h3>{title}</h3></div>
      <p>{sentences([why, onRestart && t('ui.WhatSwarmSees.restartWhy')], i18n.language)}</p>
      {onRestart && (
        <div className="lk-acts">
          <Act main icon="refresh" disabled={busy || restartOff} onClick={onRestart} data-testid="sees-restart">{t('ui.WhatSwarmSees.restart')}</Act>
          {busy && <small>{t('ui.WhatSwarmSees.restartWait')}</small>}
        </div>
      )}
    </div>
  );
}

function Key({ sees, parts, onRead }: { sees: Sees; parts: PromptPart[]; onRead: (at: ReadAt) => void }) {
  const { t, i18n } = useTranslation();
  const { secrets, secretCount } = sees.scan!;
  const where = [...new Set(secrets.map((s) => s.part))].map((id) => parts.find((p) => p.id === id)).filter((p): p is PromptPart => !!p);
  const names = where.map((p) => nameOf(p, t)).join(t('ui.WhatSwarmSees.listJoin'));
  const said = secretCount > 1
    ? [t('ui.WhatSwarmSees.keyWhereMany', { names }), t('ui.WhatSwarmSees.keyEveryMany')]
    : [t('ui.WhatSwarmSees.keyWhere', { value: secrets[0].value, name: names }), t(where.some((p) => p.group !== 'chat') ? 'ui.WhatSwarmSees.keyEvery' : 'ui.WhatSwarmSees.keyThis')];
  return (
    <div className="lk-focus sw-text" data-hue="error" data-testid="sees-key">
      <div className="sw-line-head"><span className="lk-mark"><Icon n="key" /></span>
        <h3>{secretCount > 1 ? t('ui.WhatSwarmSees.keyMany', { count: secretCount }) : t('ui.WhatSwarmSees.keyOne')}</h3></div>
      <p>{sentences(said, i18n.language)}</p>
      <div className="lk-acts"><Act main icon="search" onClick={() => onRead({ part: secrets[0].part, line: secrets[0].line })}>{t('ui.WhatSwarmSees.showWhere')}</Act></div>
    </div>
  );
}

/** `plain`: something above it is wrong and takes the page's one tint. */
function Looked({ sees, plain, given, onRead }: { sees: Sees; plain: boolean; given: boolean; onRead: (at: ReadAt) => void }) {
  const { t, i18n } = useTranslation();
  const { recall, recallLoad } = sees;
  const hits = recall?.hits ?? [];
  let title = t('ui.WhatSwarmSees.looked'), body: ReactNode;
  if (!recall) body = <p>{t(recallLoad === 'failed' ? 'ui.WhatSwarmSees.lookedFailed' : 'ui.WhatSwarmSees.lookedReading')}</p>;
  else if (!recall.ran) {
    title = t('ui.WhatSwarmSees.notYetLooked');
    body = <p>{t('ui.WhatSwarmSees.notYetLookedWhy')}</p>;
  } else if (!hits.length) {
    title = t('ui.WhatSwarmSees.nothingFound');
    body = <><Words recall={recall} /><p>{t('ui.WhatSwarmSees.toldAgain')}</p></>;
  } else {
    body = (
      <>
        <Words recall={recall} />
        <div className="sw-hits">
          {hits.map((h, i) => (
            <button key={i} type="button" className="lk-row text-left" onClick={() => onRead({ part: 'looked', hit: i })} data-testid="sees-hit">
              <Icon n={HIT_ICON[h.kind]} />
              <span className="lk-say"><span className="lk-cut">{h.title || t('ui.WhatSwarmSees.untitledChat')}</span>
                <small>{[whereOf(h, t), dayOf(h.date, i18n.language)].filter(Boolean).join(' · ')}</small></span>
              <Chevron />
            </button>
          ))}
        </div>
      </>
    );
  }
  return (
    <div className={`${plain ? 'lk-card sw-plain' : 'lk-focus'} sw-text`} data-hue={groupOf('chat').hue} data-testid="sees-looked">
      <div className="sw-line-head"><span className="lk-mark"><Icon n="travel_explore" /></span><h3>{title}</h3>
        {hits.length > 0 && <span className="lk-count">{hits.length}</span>}
        {recallLoad === 'failed' && given && <><span className="lk-gap" /><Act small icon="menu_book" onClick={() => onRead({ part: 'looked' })}>{t('ui.WhatSwarmSees.readLooked')}</Act></>}
      </div>
      {body}
    </div>
  );
}

function Words({ recall }: { recall: RecallSnapshot }) {
  const { t } = useTranslation();
  return recall.keywords.length ? <div className="sw-words">{t('ui.WhatSwarmSees.searchedFor')} <b>{recall.keywords.join(', ')}</b></div> : null;
}

/** Each tile's icon, in the order the tiles stand. */
const TILE_ICON: Record<string, string> = {
  brain: 'hexagon', days: 'calendar_month', mcp: 'extension', runs: 'bolt', hives: 'dns', chats: 'chat_bubble', north: 'monitoring',
  ui: 'desktop_windows', terminal: 'terminal', resume: 'history', onboarding: 'waving_hand', audit: 'fact_check',
};

const TILE_ORDER = Object.keys(TILE_ICON);
/** A part this list does not know comes last. */
const tileRank = (id: string) => (TILE_ORDER.indexOf(id) + 1) || TILE_ORDER.length + 1;

function PartTile({ part, onRead }: { part: PromptPart; onRead: (at: ReadAt) => void }) {
  const { t } = useTranslation();
  return (
    <button type="button" className="lk-tile text-left" data-hue={groupOf('chat').hue} data-wide={part.id === 'brain' || undefined}
      onClick={() => onRead({ part: part.id })} data-testid={`sees-part-${part.id}`}>
      <Icon n={TILE_ICON[part.id] ?? 'notes'} />
      <span className="lk-tile-what">{nameOf(part, t)}<small>{[factOf(part, t), sizeOf(part.tokens)].filter(Boolean).join(' · ')}</small></span>
      <Chevron />
    </button>
  );
}

const bare = (file: string) => file.replace(/\.md$/, '');

function Group({ of, parts, onRead, children }: { of: PartGroup; parts: PromptPart[]; onRead: (at: ReadAt) => void; children?: ReactNode }) {
  const { t } = useTranslation();
  const mine = parts.filter((p) => p.group === of);
  const { hue, icon } = groupOf(of);
  if (!mine.length) return null;
  return (
    <div className="sw-group" data-hue={hue} data-sees-group={of} tabIndex={-1} data-testid={`sees-group-${of}`}>
      <div className="sw-group-head"><span className="lk-mark"><Icon n={icon} /></span><h4>{t(`ui.WhatSwarmSees.group_${of}`)}</h4>{children}</div>
      <div className="sw-files">
        {mine.map((p) => (p.missing
          ? <div key={p.id} className="sw-file" data-missing data-testid={`sees-part-${p.id}`}><span>{nameOf(p, t)}</span><small>{t('ui.WhatSwarmSees.notIn')}</small></div>
          : (
            <button key={p.id} type="button" className="sw-file text-left" onClick={() => onRead({ part: p.id })} data-testid={`sees-part-${p.id}`}>
              <span className="sw-name"><span>{nameOf(p, t)}</span>{p.file && <code>{bare(p.file)}</code>}</span>
              <em>{sizeOf(p.tokens)}</em><Chevron />
            </button>
          )))}
      </div>
    </div>
  );
}
