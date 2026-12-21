/**
 * HiveSetupStep — wizard step ⑤ (design 2026-10-31-swarmai-aws-account §6.1 ⑤, §7.3).
 *
 * Questions answered:
 * 1. with no Hive yet the step offers exactly one: the button names it, its monthly cost
 *    and the account; clicking it creates one (size, region and this step's request id,
 *    the same on a repeated click) and goes on without waiting. No count is asked.
 * 2. the "can it create" check runs for the region chosen here; when it fails the
 *    button only moves on (nothing is created) and the template is offered.
 * 3. Hives already in the account: "already N", nothing is offered or created (more are
 *    added one at a time in Swarm Out settings).
 * 4. no account (chat only, or Hive unavailable): the step says so and moves on.
 * 5. where tasks run: Elastic Workers (AgentCore Runtime) on by default next to 1 Hive
 *    (EC2); switched off, the step records it before going on.
 * 6. at the limit of 8 across accounts nothing can be created and the step says why.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { HiveSetupStep } from '../HiveFleet';
import type { AwsAccountView, FleetStatus } from '../../../services/awsAccount';

const mockGet = vi.fn();
const mockCheck = vi.fn();
const mockSetFleet = vi.fn();
const mockAddHive = vi.fn();
const mockStandby = vi.fn();
vi.mock('../../../services/awsAccount', () => ({
  awsAccountService: {
    get: (...a: unknown[]) => mockGet(...a),
    check: (...a: unknown[]) => mockCheck(...a),
    setFleet: (...a: unknown[]) => mockSetFleet(...a),
    addHive: (...a: unknown[]) => mockAddHive(...a),
    setElasticStandby: (...a: unknown[]) => mockStandby(...a),
    permissionTemplate: vi.fn(),
  },
  problemOf: (e: unknown) => ({ kind: 'error', message: String(e) }),
}));
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: Record<string, unknown>) => (o ? `${k}|${Object.values(o).join(',')}` : k),
  }),
}));

const A = '444455556666';
function fleet(over: Partial<FleetStatus> = {}): FleetStatus {
  return { state: 'available', counted: 0, counted_all: 0, max: 8, instance_type: 'm7g.xlarge',
           region: 'us-east-1', monthly_usd: 0,
           prices: { 'm7g.xlarge': 119, 'm7g.large': 60 }, ...over };
}
function view(hive: FleetStatus | null, hiveCap: Record<string, unknown> = { status: 'ok', region: 'us-east-1' }): AwsAccountView {
  return {
    state: 'connected', state_detail: null,
    account: { source: 'ada', account_id: A, region: 'us-east-1', context: 'internal', profile: null,
               caller_arn: 'x', verified_at: 'x', derived: false, ada: null },
    chat_via: 'aws',
    capabilities: { bedrock: { status: 'ok' }, hive: hiveCap as never, storage: { status: 'ok' }, voice: { status: 'ok' } },
    profile_file: '/x', supported: true, hive,
  };
}

beforeEach(() => { for (const m of [mockGet, mockCheck, mockSetFleet, mockAddHive, mockStandby]) m.mockReset(); });

describe('HiveSetupStep', () => {
  it('offers one Hive, names what the button does, and asks no count', async () => {
    mockGet.mockResolvedValue(view(fleet()));
    mockAddHive.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(view(fleet({ counted: 1 })));
    const onDone = vi.fn();
    render(<HiveSetupStep onDone={onDone} />);
    const go = await screen.findByTestId('hive-go');
    expect(go).toHaveTextContent(`hiveFleet.create|1,119,${A}`);
    expect(screen.queryByTestId('hive-stepper')).toBeNull();
    expect(screen.queryByTestId('hive-count')).toBeNull();
    fireEvent.change(screen.getByTestId('hive-type'), { target: { value: 'm7g.large' } });
    expect(go).toHaveTextContent(`hiveFleet.create|1,60,${A}`);
    fireEvent.click(go);                                          // fails: the step stays
    await waitFor(() => expect(screen.getByTestId('hive-error')).toHaveTextContent('offline'));
    fireEvent.click(go);                                          // tried again: the same click
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(mockAddHive).toHaveBeenCalledTimes(2);
    const [id1, body] = mockAddHive.mock.calls[0];
    expect(body).toEqual({ instance_type: 'm7g.large', region: 'us-east-1' });
    expect(id1).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(mockAddHive.mock.calls[1][0]).toBe(id1);
    expect(mockSetFleet).not.toHaveBeenCalled();
    expect(mockCheck).not.toHaveBeenCalled();                     // already checked for this region
  });

  it('checks the chosen region; when it cannot create, the button only moves on', async () => {
    mockGet.mockResolvedValue(view(fleet()));
    mockCheck.mockResolvedValue(view(fleet(), { status: 'missing', region: 'eu-west-1', missing: ['ec2:RunInstances'] }));
    const onDone = vi.fn();
    render(<HiveSetupStep onDone={onDone} />);
    fireEvent.change(await screen.findByTestId('hive-region'), { target: { value: 'eu-west-1' } });
    await waitFor(() => expect(mockCheck).toHaveBeenCalledWith('eu-west-1'));
    expect(await screen.findByTestId('copy-permission-template')).toBeInTheDocument();
    expect(screen.getByTestId('hive-cap')).toHaveTextContent('ec2:RunInstances');
    const go = screen.getByTestId('hive-go');
    expect(go).toHaveTextContent('hiveFleet.createLater');
    fireEvent.click(go);
    expect(onDone).toHaveBeenCalled();
    expect(mockAddHive).not.toHaveBeenCalled();
    expect(mockCheck).toHaveBeenCalledTimes(1);                   // once per region, not a loop
  });

  it('a check that comes back without its region is not asked again (no loop)', async () => {
    mockGet.mockResolvedValue(view(fleet()));
    mockCheck.mockResolvedValue(view(fleet(), { status: 'unknown', detail: 'offline' }));
    render(<HiveSetupStep onDone={vi.fn()} />);
    fireEvent.change(await screen.findByTestId('hive-region'), { target: { value: 'eu-west-1' } });
    await waitFor(() => expect(mockCheck).toHaveBeenCalledTimes(1));
    await new Promise((r) => setTimeout(r, 1500));
    expect(mockCheck).toHaveBeenCalledTimes(1);
  });

  it('a Hive created when going on then fails: the step shows it is there and offers no second one', async () => {
    mockGet.mockResolvedValue(view(fleet()));
    mockAddHive.mockResolvedValue(view(fleet({ counted: 1, counted_all: 1 })));
    mockStandby.mockRejectedValue(new Error('backend down'));
    const onDone = vi.fn();
    render(<HiveSetupStep onDone={onDone} />);
    fireEvent.click(await screen.findByTestId('hive-step-elastic-switch'));   // off: recorded on going on
    fireEvent.click(screen.getByTestId('hive-go'));
    await waitFor(() => expect(screen.getByTestId('hive-error')).toHaveTextContent('hiveFleet.elasticOffFailed'));
    expect(onDone).not.toHaveBeenCalled();
    expect(screen.getByTestId('hive-existing')).toHaveTextContent('1');
    expect(screen.getByTestId('hive-go')).toHaveTextContent('hiveFleet.continue');
    expect(screen.queryByTestId('hive-type')).toBeNull();
    fireEvent.click(screen.getByTestId('hive-go'));                            // tried again: nothing created
    await waitFor(() => expect(mockStandby).toHaveBeenCalledTimes(2));
    expect(mockAddHive).toHaveBeenCalledTimes(1);
  });

  it('Hives already in the account: nothing is offered or created', async () => {
    mockGet.mockResolvedValue(view(fleet({ counted: 2, counted_all: 2 })));
    const onDone = vi.fn();
    render(<HiveSetupStep onDone={onDone} />);
    expect(await screen.findByTestId('hive-existing')).toHaveTextContent('2');
    expect(screen.getByTestId('hive-go')).toHaveTextContent('hiveFleet.continue');
    expect(screen.queryByTestId('hive-type')).toBeNull();
    fireEvent.click(screen.getByTestId('hive-go'));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(mockAddHive).not.toHaveBeenCalled();
  });

  it('no Hive available: says so and moves on', async () => {
    mockGet.mockResolvedValue(view(null));
    const onDone = vi.fn();
    render(<HiveSetupStep onDone={onDone} />);
    fireEvent.click(await screen.findByText('hiveFleet.continue'));
    expect(screen.getByText('hiveFleet.connectFirst')).toBeInTheDocument();
    expect(onDone).toHaveBeenCalled();
  });

  it('an unknown price is said, never "$0"', async () => {
    mockGet.mockResolvedValue(view(fleet({ prices: {} })));
    render(<HiveSetupStep onDone={vi.fn()} />);
    expect(await screen.findByTestId('hive-go')).toHaveTextContent(`hiveFleet.createNoPrice|1,${A}`);
  });

  it('when the 8 are already used across accounts, nothing can be created and it says why', async () => {
    mockGet.mockResolvedValue(view(fleet({ counted: 0, counted_all: 8 })));
    const onDone = vi.fn();
    render(<HiveSetupStep onDone={onDone} />);
    expect(await screen.findByTestId('hive-no-room')).toHaveTextContent('hiveFleet.noRoom|8,8');
    expect(screen.getByTestId('hive-go')).toHaveTextContent('hiveFleet.continueWithout');
    fireEvent.click(screen.getByTestId('hive-go'));
    expect(onDone).toHaveBeenCalled();
    expect(mockAddHive).not.toHaveBeenCalled();
  });

  it('going back to a region whose check is running shows its answer (no stuck "checking")', async () => {
    mockGet.mockResolvedValue(view(fleet(), { status: 'ok', region: 'us-east-1' }));
    let answer: (v: AwsAccountView) => void = () => {};
    mockCheck.mockImplementationOnce(() => new Promise((r) => { answer = r; }));
    render(<HiveSetupStep onDone={vi.fn()} />);
    const input = await screen.findByTestId('hive-region');
    fireEvent.change(input, { target: { value: 'eu-west-1' } });
    await waitFor(() => expect(mockCheck).toHaveBeenCalledWith('eu-west-1'));
    expect(screen.getByTestId('hive-cap')).toHaveTextContent('hiveFleet.checking');
    fireEvent.change(input, { target: { value: 'eu-west-2' } });
    fireEvent.change(input, { target: { value: 'eu-west-1' } });                // back within 600 ms
    answer(view(fleet(), { status: 'ok', region: 'eu-west-1' }));
    await waitFor(() => expect(screen.getByTestId('hive-cap')).toHaveTextContent('hiveFleet.canCreate'));
  });

  it('has a way back to the account step', async () => {
    mockGet.mockResolvedValue(view(fleet()));
    const onBack = vi.fn();
    render(<HiveSetupStep onDone={vi.fn()} onBack={onBack} />);
    fireEvent.click(await screen.findByTestId('hive-back'));
    expect(onBack).toHaveBeenCalled();
  });

  it('leaving a region before its answer comes back asks again on return', async () => {
    mockGet.mockResolvedValue(view(fleet(), { status: 'ok', region: 'us-east-1' }));
    let first: (v: AwsAccountView) => void = () => {};
    mockCheck.mockImplementationOnce(() => new Promise((r) => { first = r; }))
      .mockResolvedValue(view(fleet(), { status: 'ok', region: 'eu-west-1' }));
    render(<HiveSetupStep onDone={vi.fn()} />);
    const input = await screen.findByTestId('hive-region');
    fireEvent.change(input, { target: { value: 'eu-west-1' } });
    await waitFor(() => expect(mockCheck).toHaveBeenCalledWith('eu-west-1'));
    fireEvent.change(input, { target: { value: 'us-east-1' } });                // left before the answer
    first(view(fleet(), { status: 'ok', region: 'eu-west-1' }));
    await new Promise((r) => setTimeout(r, 50));
    fireEvent.change(input, { target: { value: 'eu-west-1' } });                // back: asked again
    await waitFor(() => expect(mockCheck).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.getByTestId('hive-cap')).toHaveTextContent('hiveFleet.canCreate'));
  });

  it('onboarding: when recording "off" fails, the step says so and stays', async () => {
    mockGet.mockResolvedValue(view(fleet()));
    mockStandby.mockRejectedValue(new Error('backend down'));
    const onDone = vi.fn();
    render(<HiveSetupStep onDone={onDone} />);
    fireEvent.click(await screen.findByTestId('hive-step-elastic-switch'));
    fireEvent.click(screen.getByTestId('hive-skip'));
    await waitFor(() => expect(screen.getByTestId('hive-error')).toHaveTextContent('hiveFleet.elasticOffFailed'));
    expect(onDone).not.toHaveBeenCalled();
  });

  it('onboarding: elastic workers on, one hive', async () => {
    mockGet.mockResolvedValue(view(fleet()));
    mockAddHive.mockResolvedValue(view(fleet({ counted: 1 })));
    mockStandby.mockResolvedValue({ standby: false });
    const onDone = vi.fn();
    render(<HiveSetupStep onDone={onDone} />);
    const sw = await screen.findByTestId('hive-step-elastic-switch');
    expect(sw).toBeChecked();
    expect(screen.getByTestId('hive-step-elastic')).toHaveTextContent('AgentCore Runtime');
    expect(screen.getByTestId('hive-go')).toHaveTextContent(`hiveFleet.create|1,119,${A}`);
    // left on: nothing is recorded (on is the default)
    fireEvent.click(screen.getByTestId('hive-skip'));
    await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1));
    expect(mockStandby).not.toHaveBeenCalled();
    // switched off: recorded before the wizard goes on
    fireEvent.click(sw);
    fireEvent.click(screen.getByTestId('hive-go'));
    await waitFor(() => expect(mockStandby).toHaveBeenCalledWith(false));
    await waitFor(() => expect(onDone).toHaveBeenCalledTimes(2));
    expect(mockAddHive).toHaveBeenCalledTimes(1);
  });
});
