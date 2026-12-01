/**
 * deepLinkHandler — a `swarmai://` link clicked outside the app reaches the Bots page
 * (design docs/design/2026-12-01-bots-entry-closeout.md §5.2, §7.1, §7.2).
 *
 * The desktop shell (src-tauri/src/lib.rs deliver_deep_link) keeps the one pending URL,
 * whether the app was started by the link or was running, brings the window forward and
 * emits `swarm://deep-link`. `startDeepLinks` subscribes to that event first and then takes
 * the pending URL (`take_deep_link`, which returns it once and clears it), on start and on
 * every event: a link that arrived before the app listened is not lost, and an event that
 * comes twice takes nothing the second time.
 *
 * The URL is untrusted input: it is parsed by `parseBotLink` and only a valid target is
 * opened (`open`, the app's openBotTarget: navigation only, no backend write, nothing put
 * into a chat input). A refused link is logged by its length only, never its text.
 * Loaded on demand by the app shell (ThreeColumnLayout), with its parser, so neither is in
 * the first bundle.
 *
 * @exports startDeepLinks, DEEP_LINK_EVENT, TAKE_DEEP_LINK
 */
import { parseBotLink, type BotOpenTarget } from './botLink';

/** The shell's event: a deep link is waiting (no payload). */
export const DEEP_LINK_EVENT = 'swarm://deep-link';
/** The shell's command: the pending deep link, once (null when there is none). */
export const TAKE_DEEP_LINK = 'take_deep_link';

/** Start handling deep links; resolves to the function that stops it. */
export async function startDeepLinks(open: (target: BotOpenTarget) => void): Promise<() => void> {
  const [{ invoke }, { listen }] = await Promise.all([
    import('@tauri-apps/api/core'), import('@tauri-apps/api/event')]);
  const take = async () => {
    let url: string | null = null;
    try {
      url = await invoke<string | null>(TAKE_DEEP_LINK);
    } catch (err) {
      console.warn('[deep-link] the pending link could not be read', (err as Error)?.name ?? 'error');
      return;
    }
    if (!url) return;
    const target = parseBotLink(url);
    if (target) open(target);
    else console.warn(`[deep-link] a link was refused (${url.length} characters)`);
  };
  const unlisten = await listen(DEEP_LINK_EVENT, () => { void take(); });
  await take();
  return unlisten;
}
