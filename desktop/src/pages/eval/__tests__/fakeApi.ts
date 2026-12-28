/** A routed fake of services/api. Apart from the harness, which renders: a mock's factory runs
 *  while the views are still being loaded, so what it imports must not load them. */
import { vi } from 'vitest';

export const routes: Record<string, unknown> = {};
export const calls: { method: string; url: string; body?: unknown }[] = [];
export const failNext: Record<string, { status: number; detail: string }> = {};

export function fakeApi() {
  const handle = (method: string) => vi.fn(async (url: string, body?: unknown) => {
    calls.push({ method, url, body });
    const key = `${method} ${url.split('?')[0]}`;
    if (failNext[key]) {
      const f = failNext[key];
      delete failNext[key];
      throw Object.assign(new Error('bad'), { response: { status: f.status, data: { detail: f.detail } } });
    }
    const hit = routes[key] ?? routes[url.split('?')[0]];
    return { data: typeof hit === 'function' ? (hit as (b: unknown) => unknown)(body) : hit ?? {} };
  });
  return { default: { get: handle('GET'), post: handle('POST'), put: handle('PUT'), delete: handle('DELETE') } };
}

export function reset() {
  for (const k of Object.keys(routes)) delete routes[k];
  calls.length = 0;
}
