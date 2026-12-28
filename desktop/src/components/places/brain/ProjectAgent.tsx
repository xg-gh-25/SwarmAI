/**
 * ProjectAgent — how a Hive run does this Brain's work, read-only (designs
 * docs/design/2026-11-01-project-agent-simple.md, 2026-12-01-project-agent-from-ddd.md): what the
 * Brain is, the person's requirements for it with the line each comes from, each way of working
 * (when, its repositories, setup, checks, skills), its gates, and what a run always leaves to
 * the person. Nothing is confirmed or edited here: the agent keeps the definition current and
 * mends its problems; a change goes to it in a chat.
 *
 * `ProjectAgent` is a Brain's: with none yet it offers to draft it, and it takes work to send.
 * `Definition` is the read-only part alone, which General's Runner Agent uses (`brain` null).
 *
 * @exports ProjectAgent, Definition
 */
import { useTranslation } from 'react-i18next';
import type { AgentCommand, AgentPolicy, ProjectAgent as Agent } from '../../../services/ddd';
import { copyToClipboard } from '../../../utils/clipboard';
import MarkdownRenderer from '../../common/MarkdownRenderer';
import { Act, Tag } from '../../look';
import { say, useBrainPage, useDraft, useOpenDoc } from './brainPageApi';
import { Fold } from './Fold';

/** What a run always leaves to the person. */
const RESERVED_LABEL: Record<string, string> = {
  push: 'ui.ProjectAgentView.reservedPush', open_pr: 'ui.ProjectAgentView.reservedOpenPr', publish_release: 'ui.ProjectAgentView.reservedPublishRelease',
  send_external_message: 'ui.ProjectAgentView.reservedSendExternal',
};
/** Requirements shown at once up to this many. */
const POLICIES_OPEN = 5;

function Commands({ rows }: { rows: AgentCommand[] }) {
  const { t } = useTranslation();
  if (!rows.length) return <span>{t('ui.ProjectAgentView.none')}</span>;
  return (
    <ul>
      {rows.map((r, i) => (
        <li key={`${r.id ?? ''}-${i}`} className="font-mono text-meta">
          {r.id && <span className="br-dim">{r.id}: </span>}{r.command}
          {r.repo && <span className="br-dim"> · {r.repo}{r.cwd ? `/${r.cwd}` : ''}</span>}
        </li>))}
    </ul>
  );
}

function Policies({ base, rows }: { base: string; rows: AgentPolicy[] }) {
  const { t } = useTranslation();
  const doc = useOpenDoc();
  if (!rows.length) return <p className="pl-quiet" data-testid="pa-policies-empty">{t('ui.ProjectAgentView.policiesEmpty')}</p>;
  return (
    <Fold icon="rule" hue={0} start={rows.length <= POLICIES_OPEN} title={t('ui.ProjectAgentView.policies', { count: rows.length })} testid="pa-policies">{() => (
      <ul className="br-policies">
        {rows.map((p, i) => (
          <li key={`${p.path}:${p.line}`} data-testid={`pa-policy-${i}`}><span>{p.text}</span>
            <Act small icon="article" aria-pressed={doc.path === `${base}/${p.path}`} data-testid={`pa-policy-source-${i}`} onClick={() => doc.open(`${base}/${p.path}`)}>{p.path.split('/').pop()}:{p.line}</Act>
          </li>))}
      </ul>)}
    </Fold>
  );
}

export function Definition({ brain, agent, onRevise }: {
  brain: string | null; agent: Agent;
  /** a change asked of the agent; false: no chat could take it, the words stay */
  onRevise: (note: string) => boolean;
}) {
  const { t } = useTranslation();
  const doc = useOpenDoc();
  const [note, setNote] = useDraft(`${brain ?? ''}:agent-note`, '');
  const { problems, modes = [], reservedForHuman: reserved = [], gates = [] } = agent;
  const base = brain === null ? 'Knowledge/Library' : `Projects/${brain}`;
  const revise = () => { if (note.trim() && onRevise(note.trim())) setNote(''); };
  return (
    <div data-testid="bm-agent-def" className="br-agent">
      <div className="lk-acts">
        <Tag icon={problems.length ? 'error' : 'check'} hue={problems.length ? 'error' : 'good'} data-testid="bm-agent-status">{t(problems.length ? 'ui.ProjectAgentView.hasProblems' : 'ui.ProjectAgentView.ready')}</Tag>
        {agent.revision && <span className="pl-quiet" data-testid="pa-revision">{t('ui.ProjectAgentView.version', { revision: agent.revision.slice(0, 7) })}</span>}
        <span className="lk-gap" />
        <Act small icon="description" aria-pressed={doc.path === `${base}/project-agent.yaml`} data-testid="pa-open-file" onClick={() => doc.open(`${base}/project-agent.yaml`)}>{t('ui.ProjectAgentView.openYaml')}</Act>
      </div>
      {problems.length > 0 && <p className="bt-note" data-tone="error" data-testid="bm-agent-problems">{problems.join(' · ')}</p>}
      {agent.identity
        // Markdown of the Brain's own AGENTS.md: shown rendered, never with its ** as characters
        ? <div className="text-body" data-testid="pa-identity"><MarkdownRenderer content={agent.identity} /></div>
        : <p className="bt-note" data-tone="error" data-testid="pa-identity-missing">{t('ui.ProjectAgentView.identityMissing')}</p>}
      {agent.policies !== undefined && <Policies base={base} rows={agent.policies} />}
      <div data-testid="pa-modes">
        {modes.map((m) => (
          <section key={m.id} data-testid={`pa-mode-${m.id}`} className="br-mode">
            <p><b>{m.id}</b>{m.id === agent.defaultMode && <span className="br-dim"> · {t('ui.ProjectAgentView.default')}</span>}<span className="br-dim"> — {m.when}</span></p>
            <dl>
              {m.repos.length > 0 && <><dt>{t('ui.ProjectAgentView.repositories')}</dt><dd>{m.repos.join(', ')}</dd></>}
              {m.setup.length > 0 && <><dt>{t('ui.ProjectAgentView.setup')}</dt><dd><Commands rows={m.setup} /></dd></>}
              {(m.repos.length > 0 || m.validations.length > 0) && <><dt>{t('ui.ProjectAgentView.checks')}</dt><dd><Commands rows={m.validations} /></dd></>}
              {m.skills.length > 0 && <><dt>{t('ui.ProjectAgentView.skills')}</dt><dd>{m.skills.join(', ')}</dd></>}
            </dl>
          </section>))}
      </div>
      <div className="pl-quiet" data-testid="pa-guards">
        <p>{t('ui.ProjectAgentView.neverOnHive', { actions: reserved.map((a) => (RESERVED_LABEL[a] ? t(RESERVED_LABEL[a]) : a)).join(', ') })}</p>
        {gates.length > 0 && <p data-testid="pa-gates">{t('ui.ProjectAgentView.gates', { gates: gates.join(', ') })}</p>}
      </div>
      <div data-testid="pa-ask">
        <textarea className="bt-draft" value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder={t('ui.ProjectAgentView.notePlaceholder')} aria-label={t('ui.ProjectAgentView.notePlaceholder')}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); revise(); } }} data-testid="bm-agent-note" />
        <div className="lk-acts br-acts"><Act small icon="forum" disabled={!note.trim()} onClick={revise} data-testid="bm-agent-revise">{t('ui.ProjectAgentView.askInChat')}</Act></div>
      </div>
    </div>
  );
}

/** `agent`: null — none yet; undefined — the backend is too old to say. */
export function ProjectAgent({ name, agent, delivery }: { name: string; agent: Agent | null | undefined; delivery: string[] }) {
  const { t } = useTranslation();
  const { toChat } = useBrainPage();
  const [title, setTitle] = useDraft(`${name}:work-title`, '');
  const [work, setWork] = useDraft(`${name}:work`, '');

  /** To a chat; when none can take it, to the clipboard. */
  const send = (prompt: string, label: string): boolean => {
    if (toChat(prompt, true)) return true;
    void copyToClipboard(prompt).then((ok) => say(t(ok ? 'ui.BrainPage.sentCopied' : 'ui.BrainPage.sentFailed', { label }), ok ? 'info' : 'warning'));
    return false;
  };
  const submit = () => {
    const text = work.trim();
    if (!text) return;
    const name60 = title.trim() || (text.length > 60 ? `${text.slice(0, 57).replace(/\s+\S*$/, '')}…` : text);
    if (send(`Use the pipeline on ${name} for this change; choose its profile from the change itself.\nTitle: ${name60}\nRequirement: ${text}`, name60)) { setWork(''); setTitle(''); }
  };
  return (
    <div className="br-pad" data-testid="bm-panel-agent">
      {agent === undefined ? <p className="pl-quiet">{t('ui.BrainPage.deliveryFiles')} {delivery.join(', ') || t('ui.ProjectAgentView.none')}</p>
        : agent === null ? (
          <div data-testid="bm-agent-none">
            <p className="text-body">{t('ui.BrainPage.agentNone')}</p>
            <p className="pl-quiet">{t('ui.BrainPage.agentNoneHow')}</p>
            <div className="lk-acts br-acts"><Act main icon="edit_note" data-testid="bm-agent-generate"
              onClick={() => send(`Draft the Project Agent of the ${name} Brain from its DDD (s_project-manager P3b, artifact_cli project-agent-draft) and tell me what it holds.`, t('ui.BrainPage.labelDraft'))}>{t('ui.BrainPage.agentGenerate')}</Act></div>
          </div>
        ) : <Definition brain={name} agent={agent}
          onRevise={(note) => send(`Change the Project Agent of the ${name} Brain (project-agent.yaml): ${note}\nGive each change its source, check it with project_agent.validate, and tell me what you changed.`, t('ui.BrainPage.labelChange'))} />}
      <section className="br-send" data-testid="bm-agent-send">
        <h4 className="br-h">{t('ui.BrainPage.sendWork')}</h4>
        <input className="bt-draft" value={title} onChange={(e) => setTitle(e.target.value)} placeholder={t('ui.BrainPage.titlePlaceholder')} aria-label={t('ui.BrainPage.titlePlaceholder')} maxLength={60} data-testid="bm-agent-title" />
        <textarea className="bt-draft" value={work} onChange={(e) => setWork(e.target.value)} rows={3} placeholder={t('ui.BrainPage.reqPlaceholder', { name })} aria-label={t('ui.BrainPage.reqPlaceholder', { name })} data-testid="bm-agent-req" />
        <div className="lk-acts br-acts">
          <span className="pl-quiet flex-1">{t('ui.BrainPage.runsIn')}</span>
          <Act main icon="send" disabled={!work.trim()} onClick={submit} data-testid="bm-agent-submit">{t('ui.BrainPage.submit')}</Act>
        </div>
      </section>
    </div>
  );
}
