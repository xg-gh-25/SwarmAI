/** The list of who gets no automatic reply answers only the person: without their key on the
 *  read the backend refuses it (403), and the page would say the directory is silent. */
import { describe, expect, it, vi } from 'vitest';

const get = vi.hoisted(() => vi.fn());
vi.mock('../../../services/api', () => ({ default: { get } }));

import { inboxAutoService } from '../auto';

describe('inboxAutoService.heldBack', () => {
  it.each([false, true])('carries the person\'s key (look again: %s)', async (again) => {
    get.mockResolvedValue({ data: { at: null, people: [], problem: '' } });
    await inboxAutoService.heldBack(again);
    expect(get).toHaveBeenLastCalledWith('/inbox/auto/held-back', { params: { again }, callerKeyOnRead: true });
  });
});
