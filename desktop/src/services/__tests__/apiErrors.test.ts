/**
 * parseApiError: the reason the backend gave is the message, for every status
 * (design docs/design/2026-10-31-swarm-out-single-loop-fixes.md §2.4: a Swarm Out
 * refusal, "this question was already answered", reached the person as "Invalid
 * request"). The per-status text is only for a response that says nothing.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AxiosError } from 'axios';
import api, { parseApiError } from '../api';
import { canvasSessionService } from '../canvasSession';
import { problemOf } from '../awsAccount';

function err(status: number, data: unknown): AxiosError {
  return { response: { status, data, headers: {} }, message: 'x' } as unknown as AxiosError;
}

describe('parseApiError', () => {
  it.each([400, 404, 409, 422, 500, 504])('uses a string detail as the message (%i)', (status) => {
    expect(parseApiError(err(status, { detail: 'this question was already answered' })).message)
      .toBe('this question was already answered');
  });

  it('uses detail.message when detail is an object', () => {
    expect(parseApiError(err(400, { detail: { code: 'X', message: 'pick one of the options' } })).message)
      .toBe('pick one of the options');
  });

  it('keeps the per-status text when the response says nothing', () => {
    expect(parseApiError(err(400, {})).message).toBe('Invalid request');
    expect(parseApiError(err(404, 'gone')).message).toBe('Not found');
    expect(parseApiError(err(400, { detail: '   ' })).message).toBe('Invalid request');
  });

  it('keeps the status code of the response', () => {
    expect(parseApiError(err(400, { detail: 'no' })).code).toBe('VALIDATION_FAILED');
  });
});

describe('what a rejected call carries (through the real interceptor)', () => {
  const answer = (status: number | null, data?: unknown) =>
    vi.spyOn(api.defaults, 'adapter', 'get').mockReturnValue(async (config) => {
      throw new AxiosError('refused', undefined, config, null,
        status === null ? undefined : { status, data, statusText: '', headers: {}, config } as never);
    });
  afterEach(() => { vi.restoreAllMocks(); });

  it("the server's status and body, which callers decide by", async () => {
    answer(404, { detail: 'no diff' });
    expect(await canvasSessionService.treeDiff('/r', 'a', 'b', 'f')).toBeNull();
    answer(409, { detail: { kind: 'hives_in_use', message: 'delete them first', hives: [] } });
    expect(problemOf(await api.post('/aws-account').catch((e) => e))).toMatchObject({ kind: 'hives_in_use', hives: [] });
  });

  it('no status when nothing answered', async () => {
    answer(null);
    const e = await api.get('/x').catch((x) => x);
    expect([e.response.status, e.statusCode, e.response.code]).toEqual([undefined, 500, 'SERVICE_UNAVAILABLE']);
  });
});
