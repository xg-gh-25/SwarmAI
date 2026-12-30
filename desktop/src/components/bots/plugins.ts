/**
 * plugins — the list of the Bot plugins, each under the name of its folder, which is also what the
 * backend calls it (backend/bot_plugins). One line adds one. What a plugin fills in is `BotPlugin`
 * (./botPlugin). Nothing depends on the order: a module's names have none of ours.
 *
 * This is the only shared file that may import a plugin (src/__tests__/botPlugins.test.ts).
 */
export { publishing } from '../../botPlugins/publishing';
export { inbox } from '../../botPlugins/inbox';
export { review } from '../../botPlugins/review';
export { github } from '../../botPlugins/github';
export { signals } from '../../botPlugins/signals';
