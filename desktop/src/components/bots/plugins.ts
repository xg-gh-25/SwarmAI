/**
 * plugins — the list of the Bots that bring their own page. One line adds one: it is then in
 * the roster, opens its page and settings, has its card on the "add" page and its line on the
 * overview. What a plugin fills in is `BotPlugin` (./botPlugin).
 *
 * This is the only shared file that may import a plugin (src/__tests__/botPlugins.test.ts).
 */
export { publishing } from '../../botPlugins/publishing';
