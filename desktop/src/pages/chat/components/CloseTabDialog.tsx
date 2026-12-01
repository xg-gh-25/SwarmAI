/**
 * The dialog a chat tab's close button opens while the tab still works
 * (pages/chat/closeTabWork): one line per kind of work saying what the close does to it,
 * and the one action the verdict allows. ``handover``: the runs answer to the Swarm Out
 * tab's session, then the tab closes; ``confirm``: close anyway; ``block``: nothing
 * closes, and the action opens the Swarm Out tab, where the runs are followed (and where
 * a first message gives the runs a session to go to).
 * ``failed``: the last confirmation did not close the tab, and why (the hand-over did not
 * answer, or some runs did not move); the dialog stays so the person can try again.
 * ``action``: closing a tab, or deleting a session from the history (the same rules for
 * its runs; its own title and button words).
 */
import { useTranslation } from 'react-i18next';
import { ConfirmDialog } from '../../../components/common';
import type { CloseVerdict, CloseWork, WorkRun } from '../closeTabWork';
import { tf } from '../tf';

export interface CloseAsk {
  action: 'close' | 'delete';
  /** the closing tab ('' for a delete) */
  tabId: string;
  tabTitle: string;
  sessionId?: string;
  work: CloseWork;
  verdict: Exclude<CloseVerdict, { kind: 'close' }>;
  failed?: 'handover' | 'left';
}

/** at most this many names per list; the rest is counted */
const SHOWN = 5;

function Names({ items }: { items: string[] }) {
  const { t } = useTranslation();
  if (items.length === 0) return null;
  const untitled = tf(t, 'chat.closeTab.untitled', 'Untitled');
  const shown = items.slice(0, SHOWN);
  const rest = items.length - shown.length;
  return (
    <ul className="mt-1 mb-0 pl-5 list-disc text-left">
      {shown.map((n, i) => <li key={i} className="truncate">{n || untitled}</li>)}
      {rest > 0 && <li>{tf(t, 'chat.closeTab.more', 'and {{count}} more', { count: rest })}</li>}
    </ul>
  );
}

const titles = (runs: WorkRun[]) => runs.map((r) => r.title);

export function CloseTabDialog({ ask, busy, onConfirm, onOpenSwarmOut, onCancel }: {
  ask: CloseAsk | null;
  busy: boolean;
  onConfirm: () => void;
  onOpenSwarmOut: () => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const verdict = ask?.verdict;
  const work = ask?.work;
  const blocked = verdict?.kind === 'block';
  const del = ask?.action === 'delete';
  const lines: { key: string; text: string; names?: string[] }[] = [];
  // a refusal says why itself (its own line below)
  if (ask?.failed && !(verdict?.kind === 'block' && verdict.reason === 'refused')) {
    lines.push({ key: 'failed', text: ask.failed === 'handover'
        ? (del ? tf(t, 'chat.closeTab.handoverFailedDelete', 'The runs could not be handed to the Swarm Out tab, so the session was not deleted. Try again, or cancel.')
          : tf(t, 'chat.closeTab.handoverFailed', 'The runs could not be handed to the Swarm Out tab, so this tab is still open. Try again, or cancel.'))
        : (del ? tf(t, 'chat.closeTab.handoverLeftDelete', 'Some runs could not be handed to the Swarm Out tab, so the session was not deleted.')
          : tf(t, 'chat.closeTab.handoverLeft', 'Some runs could not be handed to the Swarm Out tab, so this tab is still open.')) });
  }
  if (work && verdict) {
    if (verdict.kind === 'block' && verdict.reason === 'refused') {
      lines.push({ key: 'refused', text: tf(t, 'chat.closeTab.refused',
        'This session still has Hive runs that have not landed, but they cannot be listed right now. Delete it after they land, or handle them in the Swarm Out tab.') });
    }
    if (work.leadRuns.length > 0) {
      lines.push({ key: 'lead', names: titles(work.leadRuns), text: del
        ? tf(t, 'chat.closeTab.leadDelete',
          'This session runs a pipeline. Parts of it still work on Hives: {{count}}. This session brings their results back, so delete it after the pipeline ends.',
          { count: work.leadRuns.length })
        : tf(t, 'chat.closeTab.lead',
          'This session runs a pipeline. Parts of it still work on Hives: {{count}}. This session brings their results back, so close the tab after the pipeline ends.',
          { count: work.leadRuns.length }) });
    }
    if (work.runs.length > 0) {
      lines.push(verdict.kind === 'block'
        ? { key: 'runs', names: titles(work.runs), text: verdict.reason === 'no_heir'
          ? tf(t, 'chat.closeTab.runsNoHeir',
            'Hive runs sent from this session have not landed: {{count}}. No session can take them over yet: send a message in the Swarm Out tab first, or wait until they land.',
            { count: work.runs.length })
          : tf(t, 'chat.closeTab.runsWaiting', 'Hive runs sent from this session have not landed: {{count}}.',
            { count: work.runs.length }) }
        : { key: 'runs', names: titles(work.runs), text: del
          ? tf(t, 'chat.closeTab.runsHandoverDelete',
            'Hive runs sent from this session have not landed: {{count}}. Before the delete they are handed to the Swarm Out tab, which follows them and lands them.',
            { count: work.runs.length })
          : tf(t, 'chat.closeTab.runsHandover',
            'Hive runs sent from this session have not landed: {{count}}. Closing hands them to the Swarm Out tab, which follows them and lands them.',
            { count: work.runs.length }) });
    }
    if (!blocked && work.streaming) {
      lines.push({ key: 'streaming', text: tf(t, 'chat.closeTab.streaming',
        'A response is still being written: closing stops it.') });
    }
    if (!blocked && work.agents.length > 0) {
      lines.push({ key: 'agents', names: work.agents, text: tf(t, 'chat.closeTab.agents',
        'Background agents still running: {{count}}. Closing stops them, and their results are lost.',
        { count: work.agents.length }) });
    }
    if (!blocked && work.runsUnknown) {
      lines.push({ key: 'unknown', text: tf(t, 'chat.closeTab.runsUnknown',
        'The Hive runs could not be read, so it is not known whether this session still has runs to land.') });
    }
  }
  const name = ask?.tabTitle || (del ? tf(t, 'chat.closeTab.thisSession', 'This session')
    : tf(t, 'chat.closeTab.thisTab', 'This tab'));
  return (
    <ConfirmDialog
      isOpen={!!ask}
      title={del
        ? (blocked ? tf(t, 'chat.closeTab.blockedTitleDelete', '{{name}} cannot be deleted yet', { name })
          : tf(t, 'chat.closeTab.titleDelete', '{{name}} still has runs out', { name }))
        : blocked ? tf(t, 'chat.closeTab.blockedTitle', '{{name}} cannot close yet', { name })
          : tf(t, 'chat.closeTab.title', '{{name}} is still working', { name })}
      message={(
        <div className="text-left space-y-3" data-testid="close-tab-work">
          {lines.map((l) => (
            <div key={l.key} data-testid={`close-tab-${l.key}`}>
              <div>{l.text}</div>
              {l.names && <Names items={l.names} />}
            </div>
          ))}
        </div>
      )}
      confirmText={blocked ? tf(t, 'chat.closeTab.openSwarmOut', 'Open Swarm Out')
        : verdict?.kind === 'handover'
          ? (del ? tf(t, 'chat.closeTab.handoverDelete', 'Hand to Swarm Out and delete')
            : tf(t, 'chat.closeTab.handover', 'Hand to Swarm Out and close'))
          : del ? t('common.button.delete') : tf(t, 'chat.closeAnyway', 'Close anyway')}
      cancelText={t('common.button.cancel')}
      variant="warning"
      isLoading={busy}
      onConfirm={blocked ? onOpenSwarmOut : onConfirm}
      onClose={onCancel}
    />
  );
}
