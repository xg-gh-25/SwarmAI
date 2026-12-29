/**
 * SeesCanvas — what the Canvas adds to a part of what Swarm was given, opened from "What Swarm
 * sees in this chat" (docs/design/2026-12-29-what-swarm-sees.md):
 *
 * - `SeesStrip`  the line over the text: how much of the file Swarm gets, the two sides when they
 *   say different things, that a text is no file, where the key is; Copy; the way to the Brain
 * - `SeesGiven`  the text Swarm was given, in the same editor as every file, read-only
 *   (FileEditorCore `given`). It comes from the chat's own record, never from a path
 *
 * @exports SeesStrip, SeesGiven
 */
import './sees.css';
import { useCallback, useContext, useEffect, useMemo, useRef, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { PromptPart, RecallHit } from '../../types';
import { chatService } from '../../services/chat';
import { openOverlayAt } from '../../utils/overlayTarget';
import { isRemote } from '../../services/remoteSession';
import { subscribeFileChanged } from '../../hooks/fileChangedBroker';
import FileEditorCore, { type GivenText } from '../common/FileEditorCore';
import { CanvasShown } from '../file-viewer/CanvasBeside';
import { getOverlayCtxBridge } from '../layout/overlayRegistry';
import { FILES } from '../places/brain/brainRows';
import { Act, Icon } from '../look';
import { CopyText } from './CopyText';
import { NothingGiven } from './SeesPanel';
import { atOf, calledOf, hueOf, listSizeOf, partlyOf, partSizeOf, readable, sizeOf } from './seesData';
import { readAgain, setStep, setTyped, useSearch, useSees, type Search, type Sees } from './seesStore';
import { keysOf, textOf } from './seesText';
import { hasBothSides, showPart, type SeesView } from './seesView';

const say = (message: string) => document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message, severity: 'warning', id: 'what-swarm-sees' } }));

/** *dirty*: the file on show has unsaved edits, so nothing takes its place by itself. */
export function SeesStrip({ view, dirty }: { view: SeesView; dirty: boolean }) {
  const { t, i18n } = useTranslation();
  const { sessionId } = view;
  const sees = useSees(sessionId);
  const search = useSearch(sessionId, sees);
  const part = sees.meta?.parts.find((p) => p.id === view.part && !p.missing);
  useToTheWords(view, search, dirty);

  // the file was written: Swarm may have another text of it now than the file has
  const file = part?.file;
  const wasDirty = useRef(dirty);
  useEffect(() => {
    if (wasDirty.current && !dirty) readAgain(sessionId);
    wasDirty.current = dirty;
  }, [dirty, sessionId]);
  useEffect(() => (file ? subscribeFileChanged((e) => {
    const path = (e as CustomEvent<{ path?: string }>).detail?.path?.replace(/\\/g, '/');
    if (path?.endsWith(`.context/${file}`)) readAgain(sessionId);
  }) : undefined), [file, sessionId]);

  if (!part) return null;
  const local = !isRemote(sessionId);
  const both = hasBothSides(part, local);
  const changed = !!part.facts.changed;
  const key = sees.scan?.secrets.some((s) => s.part === part.id) ?? false;
  const inBrain = local && (part.group === 'you' || part.group === 'learned');
  const show = (given: boolean) => showPart(part, calledOf(part, t), { sessionId, part: part.id, given });
  const size = listSizeOf(part.tokens);
  const side = (given: boolean, name: string, tokens: string) => (
    <button type="button" aria-pressed={view.given === given} onClick={() => show(given)} data-testid={given ? 'sees-side-given' : 'sees-side-file'}>{name} <em>{tokens}</em></button>
  );
  // (of a file that changed it is not known whether the key is still in it)
  const warns = key && (view.given || !changed);
  const marked = warns && view.given && keysOf(part, sees.scan!.secrets, textOf(part, sees.recall, t, i18n.language).text).length > 0;
  const keySays = warns && <><b>{t(marked ? 'ui.WhatSwarmSees.keyLine' : view.given ? 'ui.WhatSwarmSees.keyOne' : 'ui.WhatSwarmSees.keyFile')}</b>{inBrain && <> {t('ui.WhatSwarmSees.keyInBrain')}</>}</>;
  const notes = [
    both && keySays,
    changed && t('ui.WhatSwarmSees.changedWhy'),
    !changed && view.given && partlyOf(part, t),
  ].filter(Boolean);
  return (
    <div className="sw-given" data-hue={hueOf(part.group)} data-tone={warns ? 'error' : changed ? 'soon' : undefined} data-testid="sees-strip">
      {both ? (
        <div className="lk-seg" role="group" aria-label={calledOf(part, t)}>
          {side(true, t(changed ? 'ui.WhatSwarmSees.side_has' : 'ui.WhatSwarmSees.side_given'), size)}
          {side(false, t(changed ? 'ui.WhatSwarmSees.side_now' : 'ui.WhatSwarmSees.side_file'), sizeOf(Number((changed ? part.facts.now_tokens : part.facts.file_tokens) ?? 0)))}
        </div>
      ) : <span>{keySays || sayWhat(part, partSizeOf(part, t), t)}</span>}
      <span className="sw-given-acts">
        {inBrain && <Act small onClick={() => openOverlayAt('brain-hub', FILES)} data-testid="sees-in-brain">{t(part.group === 'you' ? 'ui.WhatSwarmSees.changeOne' : 'ui.WhatSwarmSees.seeOne')}</Act>}
        {/* the other side is a file of its own: the bar under it copies it */}
        {(view.given || !both) && <CopyText plain label={t('ui.WhatSwarmSees.copy')} ready={!!part.text} text={() => part.text} />}
      </span>
      {notes.map((n, i) => <p key={i}>{n}</p>)}
    </div>
  );
}

/** What of it Swarm gets, when there is one side to show. */
function sayWhat(part: PromptPart, size: string, t: ReturnType<typeof useTranslation>['t']): ReactNode {
  if (!part.file) return t(part.group === 'chat' ? 'ui.WhatSwarmSees.noFile_chat' : 'ui.WhatSwarmSees.noFile_every');
  if (part.facts.load !== 'whole') return <>{t('ui.WhatSwarmSees.side_given')} <em>{t('ui.WhatSwarmSees.tokens', { size })}</em></>;
  const [before, after] = t('ui.WhatSwarmSees.allOf', { size, all: '\n' }).split('\n');
  return <>{before}<b>{t('ui.WhatSwarmSees.allOf_all')}</b>{after}</>;
}

/** Words were typed: the text Swarm was given takes the file's place, since they are counted in
 *  it, and a part without them gives way to the first that has them. Once per words: which part
 *  is pressed after that is the person's. */
function useToTheWords(view: SeesView, search: Search, dirty: boolean) {
  const { t } = useTranslation();
  const shown = useContext(CanvasShown);
  const { words, ready, having } = search;
  const done = useRef(words);
  useEffect(() => {
    if (!words) { done.current = ''; return; }
    if (!ready || !shown || done.current === words) return;
    done.current = words;
    const to = having.find((p) => p.id === view.part) ?? having[0];
    if (!to || dirty || (to.id === view.part && view.given)) return;
    showPart(to, calledOf(to, t), { sessionId: view.sessionId, part: to.id, given: true });
  }, [words, ready, having, shown, dirty, view, t]);
}

export function SeesGiven({ view, onClose, onEscape, closeRequest }: {
  view: SeesView; onClose: () => void; onEscape?: () => boolean;
  /** Each increase asks for the text to be closed (FileViewer's prop of the same name). */
  closeRequest?: number;
}) {
  const { t } = useTranslation();
  const sees = useSees(view.sessionId);
  const part = sees.meta?.parts.find((p) => p.id === view.part && !p.missing);
  const asked = useRef(closeRequest);
  useEffect(() => {
    if (closeRequest === asked.current) return;
    asked.current = closeRequest;
    onClose();
  }, [closeRequest, onClose]);
  if (part?.text) return <Text view={view} sees={sees} part={part} onClose={onClose} onEscape={onEscape} />;
  return (
    <div className="sw-nothing">
      {sees.metaLoad === 'ready' && sees.meta!.parts.length > 0
        ? <p className="sw-quiet" role="status" data-testid="sees-gone">{t('ui.WhatSwarmSees.gone')}</p>
        : <NothingGiven sessionId={view.sessionId} load={sees.metaLoad} />}
    </div>
  );
}

function Text({ view, sees, part, onClose, onEscape }: { view: SeesView; sees: Sees; part: PromptPart; onClose: () => void; onEscape?: () => boolean }) {
  const { t, i18n } = useTranslation();
  const { sessionId } = view;
  const search = useSearch(sessionId, sees);
  const { recall, scan } = sees;
  const { text, hits } = useMemo(() => textOf(part, recall, t, i18n.language), [part, recall, t, i18n.language]);
  const keys = useMemo(() => keysOf(part, scan?.secrets ?? [], text), [part, scan, text]);

  const order = readable(sees.meta!.parts);
  const mine = order.indexOf(part);
  /** Past the last place in this part, or before the first: into the next part, or the one before. */
  const past = (by: 1 | -1) => {
    const round = by > 0 ? [...order.slice(mine + 1), ...order.slice(0, mine)] : [...order.slice(0, mine).reverse(), ...order.slice(mine + 1).reverse()];
    // the next one may be one that is not counted yet: not past it
    const to = round.find((p) => search.counts.get(p.id) !== 0);
    if (to && search.counts.get(to.id)) showPart(to, calledOf(to, t), { sessionId, part: to.id, given: true, ...(by < 0 && { last: search.words }) });
  };
  const line = view.hit ? hits[atOf(recall?.hits ?? [], view.hit)] : view.line === undefined ? undefined : keys.find((k) => k.line === view.line)?.line ?? keys[0]?.line;
  // come to backwards: only the search it was come to with begins at the last place
  const back = useRef({ view, words: view.last });
  if (back.current.view !== view) back.current = { view, words: view.last };
  if (back.current.words !== search.words) back.current.words = undefined;
  const place = useMemo(() => (line ? { line, atTop: !!view.hit } : null), [line, view]);
  const local = !isRemote(sessionId);
  const found = useRef<{ hits: number[]; of: RecallHit[]; local: boolean }>({ hits, of: [], local });
  found.current = { hits, of: recall?.hits ?? [], local };
  // stable: another function would draw every block again
  const beside = useCallback((at: number) => {
    const { hits: lines, of, local: here } = found.current;
    const hit = of[lines.indexOf(at)];
    return here && hit && (hit.sessionId || hit.path) ? <ToTheHit hit={hit} /> : null;
  }, []);
  const given: GivenText = {
    keys, place, beside: hits.length ? beside : undefined,
    search: search.words ? {
      typed: sees.typed, words: search.words, total: search.total, last: !!back.current.words,
      here: search.counts.get(part.id), before: order.slice(0, mine).reduce((n, p) => n + (search.counts.get(p.id) ?? 0), 0),
      more: !search.ready || search.having.some((p) => p.id !== part.id),
      onPast: past, onType: (typed) => setTyped(sessionId, typed), onEnd: () => setTyped(sessionId, ''),
      onStep: (run) => setStep(sessionId, run),
    } : null,
  };
  // another text of the same part (a turn ended) is another document
  const drawn = useRef({ text, n: 0 });
  if (drawn.current.text !== text) drawn.current = { text, n: drawn.current.n + 1 };
  return (
    <FileEditorCore key={`${part.id} ${drawn.current.n}`} filePath="" fileName={calledOf(part, t)} initialContent={text} readonly noChat given={given}
      onSave={async () => {}} onClose={onClose} onEscape={onEscape ?? (() => false)} />
  );
}

/** The way to where a looked-up thing comes from: its chat, or its file. */
function ToTheHit({ hit }: { hit: RecallHit }) {
  const { t } = useTranslation();
  const openChat = async () => {
    try {
      const chat = await chatService.getSession(hit.sessionId);
      if (!getOverlayCtxBridge().resumeSession?.(chat)) say(t('ui.WhatSwarmSees.chatNotOpened'));
    } catch {
      say(t('ui.WhatSwarmSees.chatGone'));
    }
  };
  const openFile = () => document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path: hit.path } }));
  return (
    <span className="sw-to-hit">
      {hit.sessionId && <Act small onClick={() => { void openChat(); }}>{t('ui.WhatSwarmSees.openChat')}<Icon n="chevron_right" size="xs" /></Act>}
      {hit.path && <Act small onClick={openFile}>{t('ui.WhatSwarmSees.openFile')}<Icon n="chevron_right" size="xs" /></Act>}
    </span>
  );
}
