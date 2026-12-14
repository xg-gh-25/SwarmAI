/**
 * The person's decisions on Needs You cards (design 2026-12-14-needs-you-direct-actions):
 * one call per button, each to its source's own route. Every write route here checks
 * that the caller is the person (the backend's `caller_identity.require_person`; the api
 * client sends the person's caller key on every write, services/callerKey.ts), so these
 * are called only from a button the person clicks, never on an agent's behalf.
 *
 * The staged context changes have their own client (services/contextStaging.ts). What the
 * reads return (a diff, a copy's files, option labels) is untrusted text: the cards show
 * it as plain text only.
 *
 * @exports needsYouActions, DriftView, SkillCopyDiff
 */
import api from './api';
import { pipelinesService } from './pipelines';
import { removeLocalRoot } from './ddd';

const enc = encodeURIComponent;
const JSON_WRITE = { headers: { 'Content-Type': 'application/json' } };

/** GET /context-template-drift/{file}: what the card shows of a pending template drift. */
export interface DriftView {
  file: string;
  kind: 'untouched' | 'edited' | 'unrecorded';
  template_sha256: string;
  /** the person's file → the product's new version, a unified diff; null: unreadable */
  diff: string | null;
}

/** GET /ddd/brains/{brain}/kept-skill-copies/{skill}: a kept copy against the product. */
export interface SkillCopyDiff {
  path: string;
  files: Array<{ file: string; diff: string | null; note: string | null }>;
  changed_lines: number;
}

export const needsYouActions = {
  /** An escalation's option, by its index (the backend records the stored label). */
  async answerEscalation(project: string, escalationId: string, option: string): Promise<void> {
    await api.post(`/escalations/${enc(project)}/${enc(escalationId)}/decide`, { option });
  },
  async decideGovernance(proposalId: string, decision: 'accept' | 'reject' | 'defer'): Promise<void> {
    await api.post('/eval/governance/decision', { proposal_id: proposalId, decision });
  },
  /** A run's pending decision: returns its owner session, to continue it there. */
  answerRunDecision: (runId: string, requestId: string, optionId: string) =>
    pipelinesService.answerDecision(runId, requestId, optionId),
  resumeRun: (runId: string) => pipelinesService.resumeRun(runId),
  async cancelRun(runId: string): Promise<void> {
    await api.patch(`/pipelines/${enc(runId)}/cancel`);
  },
  async readDrift(file: string): Promise<DriftView> {
    const r = await api.get<DriftView>(`/context-template-drift/${enc(file)}`);
    return r.data;
  },
  async applyDrift(file: string): Promise<void> {
    await api.post(`/context-template-drift/${enc(file)}/apply`);
  },
  /** The new version over the person's edits; theirs goes to the Trash first. */
  async replaceDrift(file: string, templateSha256: string): Promise<void> {
    await api.post(`/context-template-drift/${enc(file)}/replace`, { template_sha256: templateSha256 });
  },
  async keepMyDrift(file: string): Promise<void> {
    await api.post(`/context-template-drift/${enc(file)}/resolve`);
  },
  async readSkillCopy(brain: string, skill: string): Promise<SkillCopyDiff> {
    const r = await api.get<SkillCopyDiff>(`/ddd/brains/${enc(brain)}/kept-skill-copies/${enc(skill)}`);
    return r.data;
  },
  async keepSkillCopy(brain: string, skill: string): Promise<void> {
    await api.post(`/ddd/brains/${enc(brain)}/kept-skill-copies/${enc(skill)}/keep`);
  },
  /** The copy moves to the Trash, never deleted. */
  async letGoSkillCopy(brain: string, skill: string): Promise<void> {
    await api.post(`/ddd/brains/${enc(brain)}/kept-skill-copies/${enc(skill)}/let-go`);
  },
  async keepLocalRoot(brain: string, path: string): Promise<void> {
    await api.post(`/ddd/brains/${enc(brain)}/local-roots/keep`, { path }, JSON_WRITE);
  },
  async removeLocalRoot(brain: string, path: string): Promise<void> {
    await removeLocalRoot(brain, path);
  },
  async releaseHold(repo: string, landing: string): Promise<void> {
    await api.post('/ship/release/person', { repo, landing });
  },
  /** A stale ToDo the person keeps: marked touched, so it is no longer stale. */
  async keepTodo(id: string): Promise<void> {
    await api.post(`/todos/${enc(id)}/keep`);
  },
  async cancelTodo(id: string): Promise<void> {
    await api.post(`/todos/${enc(id)}/mark-cancelled`);
  },
  /** Recorded only: the swap runs at the next backend start (the person restarts). */
  async recoverDb(isolatedPath: string): Promise<void> {
    await api.post('/db-recovery/recover', { isolated_path: isolatedPath });
  },
  /** The isolated file goes to the Trash, never deleted. */
  async discardDb(isolatedPath: string): Promise<void> {
    await api.post('/db-recovery/discard', { isolated_path: isolatedPath });
  },
};
