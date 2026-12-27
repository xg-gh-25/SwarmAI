/**
 * Re-run with a correction on the run's big card: the request blocks until the Hive took
 * the correction (a new round on Elastic Workers: about a minute), so the box closes the
 * moment the correction is accepted and the card says it is being sent, with the step
 * the backend reports (GET /runs/{id}/sending, the names "How it was sent" lists); a
 * failure shows on the card and what was typed is kept. A correction this card did not
 * send (it was closed meanwhile) shows from the runs row.
 */
import { describe, it, expect, vi, beforeAll, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { swarmOutService, type SwarmOutAction, type SwarmOutRun } from '../../services/swarmOut';
import { RunOverlay } from './RunOverlay';
import { SENDING_POLL_MS } from './useCorrection';
import { clearDrafts } from './runDrafts';
import i18n from '../../i18n';

beforeAll(async () => { await i18n.changeLanguage('en'); });

vi.mock('../../services/swarmOut', () => ({
  swarmOutService: {
    accept: vi.fn(async () => undefined), manualLanded: vi.fn(async () => undefined),
    rerun: vi.fn(async () => undefined), rerunSending: vi.fn(async () => null),
    stop: vi.fn(async () => undefined), discard: vi.fn(async () => ({ discarded: true, stopped: true })),
    result: vi.fn(() => new Promise(() => {})), answer: vi.fn(),
    swarmRun: vi.fn(async () => { throw new Error('not read'); }),
    returnPrepare: vi.fn(), returnLand: vi.fn(), refresh: vi.fn(),
  },
}));
const svc = vi.mocked(swarmOutService);

const A = (key: SwarmOutAction['key'], primary = false): SwarmOutAction => ({ key, primary });
const STEP = 'opening a round on Elastic Workers elastic';

function stopped(over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  return {
    dispatch_id: 'so_b5e646681b31', hive_id: 'h1', hive: 'elastic', session_id: 'hs2', title: 't',
    origin: 'swarm-out', sent_at: '2026-11-30T20:00:00Z', state: 'stopped', state_reason: 'idle',
    project_agent: { brain: 'SwarmAI', mode: 'code-change', revision: 'r1', profile: '', returns: 'commits' },
    result: null, stage: 'stopped', why: 'nothing_to_land', actions: [A('rerun', true), A('open_session'), A('discard')],
    settle: { code: 'none', why_not: ['nothing_back'], settled: null },
    ...over,
  } as SwarmOutRun;
}

function Panel({ r, onReload = vi.fn() }: { r: SwarmOutRun; onReload?: () => void }) {
  return <RunOverlay runs={[r]} asks={[]} order={[r.dispatch_id]} id={r.dispatch_id} now={Date.parse('2026-12-01T01:00:00Z')}
    onSelect={vi.fn()} onClose={vi.fn()} onReload={onReload} />;
}

beforeEach(() => { clearDrafts(); vi.useFakeTimers(); vi.clearAllMocks(); });
afterEach(() => { vi.useRealTimers(); });

const typeAndSend = (text: string) => {
  fireEvent.click(screen.getByTestId('swarm-out-cmd-rerun'));
  fireEvent.change(screen.getByTestId('swarm-out-review-box'), { target: { value: text } });
  fireEvent.click(screen.getByTestId('swarm-out-review-submit'));
};

describe('re-run with a correction', () => {
  it('the box closes at once and the card shows the correction being sent, then its failure', async () => {
    let fail: (e: unknown) => void = () => {};
    svc.rerun.mockImplementationOnce(() => new Promise<undefined>((_r, rej) => { fail = rej; }));
    svc.rerunSending.mockResolvedValue({ started_at: '2026-12-01T01:00:00Z', now: STEP,
      steps: [{ step: 'taking back the earlier rounds\' commits', seconds: 0.4 }], error: null, ended_at: null });
    const onDone = vi.fn();
    render(<Panel r={stopped()} onReload={onDone} />);
    typeAndSend('commit your work and end the turn');
    // at once: no box, the card says it is being sent
    expect(screen.queryByTestId('swarm-out-review-box')).toBeNull();
    const block = screen.getByTestId('swarm-out-review-sending');
    expect(block.dataset.state).toBe('sending');
    expect(block.textContent).toContain('Sending the correction');
    expect(svc.rerun).toHaveBeenCalledWith('so_b5e646681b31', 'commit your work and end the turn');
    // the step the backend reports
    await act(async () => { await vi.advanceTimersByTimeAsync(SENDING_POLL_MS); });
    expect(svc.rerunSending).toHaveBeenCalledWith('so_b5e646681b31');
    expect(screen.getByTestId('swarm-out-review-sending-now').textContent).toBe('Open a new round');
    expect(screen.getByTestId('swarm-out-review-sending-step').textContent).toContain("Take back the earlier rounds' commits");
    expect((screen.getByTestId('swarm-out-cmd-rerun') as HTMLButtonElement).disabled).toBe(true);
    // it fails: the card says why, and what was typed is kept for the next try
    await act(async () => { fail({ response: { data: { detail: 'Elastic Workers refused the start' } } }); });
    const failed = screen.getByTestId('swarm-out-review-sending');
    expect(failed.dataset.state).toBe('failed');
    expect(failed.textContent).toContain('Elastic Workers refused the start');
    expect(failed.textContent).toContain('What you wrote is kept');
    expect(onDone).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('swarm-out-cmd-rerun'));
    expect((screen.getByTestId('swarm-out-review-box') as HTMLTextAreaElement).value).toBe('commit your work and end the turn');
  });

  it('sent: the progress goes and the card reloads', async () => {
    let done: () => void = () => {};
    svc.rerun.mockImplementationOnce(() => new Promise<undefined>((r) => { done = () => r(undefined); }));
    const onDone = vi.fn();
    render(<Panel r={stopped()} onReload={onDone} />);
    typeAndSend('again');
    expect(screen.getByTestId('swarm-out-review-sending')).toBeTruthy();
    await act(async () => { done(); });
    expect(screen.queryByTestId('swarm-out-review-sending')).toBeNull();
    expect(onDone).toHaveBeenCalledTimes(1);
  });

  it('a correction sent while the card was closed shows from the runs row, its failure too', () => {
    const view = render(<Panel r={stopped({ sending: { started_at: 'x', now: STEP, steps: [], error: null, ended_at: null } })}
       />);
    expect(screen.getByTestId('swarm-out-review-sending-now').textContent).toBe('Open a new round');
    view.unmount();
    render(<Panel r={stopped({ sending: { started_at: 'x', now: null, steps: [], error: 'the run is discarded', ended_at: 'y' } })}
       />);
    expect(screen.getByTestId('swarm-out-review-sending').textContent).toContain('the run is discarded');
    expect(screen.getByTestId('swarm-out-review-sending').textContent).not.toContain('kept');   // nothing typed is here
  });

  it("a correction's answer after the panel moved to another run stays off that run", async () => {
    let fail: (e: unknown) => void = () => {};
    svc.rerun.mockImplementationOnce(() => new Promise<undefined>((_r, rej) => { fail = rej; }));
    const onDone = vi.fn();
    const view = render(<Panel r={stopped()} onReload={onDone} />);
    typeAndSend('again');
    expect(screen.getByTestId('swarm-out-review-sending')).toBeTruthy();
    view.rerender(<Panel r={stopped({ dispatch_id: 'so_cccccccccccc' })} onReload={onDone} />);
    expect(screen.queryByTestId('swarm-out-review-sending')).toBeNull();
    expect((screen.getByTestId('swarm-out-cmd-rerun') as HTMLButtonElement).disabled).toBe(false);
    await act(async () => { fail(new Error('refused')); });
    expect(screen.queryByTestId('swarm-out-review-sending')).toBeNull();
    expect((screen.getByTestId('swarm-out-cmd-rerun') as HTMLButtonElement).disabled).toBe(false);
    expect(onDone).not.toHaveBeenCalled();
  });

  it("a correction sent after the panel moved on leaves what is typed there and does not reload it", async () => {
    let done: () => void = () => {};
    svc.rerun.mockImplementationOnce(() => new Promise<undefined>((r) => { done = () => r(undefined); }));
    const onDone = vi.fn();
    const view = render(<Panel r={stopped()} onReload={onDone} />);
    typeAndSend('for run A');
    view.rerender(<Panel r={stopped({ dispatch_id: 'so_cccccccccccc' })} onReload={onDone} />);
    fireEvent.click(screen.getByTestId('swarm-out-cmd-rerun'));
    fireEvent.change(screen.getByTestId('swarm-out-review-box'), { target: { value: 'for run B' } });
    await act(async () => { done(); });
    expect((screen.getByTestId('swarm-out-review-box') as HTMLTextAreaElement).value).toBe('for run B');
    expect(onDone).not.toHaveBeenCalled();
  });

  it('what was typed outlives the pop-up, and goes once the Hive took it, wherever it shows', async () => {
    let done: () => void = () => {};
    const send = () => svc.rerun.mockImplementationOnce(() => new Promise<undefined>((r) => { done = () => r(undefined); }));
    const box = () => screen.getByTestId('swarm-out-review-box') as HTMLTextAreaElement;
    const on = stopped({ sending: { started_at: 'x', now: STEP, steps: [], error: null, ended_at: null } });
    send();
    const first = render(<Panel r={stopped()} />);
    typeAndSend('keep the old name');
    first.unmount();
    // opened again while it is on its way: it cannot be sent twice
    const again = render(<Panel r={on} />);
    expect((screen.getByTestId('swarm-out-cmd-rerun') as HTMLButtonElement).disabled).toBe(true);
    again.rerender(<Panel r={stopped()} />);
    fireEvent.click(screen.getByTestId('swarm-out-cmd-rerun'));
    expect(box().value).toBe('keep the old name');
    await act(async () => { done(); });
    expect(box().value).toBe('');
    again.unmount();
    // words typed since are not the ones that went
    send();
    const third = render(<Panel r={stopped()} />);
    typeAndSend('one');
    third.unmount();
    render(<Panel r={stopped()} />);
    fireEvent.click(screen.getByTestId('swarm-out-cmd-rerun'));
    fireEvent.change(box(), { target: { value: 'one, and two' } });
    await act(async () => { done(); });
    expect(box().value).toBe('one, and two');
  });

  it('once it ended the run\'s row speaks, not the last step read', async () => {
    const on = stopped({ sending: { started_at: 'x', now: STEP, steps: [], error: null, ended_at: null } });
    svc.rerunSending.mockResolvedValue(on.sending as never);
    const view = render(<Panel r={on} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(SENDING_POLL_MS); });
    view.rerender(<Panel r={stopped({ sending: { started_at: 'x', now: null, steps: [], error: 'the Hive refused', ended_at: 'y' } })} />);
    expect(screen.getByTestId('swarm-out-review-sending').textContent).toContain('the Hive refused');
  });
});
