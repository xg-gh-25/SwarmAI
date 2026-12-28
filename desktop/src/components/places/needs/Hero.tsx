/**
 * Hero — the one item the person decides now, in the page's one tinted card with everything to
 * decide it on it; the others are `Peek`s, rows under it: a click makes one of them the large one.
 *
 * What it is and where it comes from in one small line, what it is about as its heading, the
 * reason, then each way to decide it as a button of the card's width (parts.Choice): its own
 * (decisions), the page where it is dealt with (settings, Swarm Out), or a chat. In the foot what
 * is no decision: the file it is about, the session of Swarm's own try, asking about it first
 * (put into a chat, not sent).
 *
 * @exports Hero, Peek, HeroActs, heroFile, markOf
 */
import { useCallback, useMemo, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import type { AttentionEntry } from '../../../services/attention';
import type { ToDo } from '../../../types/todo';
import { Quote } from '../../bots/kit';
import { agoText } from '../../layout/needYouParts';
import { itemOpener, runOpener } from '../../layout/NeedsYouRow';
import { Act, Chevron, Icon, type Hue } from '../../look';
import type { PageFile } from '../pageFiles';
import { HeadFocus } from './deciding';
import { Decision } from './decisions';
import { draftChanged, useTodoDraft } from './drafts';
import { contextFile, ctxOf, decides, faceOf, kindOf, promptOf, str } from './item';
import { Choice, Choices, Foot, once, OpenFile, useListed } from './parts';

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

const SIGN_IN: [string, Hue] = ['login', 0], CHECK: [string, Hue] = ['monitor_heart', 5];
const MARK: Record<string, [string, Hue]> = {
  escalation: ['help', 'soon'], governance: ['gavel', 2], context_staged: ['edit_document', 0], template_drift: ['difference', 0], db_recovery: ['database', 3], ship_hold: ['front_hand', 'soon'],
  todo_confirm: ['task_alt', 1], aws_account: SIGN_IN, inbox_auth: SIGN_IN, bot_input_health: SIGN_IN, needs_account: SIGN_IN, swarm_out: ['hive', 3],
  job: ['schedule', 5], job_digest: ['schedule', 5], ingestion: CHECK, cdf_health: CHECK, repeat_class: ['replay', 5], ship: ['rocket_launch', 5],
};
/** The mark of a kind of thing, else of where it comes from. */
export const markOf = (it: AttentionEntry): [string, Hue] => MARK[kindOf(it)] ?? MARK[it.source] ?? ['help', 5];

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
      {session && <Act small icon="history" onClick={once(() => acts.openSession(session))} data-testid="needs-you-auto-session">{t('ui.NeedsPage.itsSession')}</Act>}
      {!opener && <Act small icon="forum" onClick={once(() => acts.fill(promptOf(it)))} data-testid="needs-you-ask-swarm">{t('ui.NeedsPage.askFirst')}</Act>}
    </>
  );
  // the rule's own block says what it was checked against; without verbs of its own nothing else says `more`
  const reason = kindOf(it) === 'governance' ? '' : why || (own ? '' : more);
  return (
    <article className="lk-focus ny-hero" data-hue="soon" data-testid="needs-you-card" data-kind={kindOf(it)} data-id={it.id}>
      <div className="ny-by"><span className="lk-mark"><Icon n={markOf(it)[0]} size="xs" /></span><p><b data-testid="needs-you-kind">{kind}</b>{by && ` · ${by}`}</p></div>
      <h3 ref={titleRef} tabIndex={-1} data-testid="needs-you-head">{todo?.title ?? head}</h3>
      {reason && <Quote text={reason} cut={168} testid="needs-you-why" />}
      {own ? <HeadFocus.Provider value={toHead}><Decision it={it} todo={todo} onSend={acts.send} aside={aside} /></HeadFocus.Provider> : (
        <>
          <Choices>
            {opener ? (
              <Choice pick icon={opener.kind === 'settings' ? 'settings' : 'hive'} label={t(opener.kind === 'settings' ? 'needYou.openSettings' : 'needYou.openSwarmOut')}
                onClick={() => runOpener(opener, acts.leave)} data-testid="needs-you-open" />
            ) : <Choice pick icon="forum" label={t('needYou.handle')} onClick={() => acts.send(promptOf(it))} data-testid="needs-you-send" />}
          </Choices>
          {(file || session || !opener) && <Foot>{aside}</Foot>}
        </>
      )}
    </article>
  );
}

export function Peek({ it, onPick }: { it: AttentionEntry; onPick: () => void }) {
  const { t } = useTranslation();
  const kind = useKind(it), from = useBy(it);
  const draft = useTodoDraft(kindOf(it) === 'todo_confirm' ? str(ctxOf(it).todo_id) : '');
  const by = [from, draft && draftChanged(draft) && t('ui.NeedsPage.unsaved')].filter(Boolean).join(' · ');
  const [icon, hue] = markOf(it);
  return (
    <button type="button" className="lk-row text-left" onClick={once(onPick)} data-testid="needs-you-peek" data-id={it.id}>
      <span className="lk-mark" data-hue={hue}><Icon n={icon} size="xs" /></span>
      <span className="lk-say"><span className="lk-cut2">{faceOf(it).head}</span><small>{[kind, by].filter(Boolean).join(' · ')}</small></span><Chevron />
    </button>
  );
}
