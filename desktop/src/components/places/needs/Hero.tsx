/**
 * Hero — the one item the person decides now, large, with everything to decide it on it; the
 * others are `Peek`s under it, a click makes one of them the large one.
 *
 * What it is and where it comes from in one small line, what it is about as its heading, the
 * reason, then its verbs: its own (decisions), the page where it is dealt with (settings, Swarm
 * Out), or a chat. At the right end what is no decision: the file it is about, the session of
 * Swarm's own try, asking about it first (put into a chat, not sent).
 *
 * @exports Hero, Peek, HeroActs, heroFile
 */
import { useCallback, useMemo, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import type { AttentionEntry } from '../../../services/attention';
import type { ToDo } from '../../../types/todo';
import { Ic, Quote } from '../../bots/kit';
import { agoText } from '../../layout/needYouParts';
import { itemOpener, runOpener } from '../../layout/NeedsYouRow';
import type { PageFile } from '../pageFiles';
import { HeadFocus } from './deciding';
import { Decision } from './decisions';
import { draftChanged, useTodoDraft } from './drafts';
import { contextFile, ctxOf, decides, faceOf, kindOf, promptOf, str } from './item';
import { Acts, OpenFile, useListed } from './parts';

export interface HeroActs {
  /** Send the prompt to a chat now; the page closes once it landed. */
  send: (prompt: string) => void;
  /** Put the prompt into a chat's input. */
  fill: (prompt: string) => void;
  openSession: (sessionId: string) => void;
  /** Something else was opened over or instead of the page. */
  leave: () => void;
}

/** The file of the workspace an item names. Whether staged changes are for that one is in
 *  their own records, so StagedChanges offers it. */
export function heroFile(it: AttentionEntry): PageFile | null {
  const file = str(ctxOf(it).file);
  return file && (kindOf(it) === 'template_drift' || kindOf(it) === 'context_staged') ? contextFile(file) : null;
}

/** What kind of thing it is, in a word; for one Swarm hands over, why it needs the person. */
function useKind(it: AttentionEntry): string {
  const { t } = useTranslation();
  if (it.auto?.state === 'person' && it.auto.reason) return t(`needYou.reason.${it.auto.reason}`);
  if (kindOf(it) === 'todo_confirm') return t(`ui.NeedsPage.wait_${str(ctxOf(it).wait) || 'done'}`);
  return t(`ui.NeedsPage.kind_${kindOf(it) || it.source}`, { defaultValue: t(`needYou.source.${it.source}`, { defaultValue: it.source }) });
}

/** Where it comes from and how long it has waited. */
function useBy(it: AttentionEntry): string {
  const { t } = useTranslation();
  const ago = agoText(t, it.since);
  const { more } = faceOf(it);
  return [it.brain, decides(it) && kindOf(it) !== 'db_recovery' && kindOf(it) !== 'escalation' ? more : '',
    ago && t('ui.NeedsPage.waited', { ago })].filter(Boolean).join(' · ');
}

const NONE: PageFile[] = [];

export function Hero({ it, todo, acts, titleRef }: { it: AttentionEntry; todo?: ToDo; acts: HeroActs; titleRef: RefObject<HTMLHeadingElement | null> }) {
  const { t } = useTranslation();
  const kind = useKind(it), by = useBy(it);
  const { head, why, more } = faceOf(it);
  const own = decides(it);
  const opener = own ? null : itemOpener(it);
  const file = useMemo(() => heroFile(it), [it]);
  // a ToDo's files are listed by what shows them (TodoFacts)
  useListed('file', useMemo(() => (file ? [file] : NONE), [file]));
  const toHead = useCallback(() => titleRef.current?.focus(), [titleRef]);
  const session = it.auto?.sessionId;
  const aside = (
    <>
      {file && kindOf(it) === 'template_drift' && <OpenFile file={file} />}
      {session && <button type="button" className="btn-md btn-ghost" onClick={() => acts.openSession(session)} data-testid="needs-you-auto-session">{t('ui.NeedsPage.itsSession')}</button>}
      {!opener && <button type="button" className="btn-md btn-ghost" onClick={() => acts.fill(promptOf(it))} data-testid="needs-you-ask-swarm">{t('ui.NeedsPage.askFirst')}</button>}
    </>
  );
  // the rule's own block says what it was checked against; without verbs of its own nothing else says `more`
  const reason = kindOf(it) === 'governance' ? '' : why || (own ? '' : more);
  return (
    <article className="bt-hero ny-hero" data-testid="needs-you-card" data-kind={kindOf(it)} data-id={it.id}>
      <p className="bt-by"><b data-testid="needs-you-kind">{kind}</b>{by && ` · ${by}`}</p>
      <h3 ref={titleRef} tabIndex={-1} data-testid="needs-you-head">{todo?.title ?? head}</h3>
      {reason && <Quote text={reason} cut={168} testid="needs-you-why" />}
      {own ? <HeadFocus.Provider value={toHead}><Decision it={it} todo={todo} onSend={acts.send} aside={aside} /></HeadFocus.Provider> : (
        <Acts aside={aside}>
          {opener ? (
            <button type="button" className="btn-md btn-primary" data-testid="needs-you-open" onClick={() => runOpener(opener, acts.leave)}>
              {opener.kind === 'settings' ? t('needYou.openSettings') : t('needYou.openSwarmOut')}</button>
          ) : (
            <button type="button" className="btn-md btn-primary" data-testid="needs-you-send" onClick={() => acts.send(promptOf(it))}>{t('needYou.handle')}</button>
          )}
        </Acts>
      )}
    </article>
  );
}

export function Peek({ it, onPick }: { it: AttentionEntry; onPick: () => void }) {
  const { t } = useTranslation();
  const kind = useKind(it), from = useBy(it);
  const draft = useTodoDraft(kindOf(it) === 'todo_confirm' ? str(ctxOf(it).todo_id) : '');
  const by = [from, draft && draftChanged(draft) && t('ui.NeedsPage.unsaved')].filter(Boolean).join(' · ');
  return (
    <button type="button" className="bt-peek text-left" onClick={onPick} data-testid="needs-you-peek" data-id={it.id}>
      <span className="bt-peek-text">
        <span><b>{kind}</b>{by && <span>{by}</span>}</span>
        <span className="bt-peek-ask">{faceOf(it).head}</span>
      </span>
      <Ic n="expand_more" />
    </button>
  );
}
