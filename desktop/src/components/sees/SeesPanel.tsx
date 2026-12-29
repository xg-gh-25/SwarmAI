/**
 * SeesPanel — "What Swarm sees in this chat": one narrow list of everything Swarm was given, by
 * group: how much it is and whether it matters, each context file by its file name, how it is
 * loaded and its size, and what is only in this chat. What is pressed is read in the Canvas at
 * the right (docs/design/2026-12-29-what-swarm-sees.md; ./seesView, ./SeesCanvas).
 *
 * The panel does not change while things are read: it keeps its height, and the row that was
 * pressed stays at its place on the screen while the Canvas unfolds beside it (`useHeldRow`).
 *
 * @exports SeesPanel
 */
import '../look/look.css';
import './sees.css';
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { PromptPart, RecallHit, SystemPromptMetadata } from '../../types';
import { isRemote } from '../../services/remoteSession';
import { rectToCssScale } from '../../utils/layoutViewport';
import { Act, Find, Icon } from '../look';
import { CopyText } from './CopyText';
import { atOf, calledOf, fromOf, GROUPS, HIT_ICON, loadOf, nameOf, partSizeOf, readable, refOf, sentences, sizeOf } from './seesData';
import { keepHeight, readAgain, setTyped, step, useSearch, useSees, type Search, type Sees } from './seesStore';
import { showPart, showsGiven, type SeesView } from './seesView';
import { useHeldRow } from './useHeldRow';

/** From this share of what the model can read, the number says so: a long chat is summed up sooner. */
const MUCH_PCT = 40;
/** The lines at the list's foot that fade out while there is more below (sees.css), CSS px. */
const FADE = 26;

export interface SeesPanelProps {
  sessionId: string;
  /** The parts as the last turn's event named them (no texts). */
  named: SystemPromptMetadata | null;
  /** What the Canvas shows of them now, if anything. */
  shown: SeesView | null;
  /** Restart the chat with a summary (the refresh beside the ring); absent where there is none. */
  onRestart?: () => void;
  /** Swarm is answering: the chat cannot be restarted now. */
  busy?: boolean;
  /** It cannot be restarted now for another reason (no connection, a restart going on). */
  restartOff?: boolean;
  onClose: () => void;
}

/** *row* in sight in *list*, clear of what fades out at its foot (*clear*). */
function reveal(list: HTMLElement, row: HTMLElement, clear: boolean) {
  const [b, r, scale] = [list.getBoundingClientRect(), row.getBoundingClientRect(), rectToCssScale()];
  const below = (r.bottom - b.bottom) * scale + (clear ? FADE : 0);
  const by = r.top < b.top ? (r.top - b.top) * scale : Math.max(0, below);
  if (by) list.scrollTop += by;
}

/** What a press on a row opens. */
type Open = (part: PromptPart, at?: Pick<SeesView, 'hit' | 'line'>) => void;

export function SeesPanel({ sessionId, named, shown, onRestart, busy, restartOff, onClose }: SeesPanelProps) {
  const { t } = useTranslation();
  const sees = useSees(sessionId);
  // opened: read again, unless that is what the line above has just begun
  useEffect(() => readAgain(sessionId, { unlessReading: true }), [sessionId]);
  const search = useSearch(sessionId, sees);
  const meta = sees.meta ?? named;
  const parts = meta?.parts ?? [];
  const inside = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const find = useRef<HTMLInputElement>(null);
  const [how, setHow] = useState(false);
  const [more, setMore] = useState(false);
  const mine = shown?.sessionId === sessionId ? shown : null;
  const searching = !!sees.typed.trim();
  const secrets = sees.scan?.secrets ?? [];
  const { hold, holding } = useHeldRow(inside, body);
  // the keys work in the list from the start
  useEffect(() => { inside.current?.focus({ preventScroll: true }); }, []);

  // whether there is more below: the fade over the list's foot says so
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

  // As high as everything in it, from the moment that is known: a search, an explanation or
  // another turn changes what is in it, not the panel.
  const whole = parts.length > 0 && sees.metaLoad === 'ready' && sees.recallLoad !== 'loading' && sees.scanLoad !== 'loading' && !searching && !how;
  useLayoutEffect(() => {
    const [box, el] = [inside.current, body.current];
    if (whole && !sees.height && box && el) keepHeight(sessionId, box.offsetHeight - el.clientHeight + el.scrollHeight);
  }, [whole, sees.height, sessionId]);

  const open: Open = (part, at) => {
    hold(document.activeElement, !mine); // nothing of it on show: the Canvas may unfold now
    // until that is known, a key may be in it
    const key = !sees.scanned || secrets.some((s) => s.part === part.id);
    const given = showsGiven(part, { local: !isRemote(sessionId), key, searching });
    showPart(part, calledOf(part, t), { sessionId, part: part.id, given, ...at });
  };
  /** Enter in the search: on from the place on show, or to the first part that has the words. */
  const goOn = (by: 1 | -1) => {
    if (mine?.given && step(sessionId, by)) return;
    const to = search.having.find((p) => p.id === mine?.part) ?? search.having[0];
    if (to) open(to);
  };
  const clear = () => { setTyped(sessionId, ''); find.current?.focus(); };

  // the row of what is on show stays in sight when another one gets there by itself (the search)
  const on = mine && `${mine.part} ${mine.hit?.is ?? ''}`;
  useLayoutEffect(() => {
    const [el, row] = [body.current, body.current?.querySelector<HTMLElement>('[data-on]')];
    if (!el || !row || holding()) return;
    reveal(el, row, row !== document.activeElement); // one that was pressed does not move
  }, [on, searching, how, holding]);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const by = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0;
    if (!by || (e.target as Element).closest('input, .sw-how') || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey) return;
    const rows = Array.from(body.current?.querySelectorAll<HTMLButtonElement>('button[data-part]:not([data-without])') ?? []);
    const at = rows.indexOf(document.activeElement as HTMLButtonElement);
    const from = at >= 0 ? at : rows.findIndex((r) => r.hasAttribute('data-on'));
    const to = rows[from < 0 ? 0 : from + by];
    e.preventDefault();
    if (!to) return;
    to.focus({ preventScroll: true });
    reveal(body.current!, to, true);
    to.click();
  };

  const ready = parts.length > 0 && sees.metaLoad !== 'failed';
  return (
    <div ref={inside} tabIndex={-1} className="sw-inside" style={{ height: sees.height || undefined }} onKeyDown={onKeyDown}>
      <header className="sw-head">
        <h2>{t('ui.WhatSwarmSees.title')}</h2>
        <button type="button" className="icon-btn" onClick={onClose} aria-label={t('common.button.close')}><Icon n="close" /></button>
      </header>
      {ready && (
        <div className="sw-find">
          <Find ref={find} placeholder={t('ui.WhatSwarmSees.find')} aria-label={t('ui.WhatSwarmSees.find')} value={sees.typed} onChange={(e) => setTyped(sessionId, e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) { e.preventDefault(); goOn(e.shiftKey ? -1 : 1); } }} data-testid="sees-find">
            {sees.typed && <button type="button" onClick={clear} aria-label={t('ui.WhatSwarmSees.clear')} data-testid="sees-find-clear"><Icon n="close" size="xs" /></button>}
          </Find>
          <span className="sr-only" role="status">{search.ready && (search.total ? t('ui.WhatSwarmSees.foundIn', { count: search.total }) : t('ui.WhatSwarmSees.foundNone'))}</span>
        </div>
      )}
      <div className="sw-body" ref={body} onScroll={measure} data-more={more || undefined} data-testid="sees-body">
        {!ready ? <NothingGiven sessionId={sessionId} load={sees.metaLoad} /> : (
          <>
            {!searching && (
              <>
                <Verdict sessionId={sessionId} sees={sees} meta={meta!} />
                {(meta!.degraded || parts.some((p) => p.missing)) && <Missing missing={parts.filter((p) => p.missing)} onRestart={onRestart && (() => { onClose(); onRestart(); })} busy={busy} restartOff={restartOff} />}
                {secrets.length > 0 && <Key sees={sees} parts={parts} onOpen={open} />}
              </>
            )}
            {search.ready && !search.total && <p className="sw-quiet">{t('ui.WhatSwarmSees.foundNone')}</p>}
            <List parts={parts} sees={sees} search={searching ? search : null} shown={mine} onOpen={open} />
          </>
        )}
      </div>
      {ready && (
        <footer className="sw-foot">
          {how && <How parts={parts} />}
          <CopyText label={t('ui.WhatSwarmSees.copyAll')} ready={readable(parts).every((p) => p.text)} text={() => readable(parts).map((p) => p.text).join('\n\n')} />
          <span className="lk-gap" />
          <Act small aria-expanded={how} onClick={() => setHow((o) => !o)} data-testid="sees-how">{t('ui.WhatSwarmSees.how')}<Icon n={how ? 'expand_more' : 'expand_less'} size="xs" /></Act>
        </footer>
      )}
    </div>
  );
}

/** No parts to list: nothing was given yet, or it could not be read. */
export function NothingGiven({ sessionId, load }: { sessionId: string; load: Sees['metaLoad'] }) {
  const { t } = useTranslation();
  if (load === 'loading') return <p className="sw-quiet" role="status">{t('ui.WhatSwarmSees.reading')}</p>;
  const failed = load === 'failed';
  return (
    <div className="lk-focus sw-text" data-hue={failed ? 'error' : 5} data-testid={failed ? 'sees-failed' : 'sees-none'}>
      <h3>{t(failed ? 'ui.WhatSwarmSees.failed' : 'ui.WhatSwarmSees.noneYet')}</h3>
      <p>{t(failed ? 'ui.WhatSwarmSees.failedWhy' : 'ui.WhatSwarmSees.noneYetWhy')}</p>
      {failed && <Act main small icon="refresh" onClick={() => readAgain(sessionId, { retry: true })}>{t('ui.WhatSwarmSees.retry')}</Act>}
    </div>
  );
}

/** The number, and in a sentence whether it matters and whether a password or a key is in it. */
function Verdict({ sessionId, sees, meta }: { sessionId: string; sees: Sees; meta: SystemPromptMetadata }) {
  const { t, i18n } = useTranslation();
  const share = meta.window > 0 ? Math.round((meta.totalTokens / meta.window) * 100) : null;
  const pct = share === null ? '' : share < 1 ? t('ui.WhatSwarmSees.pctUnder') : t('ui.WhatSwarmSees.pct', { n: share });
  const much = share !== null && share >= MUCH_PCT;
  const { scan, scanLoad } = sees;
  const said = sentences([
    share === null ? t('ui.WhatSwarmSees.tokensFirst') : t(much ? 'ui.WhatSwarmSees.tokensMuch' : 'ui.WhatSwarmSees.tokensOf', { pct }),
    !much && !meta.degraded && !meta.parts.some((p) => p.missing) && t('ui.WhatSwarmSees.notCut'),
    scan?.scanned && !scan.secretCount && t('ui.WhatSwarmSees.clean'),
    !scan && t(scanLoad === 'failed' ? 'ui.WhatSwarmSees.scanFailed' : 'ui.WhatSwarmSees.scanning'),
  ], i18n.language);
  return (
    <div className="sw-verdict" data-much={much || undefined} data-testid="sees-verdict">
      <b>{sizeOf(meta.totalTokens)}</b>
      <p role="status">{said}{!scan && scanLoad === 'failed' && <> <button type="button" className="sw-again" onClick={() => readAgain(sessionId, { retry: true })}>{t('ui.WhatSwarmSees.retry')}</button></>}</p>
    </div>
  );
}

function Missing({ missing, onRestart, busy, restartOff }: { missing: PromptPart[]; onRestart?: () => void; busy?: boolean; restartOff?: boolean }) {
  const { t, i18n } = useTranslation();
  const one = missing.length === 1 ? missing[0] : null;
  const title = one ? t('ui.WhatSwarmSees.missingOne', { name: calledOf(one, t) })
    : missing.length ? t('ui.WhatSwarmSees.missingMany', { count: missing.length }) : t('ui.WhatSwarmSees.missingUnnamed');
  const why = one?.id === 'resume' ? t('ui.WhatSwarmSees.missingResume')
    : missing.length > 1 ? t('ui.WhatSwarmSees.missingNames', { names: missing.map((p) => calledOf(p, t)).join(t('ui.WhatSwarmSees.listJoin')) }) : t('ui.WhatSwarmSees.missingSome');
  return (
    <div className="lk-focus sw-text" data-hue="error" data-testid="sees-missing">
      <h3>{title}</h3>
      <p>{sentences([why, onRestart && t('ui.WhatSwarmSees.restartWhy')], i18n.language)}</p>
      {onRestart && (
        <div className="lk-acts">
          <Act main small icon="refresh" disabled={busy || restartOff} onClick={onRestart} data-testid="sees-restart">{t('ui.WhatSwarmSees.restart')}</Act>
          {busy && <small>{t('ui.WhatSwarmSees.restartWait')}</small>}
        </div>
      )}
    </div>
  );
}

function Key({ sees, parts, onOpen }: { sees: Sees; parts: PromptPart[]; onOpen: Open }) {
  const { t, i18n } = useTranslation();
  const { secrets, secretCount } = sees.scan!;
  const where = [...new Set(secrets.map((s) => s.part))].map((id) => parts.find((p) => p.id === id)).filter((p): p is PromptPart => !!p);
  const names = where.map((p) => calledOf(p, t)).join(t('ui.WhatSwarmSees.listJoin'));
  const said = secretCount > 1
    ? [t('ui.WhatSwarmSees.keyWhereMany', { names }), t('ui.WhatSwarmSees.keyEveryMany')]
    : [t('ui.WhatSwarmSees.keyWhere', { value: secrets[0].value, name: names }), t(where.some((p) => p.group !== 'chat') ? 'ui.WhatSwarmSees.keyEvery' : 'ui.WhatSwarmSees.keyThis')];
  const first = where[0];
  return (
    <div className="lk-focus sw-text" data-hue="error" data-testid="sees-key">
      <h3>{secretCount > 1 ? t('ui.WhatSwarmSees.keyMany', { count: secretCount }) : t('ui.WhatSwarmSees.keyOne')}</h3>
      <p>{sentences(said, i18n.language)}</p>
      {first && <div className="lk-acts"><Act main small icon="search" onClick={(e) => { e.currentTarget.focus({ preventScroll: true }); onOpen(first, { line: secrets.find((s) => s.part === first.id)!.line }); }} data-testid="sees-key-where">{t('ui.WhatSwarmSees.showWhere')}</Act></div>}
    </div>
  );
}

/** Everything, by group. While words are searched for, each part says how often it has them. */
function List({ parts, sees, search, shown, onOpen }: { parts: PromptPart[]; sees: Sees; search: Search | null; shown: SeesView | null; onOpen: Open }) {
  const { t } = useTranslation();
  const hits = search ? [] : sees.recall?.hits ?? [];
  const shownHit = shown?.hit ? atOf(hits, shown.hit) : -1;
  return (
    <div className="sw-list" data-testid="sees-list">
      {GROUPS.map((g) => ({ ...g, parts: parts.filter((p) => p.group === g.key), name: t(`ui.WhatSwarmSees.group_${g.key}`) })).filter((g) => g.parts.length || g.key === 'chat').map((g) => (
        <div key={g.key} data-hue={g.hue} role="group" aria-label={g.name} data-testid={`sees-group-${g.key}`}>
          <h4>{g.name}{!search && g.parts.length > 0 && <em>{sizeOf(g.parts.reduce((n, p) => n + p.tokens, 0))}</em>}</h4>
          {g.key === 'chat' && !search && <NotLookedUp sees={sees} given={g.parts.some((p) => p.id === 'looked')} />}
          {g.parts.map((p) => [
            <Row key={p.id} part={p} sees={sees} search={search} on={shown?.part === p.id && shownHit < 0} onOpen={onOpen} />,
            ...(p.id === 'looked' ? hits.map((h, i) => <HitRow key={`hit ${i}`} hit={h} at={i} on={shown?.part === p.id && shownHit === i} onOpen={() => onOpen(p, { hit: refOf(hits, i) })} />) : []),
          ])}
        </div>
      ))}
    </div>
  );
}

function Row({ part, sees, search, on, onOpen }: { part: PromptPart; sees: Sees; search: Search | null; on: boolean; onOpen: Open }) {
  const { t } = useTranslation();
  const name = nameOf(part, t);
  const own = part.file && name !== part.file ? name : '';
  if (part.missing) {
    return <div className="sw-row" data-missing data-testid={`sees-part-${part.id}`}>{part.file ? <code>{part.file}</code> : <span>{name}</span>}<small>{t('ui.WhatSwarmSees.notIn')}</small></div>;
  }
  const none = part.id === 'looked' && !!sees.recall?.ran && !sees.recall.hits.length;
  const load = none ? t('ui.WhatSwarmSees.nothingFound') : loadOf(part, t);
  const size = partSizeOf(part, t);
  const count = search?.counts.get(part.id);
  const says = search ? (count ? t('ui.WhatSwarmSees.foundIn', { count }) : '') : [load, t('ui.WhatSwarmSees.tokens', { size })].filter(Boolean).join(t('ui.WhatSwarmSees.listJoin'));
  return (
    <button type="button" className="sw-row text-left" data-part={part.id} data-on={on || undefined} aria-current={on || undefined} data-without={count === 0 || undefined}
      onClick={(e) => { e.currentTarget.focus({ preventScroll: true }); onOpen(part); }} data-testid={`sees-part-${part.id}`}
      title={own || name}
      aria-label={[part.file ?? name, own, says].filter(Boolean).join(t('ui.WhatSwarmSees.listJoin'))}>
      {part.file && <code>{part.file}</code>}<span>{part.file ? own : name}</span>
      {search ? !!count && <em className="sw-count">{count}</em> : <>{load && <i>{load}</i>}<em>{size}</em></>}
    </button>
  );
}

function HitRow({ hit, at, on, onOpen }: { hit: RecallHit; at: number; on: boolean; onOpen: () => void }) {
  const { t, i18n } = useTranslation();
  const name = hit.title || t('ui.WhatSwarmSees.untitledChat');
  const says = [name, fromOf(hit, t, i18n.language)].filter(Boolean).join(t('ui.WhatSwarmSees.listJoin'));
  return (
    <button type="button" className="sw-row sw-hit text-left" data-part="looked" data-hit={at} data-on={on || undefined} aria-current={on || undefined}
      onClick={(e) => { e.currentTarget.focus({ preventScroll: true }); onOpen(); }} title={says} aria-label={says} data-testid="sees-hit">
      <Icon n={HIT_ICON[hit.kind]} size="xs" /><span>{name}</span>
    </button>
  );
}

/** Where the row of what was looked up would be, or over it: that nothing was yet, or that it is not known. */
function NotLookedUp({ sees, given }: { sees: Sees; given: boolean }) {
  const { t } = useTranslation();
  const said: ReactNode = sees.recallLoad === 'failed' ? t('ui.WhatSwarmSees.lookedFailed') : !given && sees.recall && !sees.recall.ran ? t('ui.WhatSwarmSees.notYetLooked') : null;
  return said && <p className="sw-row sw-note" data-testid="sees-not-looked">{said}</p>;
}

/** How it was put together, in four steps. */
function How({ parts }: { parts: PromptPart[] }) {
  const { t, i18n } = useTranslation();
  const went = parts.filter((p) => p.file && !p.missing);
  const has = (load: string) => went.some((p) => p.facts.load === load);
  const inEvery = sentences([t('ui.WhatSwarmSees.how1b', { count: went.length }), has('rules') && t('ui.WhatSwarmSees.how1bRules'),
    has('summaries') && t('ui.WhatSwarmSees.how1bEvents')], i18n.language);
  return (
    <ol className="sw-how" tabIndex={0} data-testid="sees-how-steps">
      {[1, 2, 3, 4].map((n) => <li key={n}><b>{t(`ui.WhatSwarmSees.how${n}`)}</b> {n === 1 ? inEvery : t(`ui.WhatSwarmSees.how${n}b`)}</li>)}
    </ol>
  );
}
