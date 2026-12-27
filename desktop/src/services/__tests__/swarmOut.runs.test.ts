/** swarmOutService.runs: after the first answer only what changed is fetched.
 *
 *  Questions: is the token of the held answer sent, and the difference put onto it so that
 *  the result is the whole new answer, unchanged rows staying the same objects; is
 *  "unchanged" the held answer itself; is the whole answer fetched when the difference does
 *  not fit what is held; does an older backend (no token) keep being read whole? */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const get = vi.fn();
vi.mock('../api', () => ({ default: { get: (...a: unknown[]) => get(...a), post: vi.fn() } }));

const row = (id: string, state: string) => ({ dispatch_id: id, state });
const whole = (token: string | undefined, ...runs: unknown[]) => ({ data: { runs, asks: [], errors: [], ...(token ? { token } : {}) } });
const KNOWN = (t: string) => ['/swarm-out/runs', { params: { known: t } }];

let runs: () => Promise<{ runs: unknown[]; asks: unknown[]; token?: string }>;
beforeEach(async () => {
  get.mockReset();
  vi.resetModules();                    // the held answer is the module's
  const { swarmOutService } = await import('../swarmOut');
  runs = () => swarmOutService.runs() as never;
});

describe('swarmOutService.runs', () => {
  it('puts what changed onto the answer it holds', async () => {
    get.mockResolvedValueOnce(whole('t1', row('a', 'running'), row('b', 'stopped')));
    const first = await runs();
    expect(get.mock.calls[0]).toEqual(['/swarm-out/runs']);
    get.mockResolvedValueOnce({ data: { token: 't2', since: 't1', ids: ['n', 'a', 'b'],
      changed: [row('n', 'running'), row('a', 'stopped')], asks: ['q'], errors: [] } });
    const second = await runs();
    expect(get.mock.calls[1]).toEqual(KNOWN('t1'));
    expect(second).toEqual({ token: 't2', runs: [row('n', 'running'), row('a', 'stopped'), row('b', 'stopped')], asks: ['q'], errors: [] });
    expect(second.runs[2]).toBe(first.runs[1]);
    expect(first.runs).toEqual([row('a', 'running'), row('b', 'stopped')]);        // the old answer is not touched
    get.mockResolvedValueOnce({ data: { token: 't2', unchanged: true } });
    expect(await runs()).toBe(second);
    expect(get.mock.calls[2]).toEqual(KNOWN('t2'));
  });

  it('asks for the whole answer when the difference does not fit', async () => {
    get.mockResolvedValueOnce(whole('t1', row('a', 'x')));
    await runs();
    get.mockResolvedValueOnce({ data: { token: 't2', since: 't1', ids: ['a', 'lost'], changed: [], asks: [], errors: [] } })
      .mockResolvedValueOnce(whole('t3', row('a', 'x'), row('lost', 'x')));
    expect((await runs()).runs).toHaveLength(2);
    expect(get.mock.calls[2]).toEqual(['/swarm-out/runs']);
  });

  it('a backend that restarted sends the whole answer; one without tokens is always read whole', async () => {
    get.mockResolvedValueOnce(whole('t1', row('a', 'x')));
    await runs();
    get.mockResolvedValueOnce(whole(undefined, row('z', 'x')));
    expect((await runs()).runs).toEqual([row('z', 'x')]);
    get.mockResolvedValueOnce(whole(undefined, row('z', 'y')));
    await runs();
    expect(get.mock.calls[2]).toEqual(['/swarm-out/runs']);
  });
});
