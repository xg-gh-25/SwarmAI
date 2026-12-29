/**
 * SeesReader — everything a chat's model was given, to read: at the left every part and its
 * size, by group; at the right the one being read, laid out from its Markdown. "Find in all of
 * it" counts the words in every part, dims those without them and marks them in the text;
 * Enter goes to the next place, Shift+Enter to the one before, from part to part.
 *
 * What was looked up is shown hit by hit, titled as in the panel, each with the way to where it
 * comes from. A line that holds a password or a key is said above the text and marked in it;
 * its value is hidden already in what the backend sends.
 *
 * A dialog over the panel: Escape closes it and leaves the panel open.
 *
 * @exports SeesReader, ReadAt
 */
import { useDeferredValue, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useDialogLayer } from '../../hooks/useLayer';
import { chatService } from '../../services/chat';
import type { PromptPart, RecallHit, RecallSnapshot, SecretPlace } from '../../types';
import { copyToClipboard } from '../../utils/clipboard';
import { getOverlayCtxBridge } from '../layout/overlayRegistry';
import { Act, Find, Icon } from '../look';
import { placesOf } from './seesFind';
import { SeesText } from './SeesText';
import { dayOf, groupOf, HIT_ICON, listSizeOf, loadOf, nameOf, partSizeOf, READING_ORDER, sizeOf, whereOf, wordsIn } from './seesData';

/** What the reader opens at: a part; in it one of the hits, or the line a key stands on;
 *  `last`: the last place of the searched words, not the first. */
export interface ReadAt { part: string; hit?: number; line?: number; last?: boolean }

/** Each place of the searched words once, and the line the reader was opened at. */
const FOUND = 'mark.sw-found:not([data-rest])';
const LINE = '.sw-line';
const HERE = 'data-here';

/** Go to *mark*, one of *box*'s places. */
function goTo(box: HTMLElement, mark: Element | undefined) {
  box.querySelectorAll(`[${HERE}]`).forEach((m) => m.removeAttribute(HERE));
  mark?.setAttribute(HERE, '');
  mark?.scrollIntoView?.({ block: 'center' });
}

const COPIED_MS = 1600;
const say = (message: string) => document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message, severity: 'warning', id: 'what-swarm-sees' } }));

export function SeesReader({ parts, recall, secrets, at, local, onClose, onLeave, onBrain }: {
  parts: PromptPart[]; recall: RecallSnapshot | null; secrets: SecretPlace[]; at: ReadAt;
  /** The chat is on this machine, so what it names can be opened here. */
  local: boolean;
  onClose: () => void; onLeave: () => void; onBrain: () => void;
}) {
  const { t } = useTranslation();
  const box = useRef<HTMLDivElement>(null);
  const names = useRef<HTMLDivElement>(null);
  useDialogLayer(true, box, onClose);
  const [shown, setShown] = useState<ReadAt>(at);
  const [typed, setTyped] = useState('');
  const words = useDeferredValue(typed.trim().replace(/\s+/g, ' '));
  const searching = !!words;
  const groups = useMemo(() => READING_ORDER.map((key) => ({ ...groupOf(key), parts: parts.filter((p) => p.group === key) })).filter((g) => g.parts.length), [parts]);
  const readable = useMemo(() => groups.flatMap((g) => g.parts).filter((p) => !p.missing), [groups]);
  // laid out once, when a search starts: the words as they are read
  const texts = useMemo(() => (searching ? readable.map((p) => ({ id: p.id, blocks: wordsIn(p, recall) })) : []), [searching, readable, recall]);
  const counts = useMemo(() => new Map(texts.map((p) => [p.id, p.blocks.reduce((n, b) => n + placesOf(b, words).length, 0)])), [texts, words]);
  const part = readable.find((p) => p.id === shown.part) ?? readable[0];
  const found = [...counts.values()].reduce((n, c) => n + c, 0);

  // the words are not in the part being read: go to the first that has them
  useEffect(() => {
    if (!words || !part || counts.get(part.id)) return;
    const first = readable.find((p) => counts.get(p.id));
    if (first) setShown({ part: first.id });
  }, [words, counts, readable, part]);
  useLayoutEffect(() => { names.current?.querySelector('[aria-current="true"]')?.scrollIntoView?.({ block: 'nearest' }); }, [part?.id]);

  /** The next place of the words, or the one before; past the last one, the next part's first. */
  const step = (back: boolean) => {
    const text = box.current?.querySelector<HTMLElement>('[data-sees-text]');
    const having = readable.filter((p) => counts.get(p.id));
    if (!text || !part || !having.length) return;
    const marks = Array.from(text.querySelectorAll(FOUND));
    const now = marks.findIndex((m) => m.hasAttribute(HERE));
    const next = marks[back ? (now < 0 ? marks.length : now) - 1 : now + 1];
    const to = having[(having.findIndex((p) => p.id === part.id) + (back ? -1 : 1) + having.length) % having.length];
    if (next || to.id === part.id) goTo(text, next ?? marks[back ? marks.length - 1 : 0]);
    else setShown({ part: to.id, last: back });
  };

  if (!part) return null;
  return createPortal(
    // pt-11: the macOS title bar lies over the window's top 28px; the card ends at the scrim's
    // own padding, never at a share of the window
    <div className="sw-scrim fixed inset-0 px-6 pb-5 pt-11" data-sees-reader onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={box} tabIndex={-1} role="dialog" aria-modal="true" aria-label={t('ui.WhatSwarmSees.readerTitle')} className="sw-reader app-raised" data-testid="sees-reader">
        <nav className="sw-names" aria-label={t('ui.WhatSwarmSees.readerTitle')}>
          <Find placeholder={t('ui.WhatSwarmSees.find')} aria-label={t('ui.WhatSwarmSees.find')} value={typed} onChange={(e) => setTyped(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) { e.preventDefault(); step(e.shiftKey); } }} data-testid="sees-find" />
          <span className="sr-only" role="status">{words && (found ? t('ui.WhatSwarmSees.foundIn', { count: found }) : t('ui.WhatSwarmSees.foundNone'))}</span>
          <div className="sw-list" ref={names}>
            {words && !found && <p className="sw-quiet">{t('ui.WhatSwarmSees.foundNone')}</p>}
            {groups.map((g) => (
              <div key={g.key} data-hue={g.hue}>
                <h4>{t(g.key === 'chat' ? 'ui.WhatSwarmSees.group_chatOnly' : `ui.WhatSwarmSees.group_${g.key}`)}</h4>
                {g.parts.map((p) => {
                  if (p.missing) return <div key={p.id} className="sw-file" data-missing><span>{nameOf(p, t)}</span><small>{t('ui.WhatSwarmSees.notIn')}</small></div>;
                  const count = counts.get(p.id) ?? 0;
                  return (
                    <button key={p.id} type="button" className="sw-file text-left" aria-current={p.id === part.id} data-without={(!!words && !count) || undefined}
                      onClick={() => setShown({ part: p.id })} data-testid={`sees-read-${p.id}`}>
                      <span className="lk-cut">{nameOf(p, t)}</span>
                      {words ? count > 0 && <em className="sw-found-count">{count}</em> : <em>{p.group === 'chat' ? sizeOf(p.tokens) : listSizeOf(p.tokens)}</em>}
                    </button>
                  );
                })}
              </div>
            ))}
          </div>
          <div className="lk-acts"><Copy label={t('ui.WhatSwarmSees.copyAll')} disabled={readable.some((p) => !p.text)} text={() => readable.map((p) => p.text).join('\n\n')} /></div>
        </nav>
        <Part key={part.id} part={part} at={shown} words={words} recall={recall} secrets={secrets} local={local} onClose={onClose} onLeave={onLeave} onBrain={onBrain} />
      </div>
    </div>,
    document.body,
  );
}

function Part({ part, at, words, recall, secrets, local, onClose, onLeave, onBrain }: {
  part: PromptPart; at: ReadAt; words: string; recall: RecallSnapshot | null; secrets: SecretPlace[]; local: boolean;
  onClose: () => void; onLeave: () => void; onBrain: () => void;
}) {
  const { t } = useTranslation();
  const text = useRef<HTMLDivElement>(null);
  const places = secrets.filter((s) => s.part === part.id);
  const line = at.line ?? places[0]?.line;
  const lines = useMemo(() => part.text.split('\n'), [part.text]);
  const hits = part.id === 'looked' ? recall?.hits ?? [] : [];
  const inBrain = part.group === 'you' || part.group === 'learned';

  // where the reader starts: the words searched for, the line, the hit that was pressed
  useLayoutEffect(() => {
    const box = text.current;
    if (!box) return;
    const marks = words ? Array.from(box.querySelectorAll(FOUND)) : [];
    if (marks.length) goTo(box, marks[at.last ? marks.length - 1 : 0]);
    else if (!words && at.line) box.querySelector(LINE)?.scrollIntoView?.({ block: 'center' });
    else if (!words && at.hit !== undefined) box.querySelector(`[data-hit="${at.hit}"]`)?.scrollIntoView?.({ block: 'start' });
  }, [words, at, part.text]);

  return (
    <article className="sw-part">
      <header>
        <h2>{nameOf(part, t)}</h2>
        <span className="sw-about">{part.file && <><code>{part.file}</code> · </>}{t('ui.WhatSwarmSees.tokens', { size: partSizeOf(part, t) })}{part.file && part.facts.load !== 'whole' && loadOf(part, t) && <small>{loadOf(part, t)}</small>}</span>
        {inBrain && <Act small icon={part.group === 'you' ? 'tune' : 'auto_stories'} onClick={onBrain}>{t(part.group === 'you' ? 'ui.WhatSwarmSees.changeOne' : 'ui.WhatSwarmSees.seeAll')}</Act>}
        <Copy label={t('ui.WhatSwarmSees.copy')} disabled={!part.text} text={() => part.text} />
        <button type="button" className="icon-btn" onClick={onClose} aria-label={t('common.button.close')}><Icon n="close" /></button>
      </header>
      <div className="sw-words-of" data-sees-text ref={text} data-hue={groupOf(part.group).hue} tabIndex={0} role="region" aria-label={nameOf(part, t)} data-testid="sees-text">
        {[...new Set(places.map((s) => s.line))].map((n) => (
          <div key={n} className="sw-key-line" data-testid="sees-key-line"><b>{t('ui.WhatSwarmSees.keyLine')}</b> <code>{lines[n - 1]?.trim()}</code></div>
        ))}
        {!part.text && <p className="sw-quiet" role="status">{t('ui.WhatSwarmSees.reading')}</p>}
        {hits.length > 0
          ? hits.map((h, i) => <Hit key={i} hit={h} index={i} on={at.hit === i} words={words} line={lineIn(h, line && lines[line - 1])} local={local} onLeave={onLeave} />)
          : <SeesText text={part.text} words={words} line={line} />}
      </div>
    </article>
  );
}

/** The 1-based line of *hit*'s text that reads *said*; undefined when none does. */
function lineIn(hit: RecallHit, said: string | 0 | undefined): number | undefined {
  const n = said ? hit.text.split('\n').indexOf(said) : -1;
  return n < 0 ? undefined : n + 1;
}

function Hit({ hit, index, on, words, line, local, onLeave }: {
  hit: RecallHit; index: number; on: boolean; words: string; line?: number; local: boolean; onLeave: () => void;
}) {
  const { t, i18n } = useTranslation();
  const openChat = async () => {
    try {
      const chat = await chatService.getSession(hit.sessionId);
      if (getOverlayCtxBridge().resumeSession?.(chat)) onLeave();
      else say(t('ui.WhatSwarmSees.chatNotOpened'));
    } catch {
      say(t('ui.WhatSwarmSees.chatGone'));
    }
  };
  const openFile = () => { onLeave(); document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path: hit.path } })); };
  return (
    <section className="sw-hit" data-hit={index} data-on={on || undefined}>
      <header>
        <Icon n={HIT_ICON[hit.kind]} />
        <div><h3>{hit.title ? <SeesTitle text={hit.title} words={words} /> : t('ui.WhatSwarmSees.untitledChat')}</h3>
          <small>{[whereOf(hit, t), dayOf(hit.date, i18n.language)].filter(Boolean).join(' · ')}</small></div>
        {local && hit.sessionId && <Act small icon="chevron_right" onClick={() => { void openChat(); }}>{t('ui.WhatSwarmSees.openChat')}</Act>}
        {local && hit.path && <Act small icon="chevron_right" onClick={openFile}>{t('ui.WhatSwarmSees.openFile')}</Act>}
      </header>
      <SeesText text={hit.text} words={words} line={line} />
    </section>
  );
}

function SeesTitle({ text, words }: { text: string; words: string }) {
  const [at] = placesOf(text, words);
  if (at === undefined) return <>{text}</>;
  return <>{text.slice(0, at)}<mark className="sw-found">{text.slice(at, at + words.length)}</mark><SeesTitle text={text.slice(at + words.length)} words={words} /></>;
}

function Copy({ label, text, disabled }: { label: string; text: () => string; disabled: boolean }) {
  const { t } = useTranslation();
  const [done, setDone] = useState<boolean | null>(null);
  useEffect(() => {
    if (done === null) return undefined;
    const timer = setTimeout(() => setDone(null), COPIED_MS);
    return () => clearTimeout(timer);
  }, [done]);
  return (
    <Act small disabled={disabled} icon={done ? 'check' : 'content_copy'} onClick={() => { void copyToClipboard(text()).then(setDone); }}>
      {done === null ? label : t(done ? 'ui.WhatSwarmSees.copied' : 'ui.WhatSwarmSees.copyFailed')}
    </Act>
  );
}
