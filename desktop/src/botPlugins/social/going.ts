/**
 * going: a post on its way out by the person's own hands: which of its steps they did (kept while the
 * page looks elsewhere), and the one way anything of it is opened: the platform's page or window in
 * their browser, or the window Swarm fills in.
 *
 * What is typed is stored first and the post is read again, so that the text that is opened is the
 * one on the page. The address comes from the backend alone; without one the text is copied.
 *
 * @exports useGoing, openNext, fillWindow, type Going
 */
import { useCallback } from 'react';
import type { QueryClient } from '@tanstack/react-query';
import { openExternal } from '../../utils/openExternal';
import { useHeld, type Run } from './edit';
import { noteQuery, BOT } from './queries';
import { social, type Channel, type Post } from './routes';

/** `opened`: the text whose window was opened (0 for a post with one form). */
export interface Going { on: boolean; folder?: boolean; copied?: string[]; opened?: number; url?: string; failed?: boolean }

/** How far a post is on its way. A change goes on from how it is at that moment, not as it was drawn. */
export function useGoing(id: string): [Going | null, (change: Partial<Going> | null) => void] {
  const [going, hold, now] = useHeld<Going>(`${BOT}/out/${id}`);
  const change = useCallback((to: Partial<Going> | null) => hold(to && { on: true, ...now(), ...to }), [hold, now]);
  return [going, change];
}

interface Out { post: { id: string }; channel: Pick<Channel, 'id' | 'way'>; qc: QueryClient; run: Run; /** stores what is typed; false: it could not */ save: () => Promise<boolean> }
/** What is typed is stored, the post is read again, and nothing stops it; else nothing is opened. */
async function asStored({ post, channel, qc, save }: Out): Promise<Post | null> {
  if (!await save()) return null;
  const now = await qc.fetchQuery({ ...noteQuery(channel.id, post.id), staleTime: 0 }) as Post;
  return now.problems.length ? null : now;
}
export const openNext = (out: Out & { n: number; set: (g: Partial<Going>) => void }) => out.run('open', async () => {
  const now = await asStored(out);
  if (!now) return;
  const to = out.channel.way === 'intent' && now.kind === 'posts' ? now.addresses?.intent?.[out.n] : now.addresses?.publish;
  // only what the browser took counts as opened
  try { if (!to) throw new Error('no address'); await openExternal(to); out.set({ opened: out.n, failed: false }); } catch { out.set({ failed: true }); }
});
export const fillWindow = (out: Out) => out.run('upload', async () => { if (await asStored(out)) await social.upload(out.channel.id, out.post.id); });
