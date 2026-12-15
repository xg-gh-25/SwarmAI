/**
 * The person's decisions on Needs You cards (design 2026-12-14-needs-you-direct-actions):
 * one call per button, each to its source's own route. Every write route here checks
 * that the caller is the person (the backend's `caller_identity.require_person`; the api
 * client sends the person's caller key on every write, services/callerKey.ts), so these
 * are called only from a button the person clicks, never on an agent's behalf.
 *
 * The staged context changes have their own client (services/contextStaging.ts). What the
 * reads return (a diff, option labels) is untrusted text: the cards show it as plain
 * text only.
 *
 * @exports needsYouActions, DriftView
 */
import api from './api';
import { pipelinesService } from './pipelines';

const enc = encodeURIComponent;

/** GET /context-template-drift/{file}: what the card shows of a pending template drift. */
export interface DriftView {
  file: string;
  kind: 'untouched' | 'edited' | 'unrecorded';
  template_sha256: string;
  /** the person's file → the product's new version, a unified diff; null: unreadable */
  diff: string | null;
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
  /** The new version over the person's edits; theirs goes to the Trash first. */
  async replaceDrift(file: string, templateSha256: string): Promise<void> {
    await api.post(`/context-template-drift/${enc(file)}/replace`, { template_sha256: templateSha256 });
  },
  async keepMyDrift(file: string): Promise<void> {
    await api.post(`/context-template-drift/${enc(file)}/resolve`);
  },
  async releaseHold(repo: string, landing: string): Promise<void> {
    await api.post('/ship/release/person', { repo, landing });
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
